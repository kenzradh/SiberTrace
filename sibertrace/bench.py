"""Benchmark klasifikasi Nalar pada dataset sintetis.

Menjalankan pipeline penuh pada DB segar (mode simulasi), lalu menghitung
precision/recall/F1/FPR/FNR, laju deduplikasi, waktu, dan RAM. Hasil nyata
dicetak dan disimpan di <data_dir>/bench/. Jalankan: python -m sibertrace.bench
"""
from __future__ import annotations

import json
import resource
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone

from sqlalchemy import func, select

from .config import Settings
from .db import Base, make_engine, new_session_factory
from .models import Candidate, Evidence, Job, RiskScore, ScanResult


def _fresh_env(tmpdir: str) -> tuple[Settings, object]:
    settings = Settings(data_dir=tmpdir)
    settings.retry_backoff_s = 0.0
    engine = make_engine(str(settings.db_path))
    from .rekam import enable_append_only
    enable_append_only(engine)
    return settings, engine


def _latest_scan(db, cand_id: int):
    return db.scalar(select(ScanResult).where(
        ScanResult.candidate_id == cand_id, ScanResult.stage == "sisir"
    ).order_by(ScanResult.id.desc()))


def run(settings: Settings, engine) -> dict:
    from alembic import command
    from .app import _alembic_cfg
    command.upgrade(_alembic_cfg(settings), "head")

    factory = new_session_factory(engine)
    db = factory()
    t0 = time.monotonic()
    from .seed import seed
    seed(db, settings, run_pipeline=True)

    with open(settings.fixtures_path, encoding="utf-8") as f:
        data = json.load(f)
    dups = data.get("duplicates", [])

    # Laju deduplikasi: impor ulang URL duplikat yang diketahui
    from .sources import import_urls
    dup_correct = 0
    for d in dups:
        r = import_urls(db, [d["url"]])
        if r["ringkasan"]["duplikat"] >= 1:
            dup_correct += 1
    dedup_rate = (dup_correct / len(dups)) if dups else 1.0

    # Klasifikasi deterministik + prediksi per kandidat
    from .nalar import classify, is_predicted_ilegal
    rows = db.scalars(select(Candidate)).all()
    konsisten = True
    pred = {}
    for c in rows:
        scan = _latest_scan(db, c.id)
        if scan is None:
            continue
        d = json.loads(scan.data or "{}")
        cc = classify(title=d.get("judul", ""), meta_desc=d.get("deskripsi", ""),
                      text=d.get("teks", ""), host=c.host, http_status=d.get("status"))
        risk = db.scalar(select(RiskScore).where(RiskScore.candidate_id == c.id))
        if risk is not None and risk.total != cc.total and not risk.ai_aktif:
            konsisten = False
        pred[c.id] = is_predicted_ilegal(cc)

    # Label vs prediksi
    sites = {}
    for s in data["sites"]:
        from .urls import normalize_url
        sites[normalize_url(s["url"])] = s
    tp = fp = tn = fn = 0
    detail = []
    for c in rows:
        site = sites.get(c.url_normatif)
        if site is None:
            continue
        label = site.get("label")
        if label in ("mati", "error"):
            continue
        p = pred.get(c.id, False)
        exp = label == "ilegal"
        if p and exp:
            tp += 1
        elif p and not exp:
            fp += 1
        elif not p and exp:
            fn += 1
        else:
            tn += 1
        risk = db.scalar(select(RiskScore).where(RiskScore.candidate_id == c.id))
        detail.append({
            "url": c.url_normatif, "label": label, "prediksi_ilegal": p,
            "kategori": risk.kategori if risk else None,
            "total": risk.total if risk else None,
        })

    n_unique = db.scalar(select(func.count(Candidate.id)))
    n_sites = len(data["sites"])
    dedup_internal = n_unique == n_sites

    wall = time.monotonic() - t0
    ru = resource.getrusage(resource.RUSAGE_SELF)
    n_jobs = db.scalar(select(func.count(Job.id)))
    n_evidence = db.scalar(select(func.count(Evidence.id)))
    m_p = round(tp / (tp + fp), 3) if (tp + fp) else None
    m_r = round(tp / (tp + fn), 3) if (tp + fn) else None
    m_f1 = round(2 * m_p * m_r / (m_p + m_r), 3) if (m_p and m_r) else None
    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "versi_pipeline": 1,
        "ai": settings.ai_default_provider,
        "jumlah_situs": n_sites,
        "jumlah_kandidat_unik": n_unique,
        "dedup_internal_ok": dedup_internal,
        "dedup_rate_url_diketahui": round(dedup_rate, 3),
        "metrik": {
            "precision": m_p, "recall": m_r, "f1": m_f1,
            "fpr": round(fp / (fp + tn), 3) if (fp + tn) else None,
            "fnr": round(fn / (fn + tp), 3) if (fn + tp) else None,
            "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        },
        "waktu_dtk": round(wall, 2),
        "ram_peak_mb": round(ru.ru_maxrss / 1024, 1),
        "konsistensi_rerun": konsisten,
        "jumlah_jobs": n_jobs,
        "jumlah_bukti": n_evidence,
        "detail": detail,
    }
    db.close()
    return results


def main() -> int:
    keep = "--keep" in sys.argv
    tmp = "sibertrace_data" if keep else tempfile.mkdtemp(prefix="sibertrace-bench-")
    ai = "none"
    if "--ai" in sys.argv:
        ai = sys.argv[sys.argv.index("--ai") + 1]
    dataset = "sites.json"
    if "--dataset" in sys.argv:
        dataset = sys.argv[sys.argv.index("--dataset") + 1]
    settings, engine = _fresh_env(tmp)
    settings.fixtures_file = dataset
    settings.ai_default_provider = ai
    results = run(settings, engine)
    if keep:
        out = settings.bench_dir / f"bench-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
        out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"hasil disimpan: {out}")
    else:
        shutil.rmtree(tmp, ignore_errors=True)
    m = results["metrik"]
    print(json.dumps({
        "precision": m["precision"], "recall": m["recall"], "f1": m["f1"],
        "fpr": m["fpr"], "fnr": m["fnr"], "dedup_rate": results["dedup_rate_url_diketahui"],
        "dedup_internal_ok": results["dedup_internal_ok"],
        "konsistensi_rerun": results["konsistensi_rerun"],
        "waktu_dtk": results["waktu_dtk"], "ram_peak_mb": results["ram_peak_mb"],
        "ai": results["ai"], "tp": m["tp"], "fp": m["fp"], "tn": m["tn"], "fn": m["fn"],
    }, ensure_ascii=False, indent=2))
    print("detail per situs:")
    for d in results["detail"]:
        print(f"  {d['url']:<40} label={d['label']:<8} pred={'ILEGAL' if d['prediksi_ilegal'] else 'legal':<7} "
              f"skor={d['total']} kategori={d['kategori']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
