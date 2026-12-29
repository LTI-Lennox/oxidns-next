# SPDX-License-Identifier: GPL-3.0-or-later
"""Authenticated HTTP transport and operator settings for the MCP process."""

import hashlib
import os
import secrets
import tempfile
from pathlib import Path
from ipaddress import ip_address
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, IPvAnyAddress, ValidationError
from starlette.datastructures import Headers
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = True
    write: bool = False
    dns_ip: IPvAnyAddress
    dns_port: int = Field(ge=1, le=65535)


class StoredSettings(Settings):
    token_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    admin_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class SettingsUpdate(Settings):
    new_token: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    new_admin_token: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def save_settings(path: Path, settings: StoredSettings):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temp = Path(output.name)
        try:
            output.write(settings.model_dump_json(indent=2).encode())
            output.flush()
            os.fsync(output.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def http_app(mcp, defaults, update, api_url=None):
    token = os.environ.get("OXIDNS_MCP_TOKEN", "")
    admin = os.environ.get("OXIDNS_MCP_ADMIN_TOKEN", "")
    if token and token == admin:
        raise ValueError("Set a client or admin token and keep them distinct")
    for value in (token, admin):
        if value and (not value.isascii() or not value.isprintable() or " " in value):
            raise ValueError("MCP tokens must be printable ASCII without spaces")

    path = Path(
        os.getenv("OXIDNS_MCP_SETTINGS", "~/.config/oxidns-next/mcp.json")
    ).expanduser()
    stored = (
        StoredSettings.model_validate_json(path.read_bytes())
        if path.exists()
        else StoredSettings(**defaults.model_dump())
    )
    # A rotation in the WebUI permanently supersedes the bootstrap token.
    token_hash = stored.token_hash or (digest(token) if token else None)
    admin_hash = stored.admin_hash or (digest(admin) if admin else None)
    if admin_hash and token_hash == admin_hash:
        raise ValueError("The admin token must differ from the client token")
    current = Settings(**stored.model_dump(exclude={"token_hash", "admin_hash"}))
    current.enabled = current.enabled and bool(token_hash)
    current.write = current.write and defaults.write
    update(current)

    @mcp.custom_route("/settings", methods=["GET", "PUT"])
    async def settings(request):
        nonlocal current, stored, token_hash, admin_hash
        if request.method == "PUT":
            try:
                change = SettingsUpdate.model_validate_json(await request.body())
            except ValidationError:
                return JSONResponse({"error": "invalid_settings"}, status_code=422)
            if change.write and not defaults.write:
                return JSONResponse({"error": "write_disabled"}, status_code=403)
            next_client = digest(change.new_token) if change.new_token else token_hash
            next_admin = (
                digest(change.new_admin_token) if change.new_admin_token else admin_hash
            )
            if (next_admin and next_admin == next_client) or (
                change.enabled and not next_client
            ):
                return JSONResponse({"error": "invalid_token"}, status_code=422)
            candidate = Settings(
                **change.model_dump(exclude={"new_token", "new_admin_token"})
            )
            pending = StoredSettings(
                **candidate.model_dump(),
                token_hash=next_client if change.new_token else stored.token_hash,
                admin_hash=next_admin if change.new_admin_token else stored.admin_hash,
            )
            try:
                save_settings(path, pending)
            except OSError:
                return JSONResponse({"error": "save_failed"}, status_code=500)
            update(candidate)
            stored = pending
            token_hash, admin_hash = next_client, next_admin
            current = candidate
        return JSONResponse(
            {
                **current.model_dump(mode="json"),
                "can_write": defaults.write,
                "has_token": bool(token_hash),
                "has_admin_token": bool(admin_hash),
            },
            headers={"Cache-Control": "no-store"},
        )

    origin = os.getenv("OXIDNS_MCP_WEB_ORIGIN", "").rstrip("/")
    public = os.getenv("OXIDNS_MCP_PUBLIC_ORIGIN", "").rstrip("/")
    for address in (origin, public):
        if address:
            url = urlsplit(address)
            if (
                url.scheme not in {"http", "https"}
                or not url.hostname
                or url.username is not None
                or url.path
                or url.query
                or url.fragment
                or "*" in address
            ):
                raise ValueError(
                    "Expected an exact HTTP(S) origin, without path or credentials"
                )
    if public:
        security = mcp.settings.transport_security
        security.allowed_hosts.append(urlsplit(public).netloc)
        security.allowed_origins.append(public)
    app = mcp.streamable_http_app()

    async def valid_web_session(scope, headers):
        peer = scope.get("client")
        cookie = headers.get("cookie")
        csrf = headers.get("x-csrf-token")
        if (
            not (api_url and peer and cookie and csrf)
            or not ip_address(peer[0]).is_loopback
        ):
            return False
        try:
            async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
                response = await client.get(
                    api_url + "/auth/session", headers={"Cookie": cookie}
                )
                response.raise_for_status()
                session = response.json()
                expected_csrf = session.get("csrf_token")
                return (
                    session.get("authenticated") is True
                    and isinstance(expected_csrf, str)
                    and bool(expected_csrf)
                    and secrets.compare_digest(csrf.encode(), expected_csrf.encode())
                )
        except (httpx.HTTPError, ValueError, AttributeError):
            return False

    async def authenticated(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)
        headers = Headers(scope=scope)
        settings_route = scope["path"] == "/settings"
        expected = admin_hash if settings_route else token_hash
        allowed_origin = origin if settings_route else public
        if headers.get("origin") and headers["origin"] != allowed_origin:
            return await JSONResponse({"error": "invalid_origin"}, 403)(
                scope, receive, send
            )
        scheme, _, credential = headers.get("authorization", "").partition(" ")
        bearer_valid = (
            expected
            and scheme.lower() == "bearer"
            and secrets.compare_digest(digest(credential), expected)
        )
        if not bearer_valid and not (
            settings_route and await valid_web_session(scope, headers)
        ):
            return await JSONResponse(
                {"error": "unauthorized"}, 401, headers={"WWW-Authenticate": "Bearer"}
            )(scope, receive, send)
        if not settings_route and not current.enabled:
            return await JSONResponse({"error": "disabled"}, 403)(scope, receive, send)
        return await app(scope, receive, send)

    if not origin:
        return authenticated
    return CORSMiddleware(
        authenticated,
        allow_origins=[origin],
        allow_methods=["GET", "PUT"],
        allow_headers=["Authorization", "Content-Type"],
    )
