"""Yandex HTTP Geocoder contract data, available only through the local proxy."""

import asyncio
import contextlib
import json
from dataclasses import asdict, dataclass, field

from aiohttp import web

from acceptance.servers import connect_proxy, https_server, make_certificate

HOST = "geocode-maps.yandex.ru"
ADDRESS = "Невский проспект, 10"
OTHER_ADDRESS = "Малая Морская улица, 8"
LATITUDE = 59.936
LONGITUDE = 30.313


@dataclass(frozen=True)
class RecordedRequest:
    method: str
    path: str
    host: str
    referer: str | None
    query: dict


@dataclass
class Geocoder:
    ca: object
    journal: object
    proxy_url: str = ""
    responses: dict = field(default_factory=dict)
    requests: list[RecordedRequest] = field(default_factory=list)

    async def handle(self, request):
        received = RecordedRequest(
            request.method,
            request.path,
            request.host,
            request.headers.get("Referer"),
            dict(request.query),
        )
        self.requests.append(received)
        with self.journal.open("a") as log:
            log.write(json.dumps(asdict(received), ensure_ascii=False) + "\n")
        address = request.query.get("geocode")
        if (
            request.method != "GET"
            or request.path != "/1.x/"
            or request.host != HOST
            or received.referer != "https://127.0.0.1/"
            or not address
            or received.query != expected_query(address)
        ):
            return web.json_response({"invalid_request": asdict(received)}, status=422)
        mode = self.responses.get(address, "exact")
        if mode == "http-error":
            return web.Response(status=503)
        if mode == "disconnect":
            request.transport.abort()
            return web.Response()
        if mode == "timeout":
            await asyncio.sleep(22)
        if mode == "invalid-json":
            return web.Response(text="{invalid", content_type="application/json")
        found = {"ambiguous": 2, "empty": 0}.get(mode, 1)
        longitude, latitude = (
            (30.28, 59.942) if address == OTHER_ADDRESS else (LONGITUDE, LATITUDE)
        )
        member = {
            "GeoObject": {
                "metaDataProperty": {
                    "GeocoderMetaData": {
                        "text": address,
                        "precision": "exact",
                        "kind": "locality" if mode == "city" else "house",
                    }
                },
                "Point": {"pos": f"{longitude} {latitude}"},
            },
        }
        return web.json_response(
            {
                "response": {
                    "GeoObjectCollection": {
                        "metaDataProperty": {
                            "GeocoderResponseMetaData": {"found": str(found)}
                        },
                        "featureMember": [member] * found,
                    }
                }
            }
        )


def expected_query(address):
    return {
        "apikey": "acceptance-geocoder",
        "geocode": address,
        "format": "json",
        "results": "2",
        "lang": "ru_RU",
    }


@contextlib.asynccontextmanager
async def serve_geocoder(root, artifacts):
    certificate = await asyncio.to_thread(make_certificate, root, {HOST})
    stub = Geocoder(certificate.ca, artifacts / "geocoder.jsonl")
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", stub.handle)
    async with (
        https_server(app, certificate) as port,
        connect_proxy(
            {f"{HOST}:443": port},
            artifacts / "geocoder-proxy.log",
        ) as proxy,
    ):
        stub.proxy_url = proxy
        yield stub
