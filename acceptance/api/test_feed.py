import math
from datetime import UTC, datetime, timedelta

import pytest

from acceptance.scenarios import json_result

pytestmark = pytest.mark.api


async def feed(client, **options):
    return json_result(
        await client.get("/api/feed", params={"lat": 0, "lon": 0} | options),
        200,
    )


@pytest.mark.fs("F_Feed_5", "F_Feed_6", "F_Feed_7")
async def test_feed_distance_is_based_on_point_and_includes_exact_radius(app):
    now = datetime.now(UTC)

    def event(km, **options):
        return {
            "author": "owner",
            "latitude": 0,
            "longitude": math.degrees(km / 6371.0088),
        } | options

    await app.seed(
        users={"owner": {}},
        events={
            "У центра": event(0.26),
            "Внутри": event(9.9),
            "На границе": event(10),
            "Снаружи": event(10.01),
            "Далеко": event(99),
            "Началось": event(0.25, starts_at=(now - timedelta(minutes=5)).isoformat()),
            "Удалено": event(0.25, deleted=True),
        },
    )
    client = await app.client("owner")
    baseline = await feed(client)
    assert baseline["count"] == 3
    assert {item["name"]: item["distance_km"] for item in baseline["items"]} == {
        "У центра": 0.3,
        "Внутри": 9.9,
        "На границе": 10.0,
    }
    assert {item["name"] for item in (await feed(client, radius_km=1))["items"]} == {
        "У центра"
    }
    assert {item["name"] for item in (await feed(client, radius_km=100))["items"]} == {
        "У центра",
        "Внутри",
        "На границе",
        "Снаружи",
        "Далеко",
    }
    shifted = await feed(client, radius_km=1, lon=math.degrees(10 / 6371.0088))
    assert {item["name"] for item in shifted["items"]} == {
        "Внутри",
        "На границе",
        "Снаружи",
    }


@pytest.mark.parametrize(
    ("key", "value"),
    [
        pytest.param("lat", 90.01, marks=pytest.mark.fs("F_Feed_3")),
        pytest.param("lat", -90.01, marks=pytest.mark.fs("F_Feed_3")),
        pytest.param("lon", 180.01, marks=pytest.mark.fs("F_Feed_3")),
        pytest.param("lon", -180.01, marks=pytest.mark.fs("F_Feed_3")),
        pytest.param("lat", "NaN", marks=pytest.mark.fs("F_Feed_3")),
        pytest.param("radius_km", 0, marks=pytest.mark.fs("F_Feed_6")),
        pytest.param("radius_km", 101, marks=pytest.mark.fs("F_Feed_6")),
        pytest.param("radius_km", "1.5", marks=pytest.mark.fs("F_Feed_6")),
        pytest.param("category", 7, marks=pytest.mark.fs("F_Feed_9")),
        pytest.param("date_from", "2026-02-30", marks=pytest.mark.fs("F_Feed_10")),
        pytest.param("format", "bad", marks=pytest.mark.fs("F_Feed_11")),
        pytest.param("sort", "distance,date", marks=pytest.mark.fs("F_Feed_12")),
    ],
)
async def test_feed_rejects_invalid_input(app, key, value):
    await app.seed(users={"owner": {}})
    client = await app.client("owner")
    response = await client.get("/api/feed", params={"lat": 0, "lon": 0} | {key: value})
    assert json_result(response, 400)["error"]["message"]


@pytest.mark.fs("F_Feed_10")
@pytest.mark.parametrize(
    ("days", "status"), [(0, 200), (365, 200), (366, 400), (-1, 400)]
)
async def test_date_range_boundaries(app, days, status):
    await app.seed(users={"owner": {}})
    client = await app.client("owner")
    start = datetime.now(UTC).date()
    result = await client.get(
        "/api/feed",
        params={
            "lat": 0,
            "lon": 0,
            "date_from": start.isoformat(),
            "date_to": (start + timedelta(days=days)).isoformat(),
        },
    )
    json_result(result, status)


@pytest.fixture
async def search_data(app):
    early = datetime.now(UTC).replace(
        hour=9, minute=0, second=0, microsecond=0
    ) + timedelta(days=1)
    late = early + timedelta(days=1)

    def event(time, longitude, **options):
        return {
            "author": "owner",
            "latitude": 0,
            "longitude": longitude,
            "starts_at": time.isoformat(),
        } | options

    await app.seed(
        users={
            "owner": {},
            "alpha": {"first_name": "Музыкант"},
            "beta": {"first_name": "Спортсмен"},
            "one": {},
            "two": {},
        },
        events={
            "Альфа": event(early, 0.02),
            "Бета": event(early, 0.02),
            "Гамма": event(
                late, 0.005, participants={"one": "JOINED", "two": "JOINED"}
            ),
            "Дельта": event(
                late,
                0.009,
                entertainment_type=0,
                type=0,
                participants={"one": "INVITED"},
            ),
            "Эпсилон": event(
                early - timedelta(hours=1), 0.03, type=0, participants={"one": "JOINED"}
            ),
        },
    )
    return early.date().isoformat(), late.date().isoformat()


@pytest.mark.parametrize(
    ("options", "names"),
    [
        pytest.param(
            {"category": 0}, ["Дельта"], id="category", marks=pytest.mark.fs("F_Feed_9")
        ),
        pytest.param(
            {"format": 0},
            ["Эпсилон", "Дельта"],
            id="format",
            marks=pytest.mark.fs("F_Feed_11"),
        ),
        pytest.param(
            {},
            ["Эпсилон", "Альфа", "Бета", "Гамма", "Дельта"],
            id="date-default",
            marks=pytest.mark.fs("F_Feed_13", "F_Feed_16"),
        ),
        pytest.param(
            {"sort": "distance"},
            ["Гамма", "Дельта", "Альфа", "Бета", "Эпсилон"],
            id="distance",
            marks=pytest.mark.fs("F_Feed_14", "F_Feed_16"),
        ),
        pytest.param(
            {"sort": "participants"},
            ["Гамма", "Эпсилон", "Альфа", "Бета", "Дельта"],
            id="participants",
            marks=pytest.mark.fs("F_Feed_15", "F_Feed_16", "F_Feed_18"),
        ),
        pytest.param(
            {"category": 1, "format": 1, "sort": "participants"},
            ["Гамма", "Альфа", "Бета"],
            id="combined",
            marks=pytest.mark.fs("F_Feed_17"),
        ),
    ],
)
async def test_feed_filter_and_order_are_exact(app, search_data, options, names):
    client = await app.client("alpha")
    result = await feed(client, **options)
    assert [item["name"] for item in result["items"]] == names
    assert result["count"] == len(names)
    counts = {"Альфа": 1, "Бета": 1, "Гамма": 3, "Дельта": 1, "Эпсилон": 2}
    assert [item["participant_count"] for item in result["items"]] == [
        counts[name] for name in names
    ]


@pytest.mark.fs("F_Feed_10", "F_Feed_19")
async def test_calendar_filter_is_inclusive_and_profiles_do_not_change_order(
    app, search_data
):
    early, late = search_data
    clients = [await app.client(name) for name in ("alpha", "beta")]
    for client in clients:
        baseline = await feed(client, date_from=early, date_to=late)
        assert [event["name"] for event in baseline["items"]] == [
            "Эпсилон",
            "Альфа",
            "Бета",
            "Гамма",
            "Дельта",
        ]
        selected = await feed(client, date_from=late, date_to=late, sort="participants")
        assert [event["name"] for event in selected["items"]] == ["Гамма", "Дельта"]
