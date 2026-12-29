# SPDX-License-Identifier: GPL-3.0-or-later
"""Authenticated HTTP transport and operator settings for the MCP process."""

import os
import secrets
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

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


def save_settings(path: Path, settings: Settings):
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


def http_app(mcp, defaults, update):
    token = os.environ.get("OXIDNS_MCP_TOKEN", "")
    admin = os.environ.get("OXIDNS_MCP_ADMIN_TOKEN", "")
    if not token or token == admin:
        raise ValueError("Set OXIDNS_MCP_TOKEN and use a different admin token")
    for value in (token, admin):
        if value and (not value.isascii() or not value.isprintable() or " " in value):
            raise ValueError("MCP tokens must be printable ASCII without spaces")

    path = Path(
        os.getenv("OXIDNS_MCP_SETTINGS", "~/.config/oxidns-next/mcp.json")
    ).expanduser()
    current = (
        Settings.model_validate_json(path.read_bytes()) if path.exists() else defaults
    )
    if not defaults.write:
        current = current.model_copy(update={"write": False})
    update(current)

    @mcp.custom_route("/settings", methods=["GET", "PUT"])
    async def settings(request):
        nonlocal current
        if request.method == "PUT":
            try:
                candidate = Settings.model_validate_json(await request.body())
            except ValidationError:
                return JSONResponse({"error": "invalid_settings"}, status_code=422)
            if candidate.write and not defaults.write:
                return JSONResponse({"error": "write_disabled"}, status_code=403)
            try:
                save_settings(path, candidate)
            except OSError:
                return JSONResponse({"error": "save_failed"}, status_code=500)
            update(candidate)
            current = candidate
        return JSONResponse(
            {**current.model_dump(mode="json"), "can_write": defaults.write},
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

    async def authenticated(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)
        headers = Headers(scope=scope)
        settings_route = scope["path"] == "/settings"
        expected = admin if settings_route else token
        allowed_origin = origin if settings_route else public
        if headers.get("origin") and headers["origin"] != allowed_origin:
            return await JSONResponse({"error": "invalid_origin"}, 403)(
                scope, receive, send
            )
        if not expected or not secrets.compare_digest(
            headers.get("authorization", "").encode(), f"Bearer {expected}".encode()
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
