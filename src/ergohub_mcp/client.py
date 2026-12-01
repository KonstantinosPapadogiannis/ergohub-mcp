"""Thin async client for the ErgoHub REST API.

Handles login, JWT caching, one automatic re-login on 401, and turns HTTP
failures into short messages a model can act on.
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from typing import Any

import httpx


class ErgoHubError(Exception):
    """An API call failed. The message is safe to show to the model."""


@dataclass(frozen=True)
class Identity:
    username: str
    role: str
    verified: bool
    expires_at: int


def decode_claims(token: str) -> Identity:
    """Read the JWT payload without verifying it.

    The result is a claim, not proof: use it to build URLs for calls that the
    backend verifies, and report it to a caller only after such a call succeeded.
    """
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, ValueError, RecursionError) as exc:
        raise ErgoHubError("The ErgoHub token is malformed.") from exc
    if not isinstance(claims, dict):
        raise ErgoHubError("The ErgoHub token is malformed.")
    username = claims.get("sub", "")
    role = claims.get("role", "")
    verified = claims.get("isVerified", False)
    expires_at = claims.get("exp", 0)
    # bool is an int in Python, so it is ruled out by name; a string "false" must not read as true.
    if (
        not isinstance(username, str)
        or not isinstance(role, str)
        or not isinstance(verified, bool)
        or not isinstance(expires_at, int)
        or isinstance(expires_at, bool)
    ):
        raise ErgoHubError("The ErgoHub token is malformed.")
    return Identity(
        username=username,
        role=role.removeprefix("ROLE_"),
        verified=verified,
        expires_at=expires_at,
    )

_STATUS_HINTS = {
    400: "ErgoHub rejected the request (400). Check the arguments.",
    401: "Not authenticated with ErgoHub (401). The token is missing or expired.",
    403: "Forbidden (403). Your ErgoHub role is not allowed to do this, "
    "or the account has not been approved by an admin yet.",
    404: "Not found (404). Check the id or username.",
}


def _reason(r: httpx.Response) -> str:
    """The backend's own explanation from its RFC 7807 body, for rejected requests."""
    if r.status_code not in (400, 409):
        return ""
    try:
        body = r.json()
        code, detail = body["code"], body["detail"]
    except (ValueError, KeyError, TypeError):
        return ""
    return f" {code}: {str(detail)[:300]}"


class ErgoHubClient:
    """One authenticated ErgoHub session.

    Either give it a username/password (it logs in lazily and again on 401),
    or a ready JWT (used as is; a 401 is then reported, not retried).
    """

    def __init__(
        self,
        base_url: str,
        *,
        username: str | None = None,
        password: str | None = None,
        token: str | None = None,
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        """Pass `http` to share a connection pool; its owner then closes it."""
        if not token and not (username and password):
            raise ErgoHubError(
                "No ErgoHub credentials. Set ERGOHUB_USERNAME and ERGOHUB_PASSWORD, "
                "or send an ErgoHub JWT as a Bearer token."
            )
        self._username = username
        self._password = password
        self._token = token
        self._base_url = base_url.rstrip("/")
        self._owns_http = http is None
        self._http = http or httpx.AsyncClient(timeout=timeout, transport=transport)

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    @property
    def can_relogin(self) -> bool:
        return bool(self._username and self._password)

    async def login(self) -> str:
        try:
            r = await self._http.post(
                f"{self._base_url}/api/login",
                json={"username": self._username, "password": self._password},
            )
        except httpx.HTTPError as exc:
            raise ErgoHubError(f"Cannot reach ErgoHub: {exc}") from exc
        if r.status_code == 403:
            raise ErgoHubError(
                "Login refused (403): wrong username/password, "
                "or the account is still waiting for admin approval."
            )
        if r.status_code != 200:
            raise ErgoHubError(f"Login failed with HTTP {r.status_code}.")
        self._token = r.json()["token"]
        return self._token

    async def _token_or_login(self) -> str:
        if self._token:
            ident = decode_claims(self._token)
            # Refresh a minute early so a call never races the 24h expiry.
            if ident.expires_at - 60 > time.time() or not self.can_relogin:
                return self._token
        return await self.login()

    async def identity(self) -> Identity:
        return decode_claims(await self._token_or_login())

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        text_body: str | None = None,
        params: dict[str, Any] | None = None,
        read_body: bool = True,
    ) -> Any:
        """Call the API. With read_body=False the response body is discarded:
        some ErgoHub endpoints return JPA entities whose JSON is recursive and
        contains password hashes, so we never parse those."""
        for attempt in (1, 2):
            token = await self._token_or_login()
            headers = {"Authorization": f"Bearer {token}"}
            kwargs: dict[str, Any] = {"headers": headers}
            if params:
                kwargs["params"] = params
            if text_body is not None:
                headers["Content-Type"] = "text/plain"
                kwargs["content"] = text_body.encode()
            elif json_body is not None:
                kwargs["json"] = json_body
            try:
                r = await self._http.request(method, self._base_url + path, **kwargs)
            except httpx.HTTPError as exc:
                raise ErgoHubError(f"Cannot reach ErgoHub: {exc}") from exc

            if r.status_code == 401 and attempt == 1 and self.can_relogin:
                self._token = None
                continue
            if r.status_code >= 400:
                hint = _STATUS_HINTS.get(r.status_code, f"ErgoHub returned HTTP {r.status_code}.")
                raise ErgoHubError(hint + _reason(r))
            if not read_body or not r.content:
                return None
            try:
                return r.json()
            except ValueError as exc:
                raise ErgoHubError("ErgoHub returned a response that is not valid JSON.") from exc
        raise ErgoHubError(_STATUS_HINTS[401])

    async def get(self, path: str) -> Any:
        return await self.request("GET", path)

    async def put(self, path: str, json_body: Any = None) -> Any:
        return await self.request("PUT", path, json_body=json_body)

    async def post(self, path: str, json_body: Any = None, text_body: str | None = None) -> Any:
        return await self.request("POST", path, json_body=json_body, text_body=text_body)
