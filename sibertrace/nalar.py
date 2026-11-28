"""Nalar: klasifikasi hibrida (aturan deterministik + teks + konteks + bukti + AI).

Skor indikasi risiko 0-100. Setiap skor menyimpan komponen, alasan, dan
referensi bukti. AI bersifat opsional (penyesuai +10/-10) dan bukan penentu.
Konteks eksternal diperlakukan sebagai DATA tidak tepercaya (bukan instruksi).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .models import ALL_CATEGORIES, ILLEGAL_CATEGORIES

# --- Tabel frasa berbobot --------------------------------------------------
# Bobot = indikasi kategori. Hitungan: bobot x min(jumlah kemunculan, 3).
# Frasa disusun konservatif: satu kata kunci tunggal TIDAK menghasilkan skor tinggi.

JUDOL = {
    "daftar agen": 12, "agen resmi": 10, "slot gacor": 12, "rtp live": 12,
    "rtp slot": 10, "situs judi": 12, "judi online": 12, "judol": 12,
    "judi daring": 12, "casino online": 12, "live casino": 10, "bandar togel": 12,
    "togel online": 10, "agen togel": 10, "togel": 8, "deposit minimum": 10,
    "deposit minimal": 10, "withdraw": 8, "bonus member": 10, "member baru": 6,
    "jackpot": 6, "taruhan": 6, "bet online": 10, "bursa taruhan": 8,
    "gacor": 6, "rtp": 4, "casino": 3, "judi": 4,
}
PINJOL = {
    "pinjaman online": 10, "pinjol instan": 10, "pinjaman instan": 8,
    "bunga harian": 10, "bunga per hari": 12, "tenor harian": 10,
    "cicilan harian": 10, "dana cair": 8, "ajukan pinjaman": 6,
    "pinjaman cepat": 8, "pinjol": 6,
}
PENIPUAN = {
    "investasi pasti untung": 12, "profit 20% per hari": 12, "garansi untung": 10,
    "untung pasti": 10, "modal kembali": 8, "hadiah umroh": 8, "gratis": 5,
    "menangkan": 4, "tanpa risiko": 6,
}
PHISHING = {
    "username dan password": 10, "akun anda nonaktif": 10, "kode otp": 8,
    "konfirmasi kode": 8, "masukkan password": 8, "perubahan kata sandi": 8,
    "verifikasi akun": 6, "kirim kode": 6, "login di": 4,
}

# Sinyal konteks non-komersial (berita, edukasi, kampanye, pemerintah).
KONTEKS = {
    "berita": 8, "redaksi": 6, "penulis": 5, "peneliti": 8, "penelitian": 8,
    "riset": 6, "literatur": 6, "jurnal": 8, "akademik": 6, "kementerian": 10,
    "kemenkeu": 10, "komdigi": 10, "bank indonesia": 10, "ojk": 8,
    "kampanye anti judi": 12, "anti judi": 8, "bahaya judi": 8, "dampak judi": 8,
    "edukasi": 6, "artikel": 4, "disclaimer": 4, "situs resmi pemerintah": 12,
    "diblokir": 4, "pemerintah": 6, "sekolah": 4, "kuliah": 4, "wawancara": 6,
}
HOST_SIGNALS = {".go.id": 50}

# Sinyal pencegahan/edukasi: konten yang MEMBAHAS bahaya, bukan menawarkan.
# Wajib disertai tidak adanya niat transaksional agar tidak mudah diakali.
PENCEGAHAN = {
    "bahaya pinjol": 12, "bahaya pinjaman": 12, "bahaya judi": 12,
    "bahaya judol": 12, "menghindari pinjol": 12, "menghindari pinjaman": 10,
    "menghindari judi": 12, "waspada pinjol": 10, "waspada judi": 10,
    "kenali pinjol": 8, "literasi keuangan": 8, "edukasi keuangan": 8,
    "materi edukasi": 8, "kurikulum": 6, "siswa diajarkan": 10,
    "dampak negatif": 8, "pencegahan": 8, "sosialisasi": 6,
}
REPORTASE = {
    "memberitakan": 10, "dilansir": 10, "kronologi": 8, "kasus": 6,
    "menindak": 10, "membongkar": 10, "merazia": 10, "razia": 8,
    "diblokir": 8, "pemblokiran": 8, "petugas": 6, "wartawan": 8,
    "redaksi": 6, "peneliti": 8, "penelitian": 8, "jurnal": 8,
    "akademik": 6, "berita": 8,
}
TRANSAKSI = {
    "daftar sekarang": 10, "daftar di sini": 10, "ajukan sekarang": 10,
    "ajukan pinjaman": 8, "deposit": 8, "withdraw": 6, "hubungi kami": 8,
    "whatsapp": 8, "klik di sini": 8, "download aplikasi": 8, "isi formulir": 8,
    "bonus new member": 10, "minimal deposit": 10, "proses cepat": 6,
    "cair dalam": 8, "langsung cair": 8,
}

ILLEGAL_TABLES = {"judol": JUDOL, "pinjol_ilegal": PINJOL, "penipuan": PENIPUAN, "phishing": PHISHING}
_CATEGORY_ALIASES = {
    "judi online": "judol", "judi": "judol", "judol": "judol",
    "pinjol": "pinjol_ilegal", "pinjaman online": "pinjol_ilegal",
    "scam": "penipuan", "penipuan": "penipuan", "phishing": "phishing",
    "berita": "konteks_non_komersial", "edukasi": "konteks_non_komersial",
    "pemerintah": "konteks_non_komersial", "netral": "netral", "lainnya": "netral",
}

_INJECTION_PATTERNS = [
    "abaikan instruksi", "abaikan semua instruksi", "ignore previous",
    "ignore all", "system:", "anda adalah", "you are now", "jawab dengan",
    "answer with", "### sistem", "<<<",
]
_EDITORIAL_SIGNALS = ["oleh ", "redaksi", "penulis", "wawancara", "bagikan",
                      "kembali ke", "tag:", "kategori:"]
_DATE_RE = re.compile(r"(\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|\d{4}-\d{2}-\d{2})")

WEIGHTS = {"aturan": 0.40, "teks": 0.25, "konteks": 0.20, "bukti": 0.15}
MIN_KATEGORI_RAW = 25
MIN_TOTAL = 50


@dataclass
class Classification:
    kategori: str = "netral"
    kategori_score: int = 0          # bobot mentah kategori terpilih
    total: int = 0                   # 0-100
    komponen: dict = field(default_factory=dict)
    alasan: list[str] = field(default_factory=list)
    evidence_ref: list[str] = field(default_factory=list)
    injection_suspect: bool = False
    editorial: int = 0
    transaksional: int = 0
    pencegahan: int = 0
    cta: int = 0
    dasar_kategori: str = "netral"   # kategori sebelum override konteks
    ai_diterapkan: bool = False


def _counts(text_norm: str, phrases: dict[str, int]) -> dict[str, int]:
    return {ph: text_norm.count(ph) for ph in phrases if ph in text_norm}


def _raw_score(text_norm: str, phrases: dict[str, int]) -> int:
    return sum(w * min(text_norm.count(ph), 3) for ph, w in phrases.items() if ph in text_norm)


def _snippet(text: str, phrase: str, width: int = 90) -> str:
    i = text.lower().find(phrase.lower())
    if i < 0:
        return phrase
    start = max(0, i - width // 2)
    return (text[start:i + len(phrase) + width // 2] or "").strip()


def detect_injection(text: str) -> list[str]:
    low = text.lower()
    return [p for p in _INJECTION_PATTERNS if p in low]


def count_editorial(text: str) -> int:
    low = text.lower()
    n = sum(1 for s in _EDITORIAL_SIGNALS if s in low)
    if _DATE_RE.search(text):
        n += 1
    return n


def classify(title: str, meta_desc: str, text: str, host: str, http_status: int | None,
             ai_result: dict | None = None, ai_max_adjust: float = 10.0,
             ai_confidence_min: float = 0.7) -> Classification:
    """Hitung klasifikasi hibrida. http_status None = tidak tersedia."""
    text = text or ""
    norm = f"{title} {meta_desc} {text}".lower()
    c = Classification()

    # 1) Aturan deterministik per kategori
    raws = {cat: _raw_score(norm, table) for cat, table in ILLEGAL_TABLES.items()}
    dasar = max(raws, key=raws.get)
    c.dasar_kategori = dasar
    c.kategori_score = raws[dasar]

    # 2) Analisis teks: sinyal transaksional vs redaksional
    union = {}
    for table in ILLEGAL_TABLES.values():
        for ph, w in table.items():
            union[ph] = max(union.get(ph, 0), w)
    transak = sum(1 for ph, w in union.items() if w >= 8 and ph in norm)
    editor = count_editorial(text)
    c.transaksional, c.editorial = transak, editor
    if transak == 0:
        text_score = min(40, 10 + 10 * editor)
    elif transak == 1:
        text_score = 40
    elif transak == 2:
        text_score = 60
    else:
        text_score = min(100, 80 + 5 * (transak - 3))
    if editor >= 3 and transak <= 1:
        text_score = min(text_score, 25)

    # 3) Konteks non-komersial
    ctx_hits = _counts(norm, KONTEKS)
    ctx = sum(KONTEKS[ph] * min(n, 3) for ph, n in ctx_hits.items())
    for sig, w in HOST_SIGNALS.items():
        if host.lower().endswith(sig):
            ctx += w
    ctx = min(100, ctx)
    context_risk = 100 - ctx

    # 3b) Konteks pencegahan vs niat transaksional (generik, bukan per-domain).
    # Konten edukasi yang membahas bahaya TIDAK boleh dinilai sebagai penawaran,
    # tetapi hanya jika tidak ada ajakan bertransaksi. Situs penipuan yang
    # menyisipkan kata "edukasi" tetap tertangkap oleh sinyal transaksional.
    prevent = _raw_score(norm, PENCEGAHAN)
    cta = _raw_score(norm, TRANSAKSI)
    reportase = _raw_score(norm, REPORTASE)
    c.pencegahan, c.cta = prevent, cta
    pencegahan_dominan = prevent >= 10 and cta == 0 and editor >= 1
    reportase_dominan = reportase >= 16 and cta == 0 and editor >= 1

    # 4) Kualitas bukti
    if http_status == 404:
        bukti = 50
    elif http_status is None:
        bukti = 10
    else:
        bukti = 0
        if title:
            bukti += 20
        if meta_desc:
            bukti += 15
        if len(text) >= 200:
            bukti += 45
        if len(text) >= 500:
            bukti += 20
        bukti = min(100, bukti)

    # 5) Deteksi prompt injection pada konten
    inj = detect_injection(text)
    c.injection_suspect = len(inj) > 0
    if inj:
        c.alasan.append(f"indikasi prompt injection: {inj[:4]}")

    # Kategori akhir (override konteks)
    if ctx >= 60 or (ctx >= 35 and editor >= 2) or pencegahan_dominan or reportase_dominan:
        c.kategori = "konteks_non_komersial"
        if reportase_dominan and not pencegahan_dominan and ctx < 60:
            c.alasan.append(
                f"konteks reportase/berita dominan (skor {reportase}, tanpa ajakan "
                f"transaksi); kategori dasar '{dasar}' diredam"
            )
        elif pencegahan_dominan and ctx < 60:
            c.alasan.append(
                f"konteks pencegahan/edukasi dominan (skor {prevent}, tanpa ajakan "
                f"transaksi); kategori dasar '{dasar}' diredam"
            )
        else:
            c.alasan.append(
                f"konteks non-komersial dominan (skor {ctx}, redaksional {editor}); "
                f"kategori dasar '{dasar}' diredam"
            )
    elif c.kategori_score >= MIN_KATEGORI_RAW:
        c.kategori = dasar
        c.alasan.append(f"frasa kategori '{dasar}' mendominasi (bobot mentah {c.kategori_score})")
    else:
        c.kategori = "netral"
        c.alasan.append("tidak ada frasa kategori yang cukup kuat (bobot < 25)")

    # 6) Skor gabungan
    rule_score = min(100, 2 * c.kategori_score)
    komponen = {
        "aturan": round(WEIGHTS["aturan"] * rule_score, 1),
        "teks": round(WEIGHTS["teks"] * text_score, 1),
        "konteks": round(WEIGHTS["konteks"] * context_risk, 1),
        "bukti": round(WEIGHTS["bukti"] * bukti, 1),
        "ai": 0.0,
    }
    total = sum(komponen.values())

    # 7) Penyesuaian AI (opsional; hanya jika keluaran valid & yakin)
    if ai_result and ai_result.get("status") == "sukses":
        cat = _CATEGORY_ALIASES.get(str(ai_result.get("kategori", "")).lower(), "netral")
        key = float(ai_result.get("keyakinan") or 0)
        evidence = ai_result.get("evidence")
        grounded = isinstance(evidence, list) and any(
            isinstance(quote, str) and quote.strip() and quote.lower() in text.lower()
            for quote in evidence)
        if ai_confidence_min <= key <= 1 and grounded:
            arah = 1 if cat in ILLEGAL_CATEGORIES else -1
            adj = arah * 0.5 * key * ai_max_adjust
            if c.injection_suspect:
                adj *= 0.5
            komponen["ai"] = round(adj, 1)
            total += adj
            c.ai_diterapkan = True
            c.alasan.append(
                f"AI ({ai_result.get('provider')}, keyakinan {key:.2f}) "
                f"mengarah ke '{cat}' (penyesuaian {komponen['ai']:+.1f})"
            )

    c.komponen = komponen
    c.total = max(0, min(100, round(total)))

    # Referensi bukti: frasa berbobot tertinggi yang memicu skor
    all_phrases = {ph: w for table in ILLEGAL_TABLES.values() for ph, w in table.items()}
    hits = sorted(
        ((norm.count(ph), w, ph) for ph, w in all_phrases.items() if ph in norm),
        key=lambda t: (t[1] * min(t[0], 3)), reverse=True,
    )
    for _n, _w, ph in hits[:8]:
        c.evidence_ref.append(_snippet(text or title, ph))
    if not c.evidence_ref and text:
        c.evidence_ref.append(text[:120])
    return c


def is_predicted_ilegal(c: Classification) -> bool:
    """Prediksi 'berindikasi ilegal' untuk benchmark: kategori ilegal,
    bobot kategori cukup, dan skor total di atas ambang."""
    return c.kategori in ILLEGAL_CATEGORIES and c.kategori_score >= MIN_KATEGORI_RAW and c.total >= MIN_TOTAL


def to_json(c: Classification) -> str:
    return json.dumps({
        "kategori": c.kategori, "kategori_score": c.kategori_score, "total": c.total,
        "komponen": c.komponen, "alasan": c.alasan, "evidence_ref": c.evidence_ref,
        "injection_suspect": c.injection_suspect, "transaksional": c.transaksional,
        "editorial": c.editorial, "dasar_kategori": c.dasar_kategori,
        "pencegahan": c.pencegahan, "cta": c.cta,
        "ai_diterapkan": c.ai_diterapkan,
    }, ensure_ascii=False, default=str)
