"""Shared input builders and assertions for HTTP and Chromium scenarios."""

import io
from datetime import UTC, datetime, timedelta

from PIL import Image

from acceptance.app import PASSWORD
from acceptance.geocoder import ADDRESS, LATITUDE, LONGITUDE


def account(**overrides):
    data = {
        "username": "sample-user",
        "display_name": "Пример Имени",
        "email": "sample@example.test",
        "password": PASSWORD,
        "password_repeat": PASSWORD,
    }
    return data | overrides


def event_input(**overrides):
    starts = datetime.now(UTC) + timedelta(days=2)
    data = {
        "name": "Встреча в Петербурге",
        "description": "Описание встречи в центре города.",
        "category": 1,
        "format": 1,
        "address": ADDRESS,
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "starts_at": starts.isoformat(),
        "ends_at": (starts + timedelta(hours=2)).isoformat(),
    }
    return data | overrides


def image(size=(128, 128), format="PNG", color="blue"):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format=format)
    return out.getvalue()


def json_result(response, status):
    assert response.status_code == status, (
        f"{response.request.method} {response.request.url.path}: {response.status_code} {response.text[:600]}"
    )
    return response.json()


async def form_post(client, url, data, **kwargs):
    response = await client.get(url)
    assert response.status_code == 200, f"Form {url} returned {response.status_code}"
    return await client.post(url, data=data, **kwargs)


def bilateral(owner, prefix, count):
    return [
        relation
        for index in range(count)
        for relation in (
            (owner, f"{prefix}{index}", False),
            (f"{prefix}{index}", owner, False),
        )
    ]
