from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from acceptance.scenarios import event_input, image, json_result

pytestmark = pytest.mark.api


@pytest.mark.fs("F_Event_3", "F_Event_6")
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", None),
        ("description", None),
        ("category", None),
        ("format", None),
        ("address", None),
        ("latitude", None),
        ("longitude", None),
        ("starts_at", None),
        ("name", "ab"),
        ("name", "А" * 101),
        ("name", "Два  слова"),
        ("description", "x" * 19),
        ("description", "x" * 2001),
        ("description", "x" * 20 + "\x01"),
        ("category", 7),
        ("format", 2),
        ("address", "дом"),
        ("address", "a" * 201),
        ("address", "Адрес\nдома"),
        ("latitude", 91),
        ("longitude", 181),
        ("starts_at", "2026-13-01"),
        ("ends_at", "2020-01-01T10:00:00+00:00"),
    ],
)
async def test_invalid_event_input_preserves_empty_state(app, field, value):
    await app.seed(users={"owner": {}})
    owner = await app.client("owner")
    body = event_input()
    if value is None:
        del body[field]
    else:
        body[field] = value
    assert json_result(await owner.post("/api/events", json=body), 400)["error"][
        "message"
    ]
    assert await app.rows("SELECT count(*) FROM fine_event") == [(0,)]


@pytest.mark.fs("F_Event_6", "F_Event_7")
@pytest.mark.geocoder
@pytest.mark.parametrize(
    "mode",
    [
        "ambiguous",
        "empty",
        "city",
        "http-error",
        "invalid-json",
        "disconnect",
        "timeout",
        "wrong-point",
    ],
)
async def test_event_location_requires_one_exact_matching_point(app, mode):
    await app.seed(users={"owner": {}})
    owner = await app.client("owner")
    body = event_input()
    if mode == "wrong-point":
        body["latitude"] += 0.1
    else:
        app.geocoder.responses[body["address"]] = mode
    result = await owner.post("/api/events", json=body)
    message = json_result(result, 400)["error"]["message"]
    assert any(
        fragment in message for fragment in ("Адрес", "место", "адреса", "точк")
    ), message
    assert len(app.geocoder.requests) == 1
    assert await app.rows("SELECT count(*) FROM fine_event") == [(0,)]
    app.geocoder.responses.clear()
    verified = json_result(await owner.post("/api/events", json=event_input()), 201)
    assert verified["own_status"] == "ORGANIZER"
    assert len(app.geocoder.requests) == (1 if mode == "wrong-point" else 2)


@pytest.mark.fs("F_Event_3", "F_Event_9")
@pytest.mark.parametrize(
    ("offset", "creation_status"),
    [
        (timedelta(minutes=15) - timedelta(seconds=1), 400),
        (timedelta(minutes=15), 201),
        (timedelta(minutes=15, seconds=1), 201),
        (timedelta(days=365, seconds=-1), 201),
        (timedelta(days=365), 201),
        (timedelta(days=365, seconds=1), 400),
    ],
)
@pytest.mark.parametrize("operation", ["create", "edit"])
async def test_exact_calendar_boundaries(
    app_factory, offset, creation_status, operation
):
    clock = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=1)
    async with app_factory(
        geocoding=True, frozen=clock.strftime("%Y-%m-%d %H:%M:%S")
    ) as app:
        initial = {"Встреча": {"author": "owner"}} if operation == "edit" else {}
        seeded = await app.seed(users={"owner": {}}, events=initial)
        client = await app.client("owner")
        at = clock + offset
        body = event_input(
            starts_at=at.isoformat(), ends_at=(at + timedelta(hours=1)).isoformat()
        )
        if operation == "create":
            result = await client.post("/api/events", json=body)
            json_result(result, creation_status)
            assert await app.rows("SELECT count(*) FROM fine_event") == [
                (int(creation_status == 201),)
            ]
        else:
            event = seeded["events"]["Встреча"]
            url = f"/api/events/{event['id']}"
            result = await client.patch(
                url,
                json={
                    "version": 1,
                    "starts_at": body["starts_at"],
                    "ends_at": body["ends_at"],
                },
            )
            status = 200 if creation_status == 201 else 400
            json_result(result, status)
            saved = json_result(await client.get(url), 200)["starts_at"]
            expected = (
                at if status == 200 else datetime.fromisoformat(event["starts_at"])
            )
            assert datetime.fromisoformat(saved) == expected


@pytest.mark.fs("F_Event_3", "F_Event_4")
@pytest.mark.geocoder
@pytest.mark.parametrize(
    ("size", "format", "valid"),
    [
        ((640, 360), "PNG", True),
        ((4096, 360), "JPEG", True),
        ((640, 360), "WEBP", True),
        ((639, 360), "PNG", False),
        ((640, 359), "PNG", False),
        ((4097, 360), "PNG", False),
        ((640, 360), "GIF", False),
        ((640, 360), "oversize", False),
    ],
)
async def test_event_cover_validation_through_http_form(app, size, format, valid):
    await app.seed(users={"owner": {}})
    client = await app.client("owner")
    body = event_input()
    start = datetime.fromisoformat(body["starts_at"]).astimezone(
        ZoneInfo("Europe/Moscow")
    )
    fields = {
        "name": body["name"],
        "description": body["description"],
        "address": body["address"],
        "entertainment_type": "1",
        "type": "1",
        "latitude": str(body["latitude"]),
        "longitude": str(body["longitude"]),
        "starts_at": start.strftime("%Y-%m-%dT%H:%M"),
    }
    cover = (
        image(size) + b"x" * (5 * 1024**2)
        if format == "oversize"
        else image(size, format)
    )
    extension = {"oversize": "png", "jpeg": "jpg"}.get(format.lower(), format.lower())
    response = await client.post(
        "/menu/event/create/",
        data=fields,
        files={"cover": (f"cover.{extension}", cover)},
    )
    assert response.status_code == (302 if valid else 200), response.text[:300]
    if valid:
        event_id = response.headers["location"].rsplit("/", 1)[1]
        event = json_result(await client.get(f"/api/events/{event_id}"), 200)
        assert event["own_status"] == "ORGANIZER"
        assert event["participant_count"] == 1
        assert (await client.get(event["cover_url"])).content == cover
    else:
        assert "invalid-feedback" in response.text
        assert await app.rows("SELECT count(*) FROM fine_event") == [(0,)]


@pytest.mark.fs("F_Event_8", "F_Event_9", "F_Event_10", "F_Event_12", "F_Event_13")
async def test_owner_edits_format_without_reassigning_owner_or_participants(app):
    seeded = await app.seed(
        users={name: {} for name in ("owner", "joined", "invited", "stranger")},
        events={
            "Встреча": {
                "author": "owner",
                "participants": {"joined": "JOINED", "invited": "INVITED"},
            }
        },
    )
    event = seeded["events"]["Встреча"]["id"]
    path = f"/api/events/{event}"
    owner, stranger = [await app.client(name) for name in ("owner", "stranger")]
    before = await app.rows(
        "SELECT user_id,status FROM fine_eventparticipation WHERE event_id=%s ORDER BY user_id",
        event,
    )
    json_result(
        await stranger.patch(path, json={"name": "Чужая правка", "version": 1}), 403
    )
    json_result(await owner.patch(path, json={"name": "а", "version": 1}), 400)
    assert json_result(await owner.get(path), 200)["name"] == "Встреча"
    for version, number, label in ((1, 0, "Закрытое"), (2, 1, "Открытое")):
        dto = json_result(
            await owner.patch(
                path,
                json={
                    "name": "Новое название",
                    "format": number,
                    "version": version,
                    "author": seeded["users"]["stranger"],
                    "members": [seeded["users"]["stranger"]],
                },
            ),
            200,
        )
        assert dto["format"] == label and dto["name"] == "Новое название"
        assert dto["organizer"]["username"] == "owner"
        assert (
            await app.rows(
                "SELECT user_id,status FROM fine_eventparticipation WHERE event_id=%s ORDER BY user_id",
                event,
            )
            == before
        )


@pytest.mark.fs("F_Event_11")
@pytest.mark.parametrize(("seconds", "status"), [(1, 200), (0, 409), (-1, 409)])
async def test_editability_at_start_instant(app_factory, seconds, status):
    clock = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=1)
    async with app_factory(frozen=clock.strftime("%Y-%m-%d %H:%M:%S")) as app:
        seeded = await app.seed(
            users={"owner": {}},
            events={
                "Встреча": {
                    "author": "owner",
                    "starts_at": (clock + timedelta(seconds=seconds)).isoformat(),
                }
            },
        )
        owner = await app.client("owner")
        path = f"/api/events/{seeded['events']['Встреча']['id']}"
        json_result(
            await owner.patch(path, json={"name": "Изменённая встреча", "version": 1}),
            status,
        )
        assert json_result(await owner.get(path), 200)["name"] == (
            "Изменённая встреча" if status == 200 else "Встреча"
        )
