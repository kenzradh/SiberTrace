"""Exercise real API guards; never run workers or permitted business actions."""
import inspect
import secrets
from datetime import timedelta

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from sibertrace.api import router
from sibertrace.deps import get_user
from sibertrace.routers.ai_providers import router as ai_providers_router
from sibertrace.routers.lacak import router as lacak_router
from sibertrace.routers.mata import router as mata_router
from sibertrace.routers.operasi import router as operasi_router
from sibertrace.routers.pantau import router as pantau_router
from sibertrace.routers.rintis import router as rintis_router
from sibertrace.routers.tilik import router as tilik_router
from sibertrace.security import COOKIE_NAME, require_perm


# Expected policy snapshot reviewed by hand. Route guards are checked against
# this table; least-privilege assertions below guard the sensitive grants.
EXPECTED_ROLE_PERMS = {
    "admin": {"*"},
    "analyst": {"kendali:read", "jelajah:read", "jelajah:write", "pipeline:run",
                "sidik:read", "bukti:read", "bukti:write", "lapor:read",
                "rekam:read", "settings:read", "tilik:read",
                "rintis:read", "rintis:write", "lacak:read", "lacak:write",
                "mata:read", "mata:write", "pantau:read",
                "operasi:read", "operasi:manage"},
    "reviewer": {"kendali:read", "jelajah:read", "sidik:read", "sidik:review",
                 "bukti:read", "bukti:write", "lapor:read", "rekam:read",
                 "settings:read", "tilik:read",
                 "lacak:read", "mata:read", "pantau:read", "operasi:read"},
    "operator": {"kendali:read", "jelajah:read", "sidik:read", "bukti:read",
                 "lapor:read", "lapor:manage", "rekam:read",
                 "tilik:read", "tilik:manage", "tilik:official",
                 "rintis:read", "lacak:read", "mata:read",
                 "pantau:read", "pantau:manage", "operasi:read"},
    "unknown": set(),
}
PUBLIC_ROUTES = {
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/logout"),
    ("GET", "/api/health"),
}
PERMISSION_CODE = require_perm("unused").__code__


def _guards(dependant):
    """Walk FastAPI's dependency tree, including nested dependencies."""
    result = set()
    if dependant.call is get_user:
        result.add(None)  # Authentication-only routes do not impose role policy.
    elif getattr(dependant.call, "__code__", None) is PERMISSION_CODE:
        result.add(inspect.getclosurevars(dependant.call).nonlocals["perm"])
    for child in dependant.dependencies:
        result.update(_guards(child))
    return result


def _walk_routes(routes):
    """Flatten included routers; FastAPI 0.165 wraps them in _IncludedRouter."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
            continue
        original = getattr(route, "original_router", None)
        if original is not None:
            yield from _walk_routes(original.routes)

def _inventory(routes):
    return {
        (method, route.path): (route, _guards(route.dependant))
        for route in _walk_routes(routes)
        if route.path.startswith("/api/")
        for method in sorted(route.methods)
    }


ROUTES = _inventory([*router.routes, *ai_providers_router.routes,
                     *tilik_router.routes, *rintis_router.routes,
                     *lacak_router.routes, *mata_router.routes,
                     *pantau_router.routes, *operasi_router.routes])
PROTECTED = [(method, path) for (method, path), (_, guards) in ROUTES.items() if guards]
DENIED_ROLES = [
    (method, path, role)
    for method, path in PROTECTED
    for role, permissions in EXPECTED_ROLE_PERMS.items()
    if "*" not in permissions
    and any(perm is not None and perm not in permissions
            for perm in ROUTES[method, path][1])
]


@pytest.fixture(scope="module")
def matrix_client(tmp_path_factory):
    from sibertrace import pipeline
    from sibertrace.app import create_app
    from sibertrace.config import Settings
    from sibertrace.models import Session, User, utcnow

    settings = Settings(
        _env_file=None,
        data_dir=str(tmp_path_factory.mktemp("authorization-matrix")),
        profile="simulasi", rate_limit_per_min=100_000,
    )
    # Only background scheduling is disabled; auth, DB, CSRF and routing stay real.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pipeline, "worker_loop", lambda app: None)
        app = create_app(settings, run_seed=True)
        with TestClient(app) as client:
            tokens = {}
            with app.state.session_factory() as db:
                for role in EXPECTED_ROLE_PERMS:
                    user = User(username=f"matrix-{role}", password=secrets.token_hex(32),
                                role=role)
                    db.add(user)
                    db.flush()
                    token = secrets.token_hex(32)
                    db.add(Session(id=token, user_id=user.id,
                                   expires_at=utcnow() + timedelta(hours=1)))
                    tokens[role] = token
                    if role == "admin":
                        expired_user_id = user.id
                db.commit()
            yield app, client, tokens, expired_user_id
        app.state.session_factory.kw["bind"].dispose()


def _request(client, method, path, token=None):
    route = ROUTES[method, path][0]
    values = {
        name: (-999_999 if converter.__class__.__name__ == "IntegerConvertor"
               or name.endswith("_id") else "authorization-matrix-missing")
        for name, converter in route.param_convertors.items()
    }
    url = str(route.url_path_for(route.name, **values))
    client.cookies.clear()
    if token is not None:
        client.cookies.set(COOKIE_NAME, token)
    return client.request(method, url, json={}, headers={"Origin": "http://testserver"})


def test_route_inventory_and_literal_policy(matrix_client):
    from sibertrace.models import ROLE_PERMS

    app, _, _, _ = matrix_client
    actual = _inventory(app.routes)
    assert {key: guards for key, (_, guards) in actual.items()} == {
        key: guards for key, (_, guards) in ROUTES.items()
    }
    assert {key for key, (_, guards) in actual.items() if not guards} == PUBLIC_ROUTES
    assert ROLE_PERMS == {role: perms for role, perms in EXPECTED_ROLE_PERMS.items()
                          if role != "unknown"}
    assert PROTECTED and DENIED_ROLES


def test_sensitive_grants_stay_narrow():
    from sibertrace.models import ROLE_PERMS

    for role in ("analyst", "reviewer", "operator"):
        assert "settings:write" not in ROLE_PERMS[role]
    for role in ("analyst", "reviewer"):
        assert not ({"lapor:manage", "tilik:manage", "tilik:official",
                     "pantau:manage"} & ROLE_PERMS[role])
    assert ROLE_PERMS["reviewer"].isdisjoint({"rintis:write", "lacak:write",
                                              "mata:write", "operasi:manage"})
    assert ROLE_PERMS["operator"].isdisjoint({"lacak:write", "operasi:manage",
                                              "rintis:write"})


@pytest.mark.parametrize("role", list(EXPECTED_ROLE_PERMS))
def test_real_sessions_work_on_authentication_only_route(matrix_client, role):
    _, client, tokens, _ = matrix_client
    response = _request(client, "GET", "/api/auth/me", tokens[role])
    assert response.status_code == 200
    assert response.json()["role"] == role


@pytest.mark.parametrize("method,path", PROTECTED,
                         ids=[f"{method} {path}" for method, path in PROTECTED])
@pytest.mark.parametrize("identity", ["anonymous", "expired"])
def test_protected_routes_reject_invalid_sessions(matrix_client, method, path, identity):
    from sibertrace.models import Session, utcnow

    app, client, _, expired_user_id = matrix_client
    token = None
    if identity == "expired":
        # Fresh expired row for each route: verify expiry, not merely missing token.
        token = secrets.token_hex(32)
        with app.state.session_factory() as db:
            db.add(Session(id=token, user_id=expired_user_id,
                           expires_at=utcnow() - timedelta(minutes=1)))
            db.commit()
    response = _request(client, method, path, token)
    assert response.status_code == 401, (method, path, identity, response.status_code)
    assert response.json() == {"detail": "Sesi tidak valid atau kedaluwarsa"}
    if token:
        with app.state.session_factory() as db:
            assert db.get(Session, token) is None


@pytest.mark.parametrize("method,path,role", DENIED_ROLES,
                         ids=[f"{role} {method} {path}" for method, path, role in DENIED_ROLES])
def test_routes_reject_roles_without_permission(matrix_client, method, path, role):
    _, client, tokens, _ = matrix_client
    response = _request(client, method, path, tokens[role])
    assert response.status_code == 403, (method, path, role, response.status_code)
    assert response.json() == {"detail": "Akses ditolak untuk role ini"}
