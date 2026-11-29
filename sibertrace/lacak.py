"""Lacak: korelasi domain baru dengan domain yang diblokir sumber resmi.

Tiga skor dipisah:
- relationship_score: kekuatan keterkaitan (banyak sinyal, bukan satu sinyal).
- risk_score: indikasi risiko dari status blokir resmi + skor Nalar.
- evidence_score: kualitas/banyaknya bukti yang benar-benar tersedia.

Kesimpulan tidak pernah hanya dari satu sinyal. Data historis yang tidak
lengkap menurunkan evidence_score dan tidak boleh menghasilkan 'terkait_kuat'.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import mata
from .models import (Candidate, Domain, DomainFact, Evidence, LacakEvidence,
                     LacakRelation, Report, RiskScore, ScanResult,
                     TilikOfficialCheck, TilikRecord, utcnow)
from .rekam import audit as audit_fn
from .rintis import split_registrable
from .tilik import content_fingerprint as simhash_text

TOKEN_RE = re.compile(r"[\w]+", re.UNICODE)
OFFICIAL_BLOCKED = "diblokir"

SIGNAL_WEIGHTS = {
    "host_sama": 0.55,
    "nama_sama_tld_beda": 0.42,
    "nama_mirip": 0.26,
    "judul_sama": 0.22,
    "konten_mirip": 0.22,
    "visual_mirip": 0.16,
    "registran_sama": 0.18,
}
SIGNAL_GROUPS = {
    "host_sama": "identitas", "nama_sama_tld_beda": "identitas",
    "nama_mirip": "identitas", "judul_sama": "konten",
    "konten_mirip": "konten", "visual_mirip": "visual",
    "registran_sama": "provenance",
}
SIGNAL_QUALITY = {
    "host_sama": 0.60, "nama_sama_tld_beda": 0.35, "nama_mirip": 0.25,
    "judul_sama": 0.55, "konten_mirip": 0.75, "visual_mirip": 0.65,
    "registran_sama": 0.55,
}

class LacakError(RuntimeError):
    pass

def _json(raw: str | None, default):
    try:
        value = json.loads(raw or "")
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default

def _latest_text(db: Session, cand: Candidate) -> str:
    scan = db.scalar(select(ScanResult).where(
        ScanResult.candidate_id == cand.id, ScanResult.stage == "sisir")
        .order_by(ScanResult.id.desc()))
    data = _json(scan.data if scan else "{}", {})
    return " ".join(str(data.get(k, "")) for k in ("judul", "deskripsi", "teks"))[:6000]

def levenshtein(a: str, b: str, limit: int = 2) -> int:
    if a == b:
        return 0
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        row_min = i
        for j, cb in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + (ca != cb)))
            row_min = min(row_min, current[-1])
        if row_min > limit:
            return limit + 1
        previous = current
    return previous[-1]

def _deletions(value: str) -> set[str]:
    out = {value}
    for i in range(len(value)):
        out.add(value[:i] + value[i + 1:])
    return out

class _FingerprintIndex:
    """LSH 4x16-bit untuk SimHash; menghindari pemindaian seluruh kandidat."""
    BANDS = 4
    WIDTH = 16

    def __init__(self):
        self.buckets: dict[tuple[int, int], set[int]] = {}

    def add(self, candidate_id: int, fingerprint: str) -> None:
        try:
            bits = int(fingerprint, 16)
        except (TypeError, ValueError):
            return
        for band in range(self.BANDS):
            key = (band, (bits >> (band * self.WIDTH)) & ((1 << self.WIDTH) - 1))
            self.buckets.setdefault(key, set()).add(candidate_id)

    def query(self, fingerprint: str) -> set[int]:
        try:
            bits = int(fingerprint, 16)
        except (TypeError, ValueError):
            return set()
        out: set[int] = set()
        for band in range(self.BANDS):
            key = (band, (bits >> (band * self.WIDTH)) & ((1 << self.WIDTH) - 1))
            out.update(self.buckets.get(key, set()))
        return out

@dataclass
class _Profile:
    candidate: Candidate
    label: str
    suffix: str
    title_hash: str
    content_fp: str
    visual_fp: str
    registrant: str
    risk: float
    has_history: bool
    verification_kind: str = ""
    evidence_refs: list[str] = field(default_factory=list)

def blocked_ids(db: Session) -> set[int]:
    candidate_id = func.coalesce(
        TilikOfficialCheck.candidate_id, TilikRecord.candidate_id)
    latest_explicit = select(
        candidate_id.label("candidate_id"),
        func.max(TilikOfficialCheck.id).label("check_id"),
    ).outerjoin(TilikRecord, TilikRecord.id == TilikOfficialCheck.tilik_id).where(
        TilikOfficialCheck.status_pemblokiran_resmi.in_(
            ("diblokir", "tidak_diblokir"))
    ).group_by(candidate_id).subquery()
    ids: set[int] = set()
    for check, resolved_candidate_id in db.execute(select(
            TilikOfficialCheck,
            latest_explicit.c.candidate_id).join(
            latest_explicit, TilikOfficialCheck.id == latest_explicit.c.check_id)
            .where(TilikOfficialCheck.status_pemblokiran_resmi == OFFICIAL_BLOCKED)).all():
        if resolved_candidate_id is not None:
            ids.add(resolved_candidate_id)
    return ids

def _chunks(values: list, size: int = 500):
    for start in range(0, len(values), size):
        yield values[start:start + size]

def _profiles(db: Session, rows: list[Candidate], blocked: set[int]) -> dict[int, _Profile]:
    ids = [c.id for c in rows]
    if not ids:
        return {}
    recs: dict[int, TilikRecord] = {}
    risks: dict[int, float] = {}
    for part in _chunks(ids):
        recs.update({r.candidate_id: r for r in db.scalars(select(TilikRecord).where(
            TilikRecord.candidate_id.in_(part))).all()})
        for r in db.scalars(select(RiskScore).where(RiskScore.candidate_id.in_(part))
                            .order_by(RiskScore.id)).all():
            risks[r.candidate_id] = r.total / 100.0
    orgs: dict[int, str] = {}
    hosts = [c.host for c in rows]
    for part in _chunks(hosts):
        for fact, dom in db.execute(select(DomainFact, Domain).join(
                Domain, Domain.id == DomainFact.domain_id).where(
                    DomainFact.fact_type == "registrasi",
                    Domain.host.in_(part))).all():
            data = _json(fact.value, {})
            org = str(data.get("registrant_org") or "").strip().lower() \
                if isinstance(data, dict) else ""
            if org:
                orgs[dom.host] = org
    visual: dict[int, str] = {}
    seen_history: set[int] = set()
    for part in _chunks(ids):
        for ev in db.scalars(select(Evidence).where(
                Evidence.candidate_id.in_(part),
                Evidence.jenis.in_(("mata", "snapshot_html"))).order_by(Evidence.id)).all():
            if ev.jenis == "mata":
                data = _json(ev.konten_text, {})
                sig = data.get("sidik_visual") if isinstance(data, dict) else ""
                if sig:
                    visual[ev.candidate_id] = sig
            elif ev.konten_path and ev.candidate_id not in visual:
                try:
                    from pathlib import Path
                    visual[ev.candidate_id] = mata.visual_signature(
                        Path(ev.konten_path).read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    pass
        seen_history.update(db.scalars(select(ScanResult.candidate_id).where(
            ScanResult.candidate_id.in_(part), ScanResult.stage == "sisir").distinct()))
    out = {}
    for cand in rows:
        label, suffix = split_registrable(cand.host)
        rec = recs.get(cand.id)
        fp = rec.content_fingerprint if rec else ""
        if not fp:
            fp = simhash_text(_latest_text(db, cand))
        out[cand.id] = _Profile(
            candidate=cand, label=label, suffix=suffix,
            title_hash=cand.title_hash or "",
            content_fp=fp, visual_fp=visual.get(cand.id, ""),
            registrant=orgs.get(cand.host, ""),
            risk=risks.get(cand.id, 0.0),
            has_history=bool(rec and (rec.content_fingerprint
                                      or rec.last_internal_check_at))
            or cand.id in seen_history,
            verification_kind="resmi",
            evidence_refs=[cand.url_normatif],
        )
    return out

def _add_signal(signals: list[dict], kode: str, rujukan: str, detail: str) -> None:
    if any(s["kode"] == kode for s in signals):
        return
    signals.append({
        "kode": kode, "grup": SIGNAL_GROUPS[kode], "bobot": SIGNAL_WEIGHTS[kode],
        "kualitas": SIGNAL_QUALITY[kode], "rujukan": rujukan[:512],
        "detail": detail[:500],
    })

def _score(signals: list[dict], source: _Profile, target: _Profile) -> dict:
    groups = {s["grup"] for s in signals}
    raw = sum(s["bobot"] for s in signals)
    if len(groups) == 1 and "host_sama" not in {s["kode"] for s in signals}:
        raw = min(raw, 0.35)
    relationship = round(min(1.0, raw), 4)
    evidence_raw = (sum(s["kualitas"] for s in signals) / len(signals)) if signals else 0.0
    evidence = round(evidence_raw * min(1.0, len(groups) / 2.0), 4)
    if not source.has_history and not target.has_history:
        evidence = round(min(evidence, 0.40), 4)
    official = 1.0
    risk = round(min(1.0, 0.45 * source.risk + 0.35 * target.risk
                     + 0.20 * official), 4)
    strong = (len(groups) >= 2 and relationship >= 0.60 and evidence >= 0.45
              and target.has_history)
    review = (len(groups) >= 2 and relationship >= 0.35) or relationship >= 0.45
    verdict = "terkait_kuat" if strong else ("perlu_review" if review else "tidak_terkait")
    explanation = []
    if not target.has_history:
        explanation.append("data historis kandidat baru tidak lengkap")
    if len(groups) < 2:
        explanation.append("hanya satu kelompok sinyal; tidak disimpulkan kuat")
    if not signals:
        explanation.append("tidak ada sinyal yang cocok")
    if strong:
        explanation.append("minimal dua kelompok sinyal independen dan bukti memadai")
    return {"relationship_score": relationship, "risk_score": risk,
            "evidence_score": evidence, "signal_groups": len(groups),
            "verdict": verdict, "explanation": explanation}

def _matches(db: Session, blocked: dict[int, _Profile],
             new: dict[int, _Profile]) -> dict[tuple[int, int], list[dict]]:
    by_host: dict[str, int] = {}
    by_label: dict[str, list[int]] = {}
    by_label_delete: dict[str, set[int]] = {}
    by_title: dict[str, list[int]] = {}
    by_org: dict[str, list[int]] = {}
    content_index = _FingerprintIndex()
    visual_index = _FingerprintIndex()
    for cid, p in blocked.items():
        by_host[p.candidate.host] = cid
        by_label.setdefault(p.label, []).append(cid)
        for variant in _deletions(p.label):
            by_label_delete.setdefault(variant, set()).add(cid)
        if p.title_hash:
            by_title.setdefault(p.title_hash, []).append(cid)
        if p.registrant:
            by_org.setdefault(p.registrant, []).append(cid)
        if p.content_fp:
            content_index.add(cid, p.content_fp)
        if p.visual_fp:
            visual_index.add(cid, p.visual_fp)

    pairs: dict[tuple[int, int], list[dict]] = {}
    for cid, p in new.items():
        candidate_pairs: dict[int, list[dict]] = {}
        def add(bid: int, kode: str, ref: str, detail: str):
            candidate_pairs.setdefault(bid, [])
            _add_signal(candidate_pairs[bid], kode, ref, detail)

        bid = by_host.get(p.candidate.host)
        if bid is not None:
            add(bid, "host_sama", p.candidate.url_normatif,
                "host identik dengan domain yang diblokir resmi")
        for bid in by_label.get(p.label, []):
            if bid != by_host.get(p.candidate.host):
                add(bid, "nama_sama_tld_beda", p.candidate.url_normatif,
                    f"label '{p.label}' sama pada ekstensi berbeda")
        if len(p.label) >= 4:
            near = set(by_label.get(p.label, []))
            for variant in _deletions(p.label):
                near.update(by_label_delete.get(variant, set()))
            for bid in near:
                other = blocked[bid]
                if other.label == p.label:
                    continue
                if levenshtein(p.label, other.label, limit=1) <= 1:
                    add(bid, "nama_mirip", p.candidate.url_normatif,
                        f"label '{p.label}' mirip '{other.label}' (jarak edit <=1)")
        if p.title_hash:
            for bid in by_title.get(p.title_hash, []):
                add(bid, "judul_sama", p.candidate.url_normatif,
                    "judul ternormalisasi sama (indikasi rebranding)")
        for bid in content_index.query(p.content_fp) if p.content_fp else set():
            source = blocked[bid]
            if source.content_fp and \
                    (int(source.content_fp, 16) ^ int(p.content_fp, 16)).bit_count() <= 10:
                add(bid, "konten_mirip", p.candidate.url_normatif,
                    "SimHash konten berjarak <=10")
        for bid in visual_index.query(p.visual_fp) if p.visual_fp else set():
            source = blocked[bid]
            if source.visual_fp and \
                    (int(source.visual_fp, 16) ^ int(p.visual_fp, 16)).bit_count() <= 12:
                add(bid, "visual_mirip", p.candidate.url_normatif,
                    "sidik visual struktural berjarak <=12")
        if p.registrant:
            for bid in by_org.get(p.registrant, []):
                add(bid, "registran_sama", p.candidate.url_normatif,
                    "organisasi registran sama")
        for bid, signals in candidate_pairs.items():
            pairs[(cid, bid)] = signals
    return pairs

LACAK_BATCH_SIZE = 2000

def _candidate_batches(db: Session, blocked: set[int],
                       candidate_ids: list[int] | None):
    if candidate_ids is not None:
        rows = db.scalars(select(Candidate).where(
            Candidate.id.in_(candidate_ids))).all()
        rows = [c for c in rows if c.id not in blocked]
        if rows:
            yield rows
        return
    last = 0
    while True:
        rows = db.scalars(select(Candidate).where(
            Candidate.id > last, ~Candidate.id.in_(blocked))
            .order_by(Candidate.id).limit(LACAK_BATCH_SIZE)).all()
        if not rows:
            return
        last = rows[-1].id
        yield rows

def _signature(signals: list[dict]) -> list[str]:
    return sorted(json.dumps(s, sort_keys=True, ensure_ascii=False)
                  for s in signals)

def _stale_relations(db: Session, produced: set[tuple[int, int]],
                     scope_ids: list[int] | None = None,
                     user_id: int | None = None) -> int:
    query = select(LacakRelation)
    if scope_ids is not None:
        if not scope_ids:
            return 0
        query = query.where(LacakRelation.candidate_id.in_(scope_ids))
    stale = []
    for rel in db.scalars(query).all():
        if (rel.candidate_id, rel.blocked_candidate_id) in produced:
            continue
        if (rel.verdict == "tidak_terkait" and rel.signals == "[]"
                and rel.signal_groups == 0
                and rel.review_status == "belum_direview"):
            # Sudah kanonik; mengulang audit tiap analisis penuh hanya
            # menumbuhkan audit_log tanpa bukti baru.
            continue
        stale.append(rel)
    if not stale:
        return 0
    ids = [rel.id for rel in stale]
    for part in _chunks(ids):
        db.execute(delete(LacakEvidence).where(
            LacakEvidence.relation_id.in_(part)))
    for rel in stale:
        verdict_lama = rel.verdict
        review_lama = rel.review_status
        rel.verdict = "tidak_terkait"
        rel.relationship_score = 0.0
        rel.risk_score = 0.0
        rel.evidence_score = 0.0
        rel.signal_groups = 0
        rel.signals = "[]"
        rel.explanation = json.dumps(
            ["relasi tidak lagi didukung oleh analisis terbaru"],
            ensure_ascii=False)
        rel.review_status = "belum_direview"
        rel.updated_at = utcnow()
        if review_lama != "belum_direview":
            audit_fn(db, "lacak", "review_direset", subjek=f"rel#{rel.id}",
                     detail={"dari": verdict_lama, "ke": "tidak_terkait",
                             "review_sebelumnya": review_lama,
                             "sebab": "relasi_usang"}, user_id=user_id)
        audit_fn(db, "lacak", "relasi_usang", subjek=f"rel#{rel.id}",
                 detail={"dari": verdict_lama, "review_sebelumnya": review_lama},
                 user_id=user_id)
    return len(stale)

def analyze(db: Session, candidate_ids: list[int] | None = None,
            blocked_candidate_ids: list[int] | None = None,
            min_relationship: float = 0.20, persist: bool = True,
            user_id: int | None = None) -> dict:
    full_scope = candidate_ids is None and blocked_candidate_ids is None
    blocked_set = set(blocked_candidate_ids) if blocked_candidate_ids is not None \
        else blocked_ids(db)
    result = {"pasangan": 0, "terkait_kuat": 0, "perlu_review": 0,
              "tidak_terkait": 0, "relasi": []}
    if not blocked_set:
        result["catatan"] = "belum ada blokir resmi"
        if persist:
            if full_scope:
                result["usang"] = _stale_relations(
                    db, set(), user_id=user_id)
            elif candidate_ids is not None:
                result["usang"] = _stale_relations(
                    db, set(), candidate_ids, user_id)
            else:
                result["usang"] = 0
            audit_fn(db, "lacak", "analisis_korelasi", subjek="dataset",
                     detail={"pasangan": 0}, user_id=user_id)
            db.commit()
        return result
    blocked_rows = db.scalars(select(Candidate).where(
        Candidate.id.in_(blocked_set))).all()
    source_profiles = _profiles(db, blocked_rows, blocked_set)
    produced: set[tuple[int, int]] = set()
    for rows in _candidate_batches(db, blocked_set, candidate_ids):
        new_profiles = _profiles(db, rows, blocked_set)
        for (cid, bid), signals in _matches(
                db, source_profiles, new_profiles).items():
            target = new_profiles[cid]
            source = source_profiles[bid]
            score = _score(signals, source, target)
            if score["relationship_score"] < min_relationship:
                continue
            produced.add((cid, bid))
            result["pasangan"] += 1
            result[score["verdict"]] = result.get(score["verdict"], 0) + 1
            if persist:
                rel = db.scalar(select(LacakRelation).where(
                    LacakRelation.candidate_id == cid,
                    LacakRelation.blocked_candidate_id == bid))
                if rel is None:
                    rel = LacakRelation(candidate_id=cid,
                                        blocked_candidate_id=bid)
                    db.add(rel)
                    db.flush()
                changed = (rel.verdict != score["verdict"]
                           or _signature(_json(rel.signals, []))
                           != _signature(signals))
                verdict_lama = rel.verdict
                review_lama = rel.review_status
                rel.verdict = score["verdict"]
                rel.relationship_score = score["relationship_score"]
                rel.risk_score = score["risk_score"]
                rel.evidence_score = score["evidence_score"]
                rel.signal_groups = score["signal_groups"]
                rel.signals = json.dumps(signals, ensure_ascii=False)
                rel.explanation = json.dumps(score["explanation"],
                                              ensure_ascii=False)
                if changed and review_lama != "belum_direview":
                    # Keputusan manusia tidak boleh berubah diam-diam saat
                    # bukti berubah; reset harus tercatat.
                    rel.review_status = "belum_direview"
                    audit_fn(db, "lacak", "review_direset", subjek=f"rel#{rel.id}",
                             detail={"dari": verdict_lama, "ke": score["verdict"],
                                     "review_sebelumnya": review_lama},
                             user_id=user_id)
                rel.updated_at = utcnow()
                db.execute(delete(LacakEvidence).where(
                    LacakEvidence.relation_id == rel.id))
                for signal in signals:
                    db.add(LacakEvidence(
                        relation_id=rel.id, jenis=signal["kode"],
                        rujukan=signal["rujukan"], detail=signal["detail"],
                        hash_sha256=hashlib.sha256(
                            f"{cid}:{bid}:{signal['kode']}:{signal['rujukan']}"
                            .encode()).hexdigest()))
                result["relasi"].append(serialize_relation(db, rel))
            else:
                result["relasi"].append({
                    "candidate_id": cid, "blocked_candidate_id": bid,
                    "url": target.candidate.url_normatif,
                    "url_diblokir": source.candidate.url_normatif,
                    "signals": signals, **score})
    if persist:
        if full_scope:
            result["usang"] = _stale_relations(db, produced, user_id=user_id)
        elif candidate_ids is not None:
            result["usang"] = _stale_relations(
                db, produced, candidate_ids, user_id)
        else:
            result["usang"] = 0
        audit_fn(db, "lacak", "analisis_korelasi", subjek="dataset",
                 detail={"pasangan": result["pasangan"],
                         "terkait_kuat": result["terkait_kuat"],
                         "perlu_review": result["perlu_review"],
                         "usang": result["usang"]},
                 user_id=user_id)
        db.commit()
    return result

def serialize_relation(db: Session, rel: LacakRelation) -> dict:
    cand = db.get(Candidate, rel.candidate_id)
    blocked = db.get(Candidate, rel.blocked_candidate_id)
    evidence = db.scalars(select(LacakEvidence).where(
        LacakEvidence.relation_id == rel.id).order_by(LacakEvidence.id)).all()
    return {
        "id": rel.id,
        "candidate_id": rel.candidate_id,
        "blocked_candidate_id": rel.blocked_candidate_id,
        "url": cand.url_normatif if cand else "",
        "url_diblokir": blocked.url_normatif if blocked else "",
        "verdict": rel.verdict,
        "relationship_score": rel.relationship_score,
        "risk_score": rel.risk_score,
        "evidence_score": rel.evidence_score,
        "signal_groups": rel.signal_groups,
        "signals": _json(rel.signals, []),
        "explanation": _json(rel.explanation, []),
        "review_status": rel.review_status,
        "evidence": [{"jenis": e.jenis, "rujukan": e.rujukan,
                      "detail": e.detail, "hash": e.hash_sha256}
                     for e in evidence],
        "updated_at": rel.updated_at.isoformat() if rel.updated_at else None,
    }

def list_relations(db: Session, verdict: str | None = None, page: int = 1,
                   per_page: int = 50) -> dict:
    query = select(LacakRelation)
    if verdict:
        query = query.where(LacakRelation.verdict == verdict)
    from sqlalchemy import func
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = max(1, page)
    per_page = max(1, min(200, per_page))
    rows = db.scalars(query.order_by(LacakRelation.evidence_score.desc(),
                                     LacakRelation.relationship_score.desc(),
                                     LacakRelation.id.desc())
                      .offset((page - 1) * per_page).limit(per_page)).all()
    return {"total": total, "page": page,
            "items": [serialize_relation(db, r) for r in rows]}

def graph(db: Session, min_evidence: float = 0.1,
          min_relationship: float = 0.2) -> dict:
    rows = db.scalars(select(LacakRelation).where(
        LacakRelation.verdict != "tidak_terkait",
        LacakRelation.evidence_score >= min_evidence,
        LacakRelation.relationship_score >= min_relationship)
        .order_by(LacakRelation.id)).all()
    nodes: dict[int, dict] = {}
    edges = []
    for rel in rows:
        cand = db.get(Candidate, rel.candidate_id)
        blocked = db.get(Candidate, rel.blocked_candidate_id)
        if cand is None or blocked is None:
            continue
        nodes.setdefault(cand.id, {"id": cand.id, "label": cand.host,
                                   "jenis": "kandidat",
                                   "url": cand.url_normatif})
        nodes.setdefault(blocked.id, {"id": blocked.id, "label": blocked.host,
                                      "jenis": "diblokir_resmi",
                                      "url": blocked.url_normatif})
        edges.append({"from": cand.id, "to": blocked.id,
                      "verdict": rel.verdict,
                      "relationship_score": rel.relationship_score,
                      "evidence_score": rel.evidence_score,
                      "risk_score": rel.risk_score,
                      "signal_groups": rel.signal_groups,
                      "signals": [s.get("kode") for s in _json(rel.signals, [])]})
    return {"nodes": list(nodes.values()), "edges": edges,
            "catatan": "Hanya relasi dengan bukti; skor bukan putusan hukum."}
