"""Mata: ekstraksi bukti visual dari snapshot HTML lokal.

Implementasi nyata dan offline:
- judul/heading/teks, gambar + alt, palet warna, dan sidik visual struktural.
- OCR gambar tidak dijalankan otomatis; jalur OCR tetap terkunci sampai
  tesseract dan izin pemrosesan gambar tersedia.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Candidate, Evidence, ScanResult, utcnow
from .pipeline import PIPELINE_VERSION
from .rekam import audit as audit_fn

COLOR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
WS_RE = re.compile(r"\s+")
PAYLOAD_LIMIT = 262144

def _features(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    features: list[str] = []
    for tag in soup.find_all(True)[:2500]:
        attrs = []
        for name in ("class", "id", "role", "style"):
            value = tag.get(name)
            if isinstance(value, list):
                value = " ".join(value)
            if value:
                attrs.append(f"{name}={WS_RE.sub(' ', str(value)).lower()[:120]}")
        features.append(f"tag:{tag.name}|{'|'.join(attrs)}")
    for text in soup.stripped_strings:
        value = WS_RE.sub(" ", text).strip().lower()
        if 2 <= len(value) <= 80:
            features.append("text:" + value)
        if len(features) >= 1200:
            break
    for color in COLOR_RE.findall(html):
        features.append("color:" + color.lower())
    return features

def visual_signature(html: str) -> str:
    """SimHash 64-bit atas fitur struktur/warna/teks; bukan pHash piksel."""
    vector = [0] * 64
    features = _features(html or "")
    if not features:
        return ""
    for feature in features:
        h = int(hashlib.sha256(feature.encode()).hexdigest()[:16], 16)
        for i in range(64):
            vector[i] += 1 if (h >> i) & 1 else -1
    bits = 0
    for i, value in enumerate(vector):
        if value >= 0:
            bits |= 1 << i
    return f"{bits:016x}"

def signature_distance(a: str, b: str) -> int:
    try:
        return (int(a, 16) ^ int(b, 16)).bit_count()
    except (TypeError, ValueError):
        return 64

def extract(html: str) -> dict:
    soup = BeautifulSoup(html or "", "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    headings = [WS_RE.sub(" ", h.get_text(" ", strip=True))[:200]
                for h in soup.find_all(re.compile(r"^h[1-3]$"))[:30]]
    images = []
    for img in soup.find_all("img")[:40]:
        images.append({"src": str(img.get("src", ""))[:300],
                       "alt": WS_RE.sub(" ", str(img.get("alt", "")))[:200]})
    colors = sorted(set(c.lower() for c in COLOR_RE.findall(html or "")))[:40]
    text = WS_RE.sub(" ", soup.get_text(" ", strip=True))[:4000]
    return {
        "judul": title, "heading": headings, "gambar": images, "warna": colors,
        "teks": text, "sidik_visual": visual_signature(html or ""),
        "ocr": {"tersedia": False,
                "alasan": "OCR gambar terkunci; tidak ada pemrosesan gambar otomatis"},
    }


def _bounded_payload(data: dict, limit: int = PAYLOAD_LIMIT) -> tuple[str, bool]:
    def dump(value: dict) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)

    payload = dump(data)
    if len(payload.encode("utf-8")) <= limit:
        return payload, False
    summary = dict(data)
    summary["judul"] = str(summary.get("judul", ""))[:512]
    summary["heading"] = list(summary.get("heading", []))[:10]
    summary["gambar"] = list(summary.get("gambar", []))[:10]
    summary["warna"] = list(summary.get("warna", []))[:20]
    summary["teks"] = str(summary.get("teks", ""))[:1000]
    payload = dump(summary)
    if len(payload.encode("utf-8")) <= limit:
        return payload, True
    summary["heading"] = summary["heading"][:3]
    summary["gambar"] = summary["gambar"][:3]
    summary["warna"] = summary["warna"][:5]
    summary["teks"] = summary["teks"][:200]
    payload = dump(summary)
    if len(payload.encode("utf-8")) <= limit:
        return payload, True
    summary.update(judul=summary["judul"][:100], teks="", heading=[], gambar=[], warna=[])
    payload = dump(summary)
    if len(payload.encode("utf-8")) > limit:
        raise ValueError("payload Mata melebihi batas penyimpanan")
    return payload, True

def _latest_html(db: Session, cand: Candidate) -> str:
    ev = db.scalar(select(Evidence).where(
        Evidence.candidate_id == cand.id, Evidence.jenis == "snapshot_html")
        .order_by(Evidence.id.desc()))
    if ev is not None:
        if ev.konten_text:
            return ev.konten_text
        if ev.konten_path:
            try:
                return Path(ev.konten_path).read_text(encoding="utf-8",
                                                      errors="replace")
            except OSError:
                pass
    scan = db.scalar(select(ScanResult).where(
        ScanResult.candidate_id == cand.id, ScanResult.stage == "sisir")
        .order_by(ScanResult.id.desc()))
    if scan is not None:
        try:
            return str(json.loads(scan.data or "{}").get("html", ""))
        except (TypeError, ValueError):
            return ""
    return ""

def analyze_candidate(db: Session, cand: Candidate, user_id: int | None = None,
                      store: bool = True) -> dict:
    html = _latest_html(db, cand)
    if not html:
        return {"candidate_id": cand.id, "status": "tidak_tersedia",
                "alasan": "snapshot HTML belum ada"}
    data = extract(html)
    if store:
        payload, dipotong = _bounded_payload(data)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        old = db.scalar(select(Evidence).where(
            Evidence.candidate_id == cand.id, Evidence.jenis == "mata",
            Evidence.hash_sha256 == digest,
            Evidence.konten_text == payload))
        if old is None:
            db.add(Evidence(
                candidate_id=cand.id, jenis="mata",
                judul=("Analisis visual: " + data["judul"])[:200],
                konten_text=payload, hash_sha256=digest,
                sumber=cand.url_normatif, metode="analisis_html_lokal",
                pipeline_version=PIPELINE_VERSION, lengkap=not dipotong,
                catatan=("sidik visual struktural; bukan OCR piksel"
                         + ("; konten diringkas agar muat" if dipotong else ""))))
        audit_fn(db, "mata", "analisis_visual", subjek=f"cand#{cand.id}",
                 detail={"sidik_visual": data["sidik_visual"],
                         "gambar": len(data["gambar"]), "warna": len(data["warna"])},
                 user_id=user_id)
    return {"candidate_id": cand.id, "status": "selesai", **data,
            "dianalisis_at": utcnow().isoformat()}
