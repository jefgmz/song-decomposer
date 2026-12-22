"""The door of the local app (docs/adr/0005-security.md).

On this computer there is no password, so what keeps other people out is that only this machine's own pages
may talk to the API (on the network there is also a key, api/access.py). Three things could get around that,
and each has its check: a foreign name that resolves to 127.0.0.1 (DNS rebinding), another web page in the same
browser sending or embedding requests, and bodies larger than the limit, which the multipart parser would write
to disk before the endpoint sees them.
"""

from __future__ import annotations

import ipaddress
import json
import os
from contextlib import suppress
from http.cookies import CookieError, SimpleCookie

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from decomposer.api.access import COOKIE, Access
from decomposer.i18n import t

HEADERS = {
    # The UI is one bundle from this origin. Audio elements read stems by URL.
    "content-security-policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; "
        "media-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
        "frame-ancestors 'none'"
    ),
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), usb=(), midi=(), payment=()",
}


def allowed_host(host: str) -> bool:
    """localhost, any literal IP (cannot be rebound) or a name in DECOMPOSER_ALLOWED_HOSTS."""
    name = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    name = name.strip("[]").lower()
    extra = os.environ.get("DECOMPOSER_ALLOWED_HOSTS", "").lower().split(",")
    if name == "localhost" or name in filter(None, (x.strip() for x in extra)):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


SMALL_BODY = 2 << 20
# What the page asks before it has a key. Neither says anything about the library.
OPEN_PATHS = ("/api/access", "/api/health")


class BodyTooLarge(Exception):
    pass


class Guard:
    def __init__(self, app: ASGIApp, max_body: int, access: Access | None = None) -> None:
        self.app, self.max_body, self.access = app, max_body, access

    def signed_in(self, headers: dict[str, str]) -> bool:
        if self.access is None:
            return True
        cookie = SimpleCookie()
        with suppress(CookieError):
            cookie.load(headers.get("cookie", ""))
        return COOKIE in cookie and self.access.valid(cookie[COOKIE].value)

    def limit(self, scope: Scope) -> int:
        """Only the upload of a song may be large."""
        upload = scope["method"] == "POST" and scope["path"] == "/api/jobs"
        return self.max_body if upload else min(SMALL_BODY, self.max_body)

    def too_big(self, scope: Scope) -> str:
        return t(
            "File larger than {mb} MB.", "Archivo de más de {mb} MB.", mb=self.limit(scope) >> 20
        )

    def refusal(self, scope: Scope, headers: dict[str, str]) -> tuple[int, str] | None:
        host = headers.get("host", "")
        if not allowed_host(host):
            return 403, t(
                "Host not allowed (DECOMPOSER_ALLOWED_HOSTS)",
                "Host no permitido (DECOMPOSER_ALLOWED_HOSTS)",
            )
        if scope["path"].startswith("/api"):
            # Browsers say where a request comes from (except plain GETs to a LAN address, where the
            # response headers still keep the page from reading the answer); curl sends neither header.
            if headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
                return 403, t(
                    "Request from another site refused", "Petición de otro sitio rechazada"
                )
            origin = headers.get("origin")
            if origin is not None and origin.split("://", 1)[-1] != host:
                return 403, t(
                    "Request from another site refused", "Petición de otro sitio rechazada"
                )
            if scope["path"] not in OPEN_PATHS and not self.signed_in(headers):
                return 401, t("The access key is needed", "Hace falta la clave de acceso")
        size = headers.get("content-length", "0")
        if not size.isdecimal() or int(size) > self.limit(scope):
            return 413, self.too_big(scope)
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            if scope["type"] == "lifespan":
                await self.app(scope, receive, send)
            return  # no websockets here
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        started = False
        seen = 0
        limit = self.limit(scope)

        async def guarded_send(message: Message) -> None:
            nonlocal started
            if seen > limit and not started:
                raise BodyTooLarge  # the framework turned it into its own error page
            if message["type"] == "http.response.start":
                started = True
                extra = [(k.encode(), v.encode()) for k, v in HEADERS.items()]
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        async def counted_receive() -> Message:
            nonlocal seen  # chunked bodies do not announce their size
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > limit:
                raise BodyTooLarge
            return message

        async def refuse(status: int, detail: str) -> None:
            body = json.dumps({"detail": detail}).encode()
            head = [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ]
            await guarded_send({"type": "http.response.start", "status": status, "headers": head})
            await guarded_send({"type": "http.response.body", "body": body})

        no = self.refusal(scope, headers)
        if no is not None:
            await refuse(*no)
            return
        try:
            await self.app(scope, counted_receive, guarded_send)
        except BodyTooLarge:
            if not started:
                seen = 0
                await refuse(413, self.too_big(scope))
