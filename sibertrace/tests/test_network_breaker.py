import multiprocessing

import pytest

from sibertrace.config import Settings
from sibertrace.ssrf import DbNetworkBreaker, NetworkBlocked


def _fail(path):
    DbNetworkBreaker(path, threshold=2).failure()


def _check(path):
    try:
        DbNetworkBreaker(path, threshold=2).check()
    except NetworkBlocked:
        return True
    return False


def test_breaker_opens_after_threshold_across_instances(tmp_path):
    path = tmp_path / "breaker.sqlite3"
    first = DbNetworkBreaker(path, threshold=2)
    first.failure()
    first.failure()
    with pytest.raises(NetworkBlocked, match="terbuka"):
        DbNetworkBreaker(path, threshold=2).check()


def test_breaker_multiprocess_failures_are_shared(tmp_path):
    path = tmp_path / "breaker.sqlite3"
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(4) as pool:
        pool.map(_fail, [path] * 4)
    with ctx.Pool(1) as pool:
        assert pool.apply(_check, (path,)) is True


def test_breaker_success_resets_consecutive_failures(tmp_path):
    path = tmp_path / "breaker.sqlite3"
    breaker = DbNetworkBreaker(path, threshold=2)
    breaker.failure()
    breaker.success()
    breaker.failure()
    DbNetworkBreaker(path, threshold=2).check()


def test_breaker_corrupt_store_fails_closed(tmp_path):
    path = tmp_path / "breaker.sqlite3"
    path.write_bytes(b"not sqlite")
    with pytest.raises(NetworkBlocked, match="tidak tersedia"):
        DbNetworkBreaker(path, threshold=2).check()


def test_breaker_reset_reopens(tmp_path):
    path = tmp_path / "breaker.sqlite3"
    breaker = DbNetworkBreaker(path, threshold=1)
    breaker.failure()
    with pytest.raises(NetworkBlocked):
        breaker.check()
    breaker.reset()
    breaker.check()


def test_settings_breaker_shared_between_instances(tmp_path):
    a = Settings(data_dir=str(tmp_path), profile="investigasi",
                 network_breaker_threshold=1)
    b = Settings(data_dir=str(tmp_path), profile="investigasi",
                 network_breaker_threshold=1)
    a.network_breaker.failure()
    with pytest.raises(NetworkBlocked):
        b.network_breaker.check()
    other = Settings(data_dir=str(tmp_path), profile="simulasi",
                     network_breaker_threshold=1)
    other.network_breaker.check()
