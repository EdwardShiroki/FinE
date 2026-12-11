"""Serve the real FinE origin and offline browser dependencies over HTTPS."""

import asyncio
import contextlib
import re
from pathlib import Path

from aiohttp import ClientSession, TCPConnector, web
from multidict import CIMultiDict
from yarl import URL

from acceptance.servers import connect_proxy, https_server, make_certificate

ASSETS = Path(__file__).with_name("assets")
RESOURCE_MAP = {
    ("api-maps.yandex.ru", "/2.1/"): "yandex-sdk.js",
    (
        "cdn.jsdelivr.net",
        "/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css",
    ): "bootstrap-5.3.3.min.css",
    (
        "cdn.jsdelivr.net",
        "/npm/bootstrap@5.0.2/dist/js/bootstrap.bundle.min.js",
    ): "bootstrap-5.0.2.bundle.min.js",
    (
        "cdnjs.cloudflare.com",
        "/ajax/libs/jquery/3.2.1/jquery.min.js",
    ): "jquery-3.2.1.min.js",
    ("fonts.googleapis.com", "/css2"): "fonts.css",
}
RESOURCE_MAP.update(
    {
        ("fonts.gstatic.com", match.group(1)): match.group(1).rsplit("/", 1)[1]
        for match in re.finditer(
            r"https://fonts\.gstatic\.com(/[^) ]+)", (ASSETS / "fonts.css").read_text()
        )
    }
)
HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}


def end_to_end_headers(headers):
    connection = {
        token.strip().lower()
        for value in headers.getall("Connection", [])
        for token in value.split(",")
    }
    return CIMultiDict(
        (name, value)
        for name, value in headers.items()
        if name.lower() not in HOP_HEADERS | connection
    )


@contextlib.asynccontextmanager
async def browser_origin(app, root):
    hosts = {host for host, _ in RESOURCE_MAP}
    certificate = await asyncio.to_thread(make_certificate, root, hosts | {"127.0.0.1"})
    assets = web.Application()

    async def resource(request):
        name = RESOURCE_MAP.get((request.host, request.path))
        if not name or request.method != "GET":
            raise web.HTTPNotFound()
        if request.host == "api-maps.yandex.ru" and dict(request.query) != {
            "apikey": "acceptance-maps",
            "lang": "ru_RU",
        }:
            raise web.HTTPBadRequest(text="Unexpected Yandex SDK query")
        response = web.FileResponse(ASSETS / name)
        response.headers["Access-Control-Allow-Origin"] = "*"
        return response

    assets.router.add_route("*", "/{path:.*}", resource)
    async with ClientSession(
        auto_decompress=False, trust_env=False, connector=TCPConnector(force_close=True)
    ) as session:
        reverse = web.Application(client_max_size=8 * 1024**2)

        async def forward(request):
            headers = end_to_end_headers(request.headers)
            headers.popall("X-Forwarded-Proto", None)
            headers["X-Forwarded-Proto"] = "https"
            upstream = URL(app.url + request.raw_path, encoded=True)
            async with session.request(
                request.method,
                upstream,
                headers=headers,
                data=await request.read() if request.can_read_body else None,
                allow_redirects=False,
            ) as response:
                return web.Response(
                    status=response.status,
                    headers=end_to_end_headers(response.headers),
                    body=await response.read(),
                )

        reverse.router.add_route("*", "/{path:.*}", forward)
        async with (
            https_server(assets, certificate) as asset_port,
            https_server(reverse, certificate) as origin_port,
            connect_proxy(
                {f"{host}:443": asset_port for host in hosts},
                app.artifacts / "browser-proxy.log",
            ) as proxy,
        ):
            yield f"https://127.0.0.1:{origin_port}", proxy, certificate.spki
