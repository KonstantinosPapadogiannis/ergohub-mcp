import base64
import json
import time

import httpx
import pytest
import respx

from ergohub_mcp import views
from ergohub_mcp.client import ErgoHubClient, ErgoHubError, decode_claims

BASE = "http://ergohub.test"


def make_jwt(sub="admin1", role="ADMIN", exp_in=3600):
    def b64(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

    claims = {"sub": sub, "role": role, "isVerified": True, "exp": int(time.time()) + exp_in}
    return f"{b64({'alg': 'HS384'})}.{b64(claims)}.sig"


def test_decode_claims_reads_role_and_user():
    ident = decode_claims(make_jwt("maria", "FREELANCER"))
    assert (ident.username, ident.role, ident.verified) == ("maria", "FREELANCER", True)


def _raw_jwt(payload: str) -> str:
    return "h." + base64.urlsafe_b64encode(payload.encode()).rstrip(b"=").decode() + ".sig"


@pytest.mark.parametrize(
    "payload",
    [
        "[1, 2]",  # not an object
        '"sub"',
        '{"sub": "maria", "exp": "soon"}',
        '{"sub": "maria", "exp": null}',
        '{"sub": "maria", "exp": 1e400}',  # infinity
        '{"sub": "maria", "exp": 1.5e300}',  # beyond any date
        '{"sub": 5, "exp": 1}',
        '{"sub": "maria", "exp": 1, "role": ["ADMIN"]}',
        '{"sub": "maria", "exp": 1, "isVerified": "false"}',
        "[" * 100_000 + "]" * 100_000,  # deep enough to exhaust the parser's recursion
    ],
)
def test_odd_claims_are_a_malformed_token_not_a_crash(payload):
    with pytest.raises(ErgoHubError, match="malformed"):
        decode_claims(_raw_jwt(payload))


def test_claims_with_absent_optional_fields_still_decode():
    ident = decode_claims(_raw_jwt('{"sub": "maria", "exp": 1700000000}'))
    assert (ident.username, ident.role, ident.verified, ident.expires_at) == ("maria", "", False, 1700000000)


def test_missing_credentials_is_a_clear_error():
    with pytest.raises(ErgoHubError, match="No ErgoHub credentials"):
        ErgoHubClient(BASE)


@respx.mock
async def test_logs_in_lazily_and_sends_bearer():
    respx.post(f"{BASE}/api/login").respond(200, json={"token": make_jwt()})
    route = respx.get(f"{BASE}/api/user/all").respond(200, json=[])
    c = ErgoHubClient(BASE, username="admin1", password="pw")
    assert await c.get("/api/user/all") == []
    assert route.calls.last.request.headers["Authorization"].startswith("Bearer ")


@respx.mock
async def test_relogs_in_once_on_401():
    login = respx.post(f"{BASE}/api/login").respond(200, json={"token": make_jwt()})
    respx.get(f"{BASE}/api/x").mock(side_effect=[httpx.Response(401), httpx.Response(200, json=[1])])
    c = ErgoHubClient(BASE, username="admin1", password="pw")
    assert await c.get("/api/x") == [1]
    assert login.call_count == 2


@respx.mock
async def test_expired_token_triggers_fresh_login():
    login = respx.post(f"{BASE}/api/login").respond(200, json={"token": make_jwt()})
    respx.get(f"{BASE}/api/x").respond(200, json=[])
    c = ErgoHubClient(BASE, username="a", password="b", token=make_jwt(exp_in=-10))
    await c.get("/api/x")
    assert login.call_count == 1


@respx.mock
async def test_403_becomes_actionable_message():
    respx.get(f"{BASE}/api/user/all").respond(403)
    c = ErgoHubClient(BASE, token=make_jwt(role="FREELANCER"))
    with pytest.raises(ErgoHubError, match="role is not allowed"):
        await c.get("/api/user/all")


@respx.mock
async def test_entity_body_is_never_parsed_when_read_body_false():
    # ErgoHub's approve endpoint returns recursive JSON that contains password hashes
    respx.put(f"{BASE}/api/project/2/approve").respond(200, text='{"client":{"password":"$2a$10$x","projects":[{')
    c = ErgoHubClient(BASE, token=make_jwt())
    assert await c.request("PUT", "/api/project/2/approve", read_body=False) is None


def test_project_view_drops_nested_user_and_password():
    entity = {
        "id": 2,
        "title": "t",
        "projectStatus": "APPROVED",
        "client": {"username": "c1", "password": "$2a$10$secret", "projects": []},
    }
    out = views.project(entity)
    assert out["client"] == "c1"
    assert "$2a$" not in json.dumps(out)
