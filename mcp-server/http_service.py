# SPDX-License-Identifier: GPL-3.0-or-later
"""Authenticated HTTP transport and operator settings for the MCP process."""

import hashlib
import os
import secrets
import tempfile
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    IPvAnyAddress,
    ValidationError,
    field_validator,
)
from starlette.datastructures import Headers
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = True
    write: bool = False
    dns_ip: IPvAnyAddress
    dns_port: int = Field(ge=1, le=65535)


class ManagementCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=1, max_length=1024)


class ManagedSettings(Settings):
    public_origin: str | None = None
    management: ManagementCredentials | None = None

    @field_validator("public_origin")
    @classmethod
    def validate_public_origin(cls, value):
        if not value:
            return value
        url = urlsplit(value)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.path
            or url.query
            or url.fragment
            or "*" in value
            or any(char.isspace() for char in value)
        ):
            raise ValueError("Expected an exact HTTP(S) origin")
        # Access the port to reject invalid or out-of-range values.
        if url.port == (80 if url.scheme == "http" else 443):
            raise ValueError("Omit the default port from the origin")
        return value


class StoredSettings(ManagedSettings):
    token_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    admin_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class SettingsUpdate(ManagedSettings):
    clear_management: bool = False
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


def http_app(mcp, defaults, update, api_url=None, configure_management=None):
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
    current = Settings(**stored.model_dump(include=set(Settings.model_fields)))
    current.enabled = current.enabled and bool(token_hash)
    can_write = defaults.write or os.getenv("OXIDNS_MCP_WEB_MANAGED") == "1"
    current.write = current.write and can_write
    update(current)
    if stored.management and configure_management:
        configure_management(stored.management)

    @mcp.custom_route("/settings", methods=["GET", "PUT"])
    async def settings(request):
        nonlocal current, stored, token_hash, admin_hash
        if request.method == "PUT":
            try:
                change = SettingsUpdate.model_validate_json(await request.body())
            except ValidationError:
                return JSONResponse({"error": "invalid_settings"}, status_code=422)
            if change.write and not can_write:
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
                **change.model_dump(include=set(Settings.model_fields))
            )
            pending = StoredSettings(
                **candidate.model_dump(),
                public_origin=(
                    change.public_origin
                    if change.public_origin is not None
                    else stored.public_origin
                ),
                management=(
                    None
                    if change.clear_management
                    else change.management or stored.management
                ),
                token_hash=next_client if change.new_token else stored.token_hash,
                admin_hash=next_admin if change.new_admin_token else stored.admin_hash,
            )
            try:
                save_settings(path, pending)
            except OSError:
                return JSONResponse({"error": "save_failed"}, status_code=500)
            update(candidate)
            if configure_management and (
                pending.management != stored.management or change.clear_management
            ):
                configure_management(pending.management)
            stored = pending
            apply_public_origin()
            token_hash, admin_hash = next_client, next_admin
            current = candidate
        return JSONResponse(
            {
                **current.model_dump(mode="json"),
                "can_write": can_write,
                "public_origin": public,
                "has_management": stored.management is not None,
                "has_token": bool(token_hash),
                "has_admin_token": bool(admin_hash),
            },
            headers={"Cache-Control": "no-store"},
        )

    origin = os.getenv("OXIDNS_MCP_WEB_ORIGIN", "").rstrip("/")
    public_default = os.getenv("OXIDNS_MCP_PUBLIC_ORIGIN", "").rstrip("/")
    public = ""
    for address in (origin, public_default):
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
    security = mcp.settings.transport_security
    base_hosts = security.allowed_hosts[:]
    base_origins = security.allowed_origins[:]

    def apply_public_origin():
        nonlocal public
        public = (
            public_default if stored.public_origin is None else stored.public_origin
        )
        security.allowed_hosts[:] = base_hosts + (
            [urlsplit(public).netloc] if public else []
        )
        security.allowed_origins[:] = base_origins + ([public] if public else [])

    apply_public_origin()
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
