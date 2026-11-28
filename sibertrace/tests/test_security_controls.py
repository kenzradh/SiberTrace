"""Focused origin and existing authorization contract regressions; no real DB."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from sibertrace import security
from sibertrace.deps import get_user
from sibertrace.models import ROLE_PERMS


def request(headers=None, scheme="https", host="example.test"):
    values = {"host": host, **(headers or {})}
    return Request({
        "type": "http", "method": "POST", "scheme": scheme,
        "path": "/api/auth/me", "query_string": b"",
        "server": ("example.test", 443),
        "headers": [(key.lower().encode(), value.encode())
                    for key, value in values.items()],
    })


@pytest.mark.parametrize("scheme,host,origin,expected", [
    ("https", "example.test", "https://example.test", True),
    ("https", "example.test", "http://example.test", False),
    ("http", "example.test", "https://example.test", False),
    ("https", "example.test", "https://example.test:443", True),
    ("https", "example.test:443", "https://example.test", True),
    ("http", "example.test", "http://example.test:80", True),
    ("http", "example.test:80", "http://example.test", True),
    ("https", "EXAMPLE.test", "https://example.TEST", True),
    ("https", "example.test:8443", "https://example.test:8443", True),
    ("https", "example.test", "https://example.test:8443", False),
    ("https", "example.test", "https://other.test", False),
    ("https", "[::1]", "https://[::1]:443", True),
    ("https", "[::1]:8443", "https://[::1]:8443", True),
    ("https", "example.test", "null", False),
    ("https", "example.test", "//example.test", False),
    ("https", "example.test", "ftp://example.test", False),
    ("https", "example.test", "javascript://example.test", False),
    ("https", "example.test", "https://user:pass@example.test", False),
    ("https", "example.test", "https://@example.test", False),
    ("https", "example.test", "https://example.test:bad", False),
    ("https", "example.test", "https://example.test:65536", False),
    ("https", "example.test", "https://[::1", False),
    ("https", "example.test", "https://", False),
    ("https", "example.test", " https://example.test", False),
    ("https", "example.test", "https://exam\tple.test", False),
    ("https", "example.test", "https://example.test:", False),
    ("ftp", "example.test", "ftp://example.test", False),
    ("https", "user@example.test", "https://user@example.test", False),
    ("https", "example.test:bad", "https://example.test:bad", False),
    ("https", "", "https://example.test", False),
])
def test_same_origin(scheme, host, origin, expected):
    assert security.same_origin(request({"origin": origin}, scheme, host)) is expected


def test_referer_fallback_and_origin_precedence():
    referer = "https://example.test:443/page?query=value"
    assert security.same_origin(request({"referer": referer}))
    assert not security.same_origin(request())
    assert not security.same_origin(request({"origin": "null", "referer": referer}))
    assert not security.same_origin(request({"origin": "http://example.test",
                                             "referer": referer}))


@pytest.mark.parametrize("role", [*ROLE_PERMS, "unknown"])
@pytest.mark.parametrize("permission", sorted(set().union(*ROLE_PERMS.values()) - {"*"})
                         + ["unlisted:permission"])
def test_require_perm_preserves_role_contract(monkeypatch, role, permission):
    user = SimpleNamespace(role=role)
    monkeypatch.setattr(security, "require_user", lambda db, req: user)
    dependency = security.require_perm(permission)
    permissions = ROLE_PERMS.get(role, set())
    if "*" in permissions or permission in permissions:
        assert dependency(request(), db=object()) is user
    else:
        with pytest.raises(HTTPException) as exc:
            dependency(request(), db=object())
        assert exc.value.status_code == 403


@pytest.mark.parametrize("headers,token", [
    ({"cookie": "sibertrace_session=cookie-token"}, "cookie-token"),
    ({"cookie": "sibertrace_session=cookie-token",
      "authorization": "Bearer bearer-token"}, "bearer-token"),
    ({"authorization": "Bearer bearer-token"}, "bearer-token"),
    ({}, ""),
])
def test_get_user_uses_existing_session_auth(monkeypatch, headers, token):
    user = SimpleNamespace(role="analyst")
    verify = Mock(return_value=user)
    monkeypatch.setattr(security, "verify_session", verify)
    db = object()
    assert get_user(request(headers), db=db) is user
    verify.assert_called_once_with(db, token)


def test_get_user_rejects_invalid_session(monkeypatch):
    monkeypatch.setattr(security, "verify_session", lambda db, token: None)
    with pytest.raises(HTTPException) as exc:
        get_user(request(), db=object())
    assert exc.value.status_code == 401
