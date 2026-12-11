import httpx
import pytest

from acceptance.geocoder import ADDRESS, HOST, expected_query
from acceptance.scenarios import event_input

pytestmark = [pytest.mark.infra, pytest.mark.geocoder]


async def test_backend_uses_the_yandex_contract_and_caches_success(app):
    await app.seed(users={"owner": {}})
    client = await app.client("owner")
    for title in ("Первая встреча", "Вторая встреча"):
        response = await client.post("/api/events", json=event_input(name=title))
        assert response.status_code == 201, response.text
    (request,) = app.geocoder.requests
    assert (request.method, request.path, request.host, request.referer) == (
        "GET",
        "/1.x/",
        HOST,
        "https://127.0.0.1/",
    )
    assert request.query == expected_query(ADDRESS)


async def test_geocoder_proxy_rejects_unlisted_destinations(app):
    async with httpx.AsyncClient(
        proxy=app.geocoder.proxy_url, trust_env=False
    ) as client:
        with pytest.raises(httpx.ProxyError, match="403"):
            await client.get("https://example.invalid/")
    assert not app.geocoder.requests
