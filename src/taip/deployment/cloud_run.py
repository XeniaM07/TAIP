"""Single-instance TAIP Live demo behind the Cloud Run HTTPS ingress."""

import hashlib
import os
from pathlib import Path

from fastapi.responses import FileResponse
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

from taip.application.runtime import create_runtime_app
from taip.deployment import asgi
from taip.deployment.auth import CredentialVerifier, origin_is_allowed
from taip.deployment.settings import _secret_token


class CloudRunAccess:
    """Protect the browser UI and API with the same demo credential."""

    def __init__(self, app: ASGIApp, credential: CredentialVerifier) -> None:
        self.app = app
        self.credential = credential

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = scope.get("headers", ())
        if self.credential.authenticate(headers) is None:
            await asgi.send_json(send, 401, "authentication_required", challenge="Basic")
            return

        # Cloud Run terminates TLS before forwarding to the container.
        hosts = [value.decode("ascii", errors="replace") for name, value in headers if name == b"host"]
        method = scope["method"]
        if len(hosts) != 1 or not origin_is_allowed(
            method, headers, scheme="https", expected_origin=f"https://{hosts[0]}",
        ):
            await asgi.send_json(send, 403, "origin_not_allowed")
            return

        if method in {"GET", "HEAD", "OPTIONS"}:
            await self.app(scope, receive, send)
            return

        try:
            body = await asgi.read_body(scope, receive, max_bytes=1024 * 1024, timeout_seconds=10)
        except asgi.RequestRejected as error:
            await asgi.send_json(send, error.status_code, error.code)
            return

        delivered = False

        async def receive_body():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, receive_body, send)


def create_cloud_run_app():
    """Load real providers and serve the compiled frontend from the same origin."""
    frontend = Path(os.environ.get("TAIP_FRONTEND_DIR", "/app/web"))
    index = frontend / "index.html"
    if not index.is_file():
        raise RuntimeError("The compiled TrustTable frontend is missing.")
    token = _secret_token(os.environ.get("TAIP_ACCESS_TOKEN"), "TAIP_ACCESS_TOKEN")
    credential = CredentialVerifier(hashlib.sha256(token.encode("ascii")).digest())
    assets = StaticFiles(directory=frontend / "assets")
    app = create_runtime_app({**os.environ, "TAIP_LIVE_AI": "true"})
    app.mount("/assets", assets, name="assets")

    @app.get("/", include_in_schema=False)
    def homepage():
        return FileResponse(index, headers={"Cache-Control": "no-store"})

    app.add_middleware(CloudRunAccess, credential=credential)
    return app
