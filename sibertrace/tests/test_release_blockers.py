"""Release blockers ST-013/014/015/016 regression coverage."""
from __future__ import annotations

import json
import random
import threading

from sqlalchemy import select

from sibertrace import ai_providers, lacak, operasi, tilik
from sibertrace.models import (AIProvider, Candidate, OperationMember,
                               SystemSetting, TilikOfficialCheck, TilikRecord,
                               utcnow)

OFF = {"rintis": False, "impor": False, "pipeline": False,
       "mata": False, "lacak": False, "pantau": False}


def _candidate(db, host: str) -> Candidate:
    cand = Candidate(url_asli=f"https://{host}/", url_normatif=f"https://{host}/",
                     host=host, path="/", dedupe_key=f"key-{host}",
                     simulasi=True, status="kandidat_baru")
    db.add(cand)
    db.flush()
    tilik.ensure_record(db, cand)
    db.commit()
    return cand


def _op(db, settings, name: str, **engines):
    return operasi.create(db, {"nama": name, "config": {"mesin": {**OFF, **engines}}},
                          settings)


def test_st013_changed_candidate_reprocessed_without_new_id(env, monkeypatch):
    settings, app, _ = env
    calls: list[list[int]] = []
    monkeypatch.setattr(operasi, "start_pipeline",
                        lambda db, ids, **kw: calls.append(list(ids)))
    monkeypatch.setattr(operasi, "process_jobs_once", lambda *a, **kw: 0)
    with app.state.session_factory() as db:
        cand = _candidate(db, "st013.example")
        op = _op(db, settings, "st013", pipeline=True)
        operasi.run_cycle(db, settings, op.id)
        assert calls == [[cand.id]]
        first_version = db.scalar(select(OperationMember.pipeline_version).where(
            OperationMember.operation_id == op.id,
            OperationMember.candidate_id == cand.id))
        assert first_version
        cand.catatan = "berubah setelah siklus pertama"
        cand.updated_at = utcnow()
        db.commit()
        operasi.run_cycle(db, settings, op.id)
        assert calls == [[cand.id], [cand.id]]
        second_version = db.scalar(select(OperationMember.pipeline_version).where(
            OperationMember.operation_id == op.id,
            OperationMember.candidate_id == cand.id))
        assert second_version != first_version
        operasi.run_cycle(db, settings, op.id)
        assert len(calls) == 2


def test_st013_pipeline_writes_do_not_requeue_forever(env, monkeypatch):
    settings, app, _ = env
    calls: list[list[int]] = []
    monkeypatch.setattr(operasi, "start_pipeline",
                        lambda db, ids, **kw: calls.append(list(ids)))

    writes = 0

    def pipeline_writes_candidate(db, *args, **kwargs):
        nonlocal writes
        writes += 1
        if writes == 1:
            cand = db.scalar(select(Candidate).where(
                Candidate.host == "st013-loop.example"))
            cand.catatan = "ditulis pipeline"
            cand.updated_at = utcnow()
            db.commit()
        return 1

    monkeypatch.setattr(operasi, "process_jobs_once", pipeline_writes_candidate)
    with app.state.session_factory() as db:
        _candidate(db, "st013-loop.example")
        op = _op(db, settings, "st013-loop", pipeline=True)
        operasi.run_cycle(db, settings, op.id)
        operasi.run_cycle(db, settings, op.id)
        operasi.run_cycle(db, settings, op.id)
        assert len(calls) == 1


def test_st014_membership_and_stats_isolated_between_operations(env, monkeypatch):
    settings, app, _ = env
    monkeypatch.setattr(operasi, "start_pipeline", lambda db, ids, **kw: None)
    monkeypatch.setattr(operasi, "process_jobs_once", lambda *a, **kw: 0)
    with app.state.session_factory() as db:
        mine = _candidate(db, "st014-mine.example")
        theirs = _candidate(db, "st014-theirs.example")
        first = _op(db, settings, "pertama", pipeline=True)
        second = _op(db, settings, "kedua", pipeline=True)
        first_id, second_id = first.id, second.id
        mine_id, theirs_id = mine.id, theirs.id

    def run_selected(op_id, candidate_id, page):
        with app.state.session_factory() as db:
            op = db.get(operasi.OperationRun, op_id)
            op.checkpoint = json.dumps({"kandidat_terakhir": candidate_id - 1})
            op.limits = json.dumps({"max_kandidat_per_siklus": page})
            db.commit()
            operasi.run_cycle(db, settings, op_id)

    run_selected(first_id, mine_id, 1)
    run_selected(second_id, theirs_id, 1)
    with app.state.session_factory() as db:
        mine = db.get(Candidate, mine_id)
        first = db.get(operasi.OperationRun, first_id)
        second = db.get(operasi.OperationRun, second_id)
        rec = db.scalar(select(TilikRecord).where(TilikRecord.candidate_id == mine.id))
        rec.status_review = "disetujui"
        db.add(TilikOfficialCheck(candidate_id=mine.id, url=mine.url_asli,
                                  status_verifikasi_resmi="valid",
                                  sumber="uji", external_ref="st014"))
        db.commit()
        stats_first = operasi._stats(db, first.id)
        stats_second = operasi._stats(db, second.id)
        assert stats_first["kandidat"] == 1
        assert stats_second["kandidat"] == 1
        assert stats_first["tilik"] == 1
        assert stats_second["tilik"] == 1
        members_first = {m.candidate_id for m in db.scalars(select(OperationMember).where(
            OperationMember.operation_id == first.id)).all()}
        members_second = {m.candidate_id for m in db.scalars(select(OperationMember).where(
            OperationMember.operation_id == second.id)).all()}
        assert members_first == {mine_id}
        assert members_second == {theirs_id}


def test_st015_all_external_provider_entrypoints_fail_closed_in_simulation(env, monkeypatch):
    settings, app, _ = env
    with app.state.session_factory() as db:
        provider = AIProvider(slug="remote-entrypoints", nama="Remote",
                              endpoint="https://api.example.com/v1", tipe="api",
                              koneksi="jaringan", auth_mode="none", enabled=True,
                              available=True)
        db.add(provider)
        db.commit()
        called = []
        monkeypatch.setattr(ai_providers, "_request_json",
                            lambda *a, **k: called.append(1))
        assert ai_providers.network_allowed(db, settings, provider) is False
        assert ai_providers.check_connection(db, settings, provider)["mode"] == "mock"
        assert ai_providers.discover(db, settings, provider)[1] == "mock"
        assert called == []
        from sibertrace.ai import provider_from_row
        from sibertrace.ai_providers import ProviderConfigError
        try:
            provider_from_row(provider, "model", settings)
        except Exception:
            pass
        else:
            raise AssertionError("direct provider adapter must reject simulation")
        try:
            ai_providers.preview_provider(db, settings, provider.slug)
        except ProviderConfigError:
            pass
        else:
            raise AssertionError("simulation must reject remote provider preview")


def test_st014_concurrent_operations_share_bank_without_cross_stats(env, monkeypatch):
    settings, app, _ = env
    monkeypatch.setattr(operasi, "start_pipeline", lambda db, ids, **kw: None)
    monkeypatch.setattr(operasi, "process_jobs_once", lambda *a, **kw: 0)
    with app.state.session_factory() as db:
        cand = _candidate(db, "st014-shared.example")
        first = _op(db, settings, "bersama-1", pipeline=True)
        second = _op(db, settings, "bersama-2", pipeline=True)
        first_id, second_id = first.id, second.id
    barrier = threading.Barrier(2)
    errors: list[str] = []

    def run(op_id):
        with app.state.session_factory() as db:
            barrier.wait(timeout=10)
            try:
                operasi.run_cycle(db, settings, op_id)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=run, args=(first_id,)),
               threading.Thread(target=run, args=(second_id,))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    if errors:
        raise AssertionError(errors)
    with app.state.session_factory() as db:
        for op_id in (first_id, second_id):
            member_ids = {m.candidate_id for m in db.scalars(select(OperationMember).where(
                OperationMember.operation_id == op_id)).all()}
            assert member_ids == {cand.id}
            assert operasi._stats(db, op_id)["kandidat"] == 1


def test_st016_index_recall_matches_exact_reference():
    random.seed(20261129)
    fingerprints = {cid: random.getrandbits(64) for cid in range(1, 241)}
    reference = lambda value: {cid for cid, fp in fingerprints.items()
                               if (fp ^ value).bit_count() <= 12}
    index = lacak._FingerprintIndex()
    for cid, bits in fingerprints.items():
        index.add(cid, f"{bits:016x}")
    probes = [random.getrandbits(64) for _ in range(160)]
    probes += [bits ^ sum(1 << bit for bit in random.sample(range(64), distance))
               for bits in fingerprints.values() for distance in (10, 11, 12)]
    for probe_bits in probes:
        assert reference(probe_bits) <= index.query(f"{probe_bits:016x}")


def test_st016_boundary_distances_and_configs():
    index = lacak._FingerprintIndex()
    base = 0
    index.add(7, f"{base:016x}")
    for distance, must_match in ((10, True), (12, True), (13, False)):
        mask = sum(1 << bit for bit in range(distance))
        assert (7 in index.query(f"{base ^ mask:016x}")) is must_match


def test_st016_missing_and_invalid_fingerprints_are_ignored():
    index = lacak._FingerprintIndex()
    index.add(1, "")
    index.add(2, "bukan-hex")
    index.add(3, "ffffffffffffffff")
    assert index.query("") == set()
    assert index.query("zzzz") == set()
    assert index.query("ffffffffffffffff") == {3}
    assert index.query("0000000000000000") == set()


def test_st015_simulation_profile_is_fail_closed(env, monkeypatch):
    settings, app, _ = env
    with app.state.session_factory() as db:
        for key, value in (("network_kill_switch", "false"),
                           ("izin.jaringan", '{"aktif": true}'),
                           ("ai.egress_test", "true")):
            db.add(SystemSetting(key=key, value=value))
        provider = AIProvider(slug="remote-release", nama="Remote",
                              endpoint="https://api.example.com/v1", tipe="api",
                              koneksi="jaringan", auth_mode="none", enabled=True,
                              available=True)
        db.add(provider)
        db.commit()
        assert ai_providers.network_allowed(db, settings, provider) is False
        calls = []
        monkeypatch.setattr(ai_providers, "_request_json",
                            lambda *a, **kw: calls.append(1))
        assert ai_providers.check_connection(db, settings, provider)["mode"] == "mock"
        assert ai_providers.discover(db, settings, provider)[1] == "mock"
        assert calls == []
        from sibertrace.ai_providers import ProviderConfigError
        try:
            ai_providers.preview_provider(db, settings, provider.slug)
        except ProviderConfigError:
            pass
        else:
            raise AssertionError("simulation must reject remote provider preview")
