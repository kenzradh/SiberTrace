from sibertrace.urls import dedupe_key, normalize_url, validate_competition_url


def test_valid_url_diterima():
    assert validate_competition_url("https://example.com/artikel") is None


def test_http_diterima():
    assert validate_competition_url("http://example.com") is None


def test_url_pendek_tanpa_skema_dianggap_https():
    assert validate_competition_url("example.com/halaman") is None
    assert normalize_url("example.com/halaman") == "https://example.com/halaman"


def test_skema_ditolak():
    assert "skema" in validate_competition_url("ftp://example.com")


def test_port_ditolak():
    err = validate_competition_url("https://example.com:8080")
    assert err and "port" in err


def test_userinfo_ditolak():
    err = validate_competition_url("https://user:pass@example.com/")
    assert err and "kredensial" in err


def test_ip_ditolak():
    assert "IP" in (validate_competition_url("https://192.168.1.1/") or "")


def test_localhost_ditolak():
    assert validate_competition_url("https://localhost/") is not None


def test_panjang_ditolak():
    err = validate_competition_url("https://example.com/" + "a" * 400)
    assert err and "300" in err


def test_dedupe_keseluruhan():
    assert dedupe_key("https://www.example.com/?v=1") == "example.com"
    assert dedupe_key("http://example.com/") == "example.com"
    assert dedupe_key("https://EXAMPLE.com/a") == dedupe_key("https://example.com/a")
    assert dedupe_key("https://example.com/A") != dedupe_key("https://example.com/a")
    assert dedupe_key("https://sub.example.com/x") != dedupe_key("https://example.com/x")


def test_dedupe_path_peka_huruf_besar():
    assert dedupe_key("https://example.com/Tampil") != dedupe_key("https://example.com/tampil")


def test_dedupe_trailing_slash_sama():
    assert dedupe_key("https://example.com/artikel/") == dedupe_key("https://example.com/artikel")


def test_dedupe_fragmen_query_diabaikan():
    assert dedupe_key("https://example.com/a?x=1#y") == dedupe_key("https://example.com/a")
