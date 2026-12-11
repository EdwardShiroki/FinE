import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from acceptance.app import PASSWORD
from acceptance.geocoder import LATITUDE, LONGITUDE
from acceptance.scenarios import json_result

pytestmark = pytest.mark.api

REPORT_TEXT = "Достаточно длинный комментарий для проверки."
REASON = "Подтверждённое нарушение правил"


def report_input(kind, target, **fields):
    return {
        "target_type": kind,
        "target_id": target,
        "category": "SPAM",
        "comment": REPORT_TEXT,
    } | fields


@pytest.mark.fs("F_Mod_1", "F_Mod_2", "F_Mod_4")
@pytest.mark.parametrize(
    ("kind", "target", "field", "value", "status"),
    [
        ("USER", "other", None, None, 201),
        ("EVENT", "Действующее", None, None, 201),
        ("USER", "reporter", None, None, 409),
        ("EVENT", "Удалённое", None, None, 404),
        ("USER", 999999, None, None, 404),
        ("EVENT", 999999, None, None, 404),
        ("OTHER", "other", None, None, 400),
        ("USER", "other", "category", "UNKNOWN", 400),
        ("USER", "other", "category", None, 400),
        ("USER", "other", "target_id", None, 400),
        ("USER", "other", "comment", "я" * 19, 400),
        ("USER", "other", "comment", "я" * 20, 201),
        ("USER", "other", "comment", "я" * 1000, 201),
        ("USER", "other", "comment", "я" * 1001, 400),
        ("USER", "other", "comment", REPORT_TEXT + "\x01", 400),
        ("USER", "other", "comment", REPORT_TEXT + "\nПродолжение", 201),
    ],
)
async def test_report_creation_validates_the_selected_target_and_fields(
    app, kind, target, field, value, status
):
    ids = await app.seed(
        users={"reporter": {}, "other": {}},
        events={
            "Действующее": {"author": "other"},
            "Удалённое": {"author": "other", "deleted": True},
        },
    )
    client = await app.client("reporter")
    if target in ids["events"]:
        target = ids["events"][target]["id"]
    else:
        target = ids["users"].get(target, target)
    data = report_input(kind, target)
    if field is not None:
        data[field] = value
    result = json_result(await client.post("/api/reports", json=data), status)
    fields = await app.rows(
        "SELECT target_type,target_user_id,target_event_id,category,report_text,moderation_status FROM fine_report"
    )
    if status == 201:
        assert fields == [
            (
                kind,
                target if kind == "USER" else None,
                target if kind == "EVENT" else None,
                data["category"],
                data["comment"],
                "NEW",
            )
        ]
        assert result["status"] == "NEW"
    else:
        assert not fields
        assert result["error"]["message"]


@pytest.fixture
async def dispute(app):
    return await app.seed(
        users={
            role: ({"role": "MODERATOR"} if role.startswith("moderator") else {})
            for role in (
                "owner",
                "joined",
                "friend",
                "invited",
                "reporter",
                "moderator",
                "moderator-two",
            )
        },
        events={
            "Целевая встреча": {
                "author": "owner",
                "participants": {"joined": "JOINED", "invited": "INVITED"},
            }
        },
        friends=[("owner", "friend", False), ("friend", "owner", False)],
        groups={"Клуб": {"founder": "friend", "members": ["owner"]}},
        reports={
            "event": {
                "author": "reporter",
                "event": "Целевая встреча",
                "comment": REPORT_TEXT,
            },
            "event-second": {
                "author": "friend",
                "event": "Целевая встреча",
                "comment": REPORT_TEXT,
            },
            "user": {"author": "reporter", "user": "owner", "comment": REPORT_TEXT},
        },
    )


@pytest.mark.fs("F_Mod_5", "F_Mod_6", "F_Mod_7")
@pytest.mark.parametrize(
    ("comment", "status"),
    [("", 200), ("я" * 500, 200), ("я" * 501, 400), (REASON + "\x01", 400)],
)
async def test_moderator_can_reject_within_comment_rules_and_target_stays_active(
    app, dispute, comment, status
):
    mod, reporter, guest = (
        await app.client("moderator"),
        await app.client("reporter"),
        await app.client(csrf=False),
    )
    assert (await guest.get("/api/moderation/reports")).status_code == 401
    assert (await reporter.get("/api/moderation/reports")).status_code == 403
    target = dispute["events"]["Целевая встреча"]["id"]
    complaint = dispute["reports"]["event"]
    queue = json_result(
        await mod.get("/api/moderation/reports", params={"status": "NEW"}), 200
    )
    assert queue["count"] == 3
    report = next(item for item in queue["items"] if item["id"] == complaint)
    assert report["author"]["username"] == "reporter"
    assert report["target"] == {
        "type": "EVENT",
        "id": target,
        "label": "Целевая встреча",
    }
    assert (
        report["category"] == "SPAM"
        and report["comment"] == REPORT_TEXT
        and report["created_at"]
    )
    endpoint = f"/api/moderation/reports/{complaint}/action"
    action = {"action": "reject", "comment": comment}
    json_result(await reporter.post(endpoint, json=action), 403)
    result = json_result(await mod.post(endpoint, json=action), status)
    if status == 200:
        assert result["status"] == "REJECTED" and result["moderator_comment"] == comment
        json_result(await mod.post(endpoint, json=action), 409)
    else:
        assert (
            await app.rows(
                "SELECT moderation_status FROM fine_report WHERE id=%s", complaint
            )
        ) == [("NEW",)]
    assert (await reporter.get(f"/api/events/{target}")).status_code == 200
    assert await app.rows("SELECT count(*) FROM fine_notification") == [(0,)]


@pytest.mark.parametrize(
    "by_moderator",
    [
        pytest.param(
            False,
            marks=pytest.mark.fs(
                "F_Event_14",
                "F_Event_15",
                "F_Event_16",
                "F_Event_17",
                "F_Notify_1",
                "F_Notify_3",
                "F_Notify_4",
                "F_Notify_5",
            ),
        ),
        pytest.param(
            True,
            marks=pytest.mark.fs(
                "F_Event_15",
                "F_Event_16",
                "F_Event_18",
                "F_Notify_2",
                "F_Notify_3",
                "F_Mod_8",
                "F_Mod_9",
            ),
        ),
    ],
)
async def test_event_deletion_hides_event_revokes_link_and_notifies_exact_recipients(
    app, dispute, by_moderator
):
    event = dispute["events"]["Целевая встреча"]
    owner, joined, invited, reporter, mod = [
        await app.client(role)
        for role in ("owner", "joined", "invited", "reporter", "moderator")
    ]
    event_path = f"/api/events/{event['id']}"
    old_invite = f"/invites/events/{event['token']}/"
    assert (
        await reporter.request("DELETE", event_path, json={"confirmed": True})
    ).status_code == 403
    before = datetime.now(UTC)
    if by_moderator:
        complaint = dispute["reports"]["event"]
        endpoint = f"/api/moderation/reports/{complaint}/action"
        json_result(await mod.post(endpoint, json={"action": "delete_event"}), 400)
        payload = {"action": "delete_event", "confirmed": True, "comment": REASON}
        assert (
            json_result(await mod.post(endpoint, json=payload), 200)["status"]
            == "RESOLVED"
        )
        json_result(await mod.post(endpoint, json=payload), 409)
    else:
        json_result(
            await owner.request("DELETE", event_path, json={"confirmed": "true"}), 409
        )
        assert (await owner.get(event_path)).status_code == 200
        assert (
            await owner.request("DELETE", event_path, json={"confirmed": True})
        ).status_code == 204
    assert (await reporter.get(event_path)).status_code == 404
    revoked = await joined.get(old_invite)
    assert revoked.status_code == 404 and "Мероприятие недоступно" in revoked.text
    result = json_result(
        await reporter.get("/api/feed", params={"lat": LATITUDE, "lon": LONGITUDE}), 200
    )
    assert result["items"] == []
    for path in (
        f"/profile/{dispute['users']['owner']}",
        f"/profile/{dispute['users']['joined']}",
        "/menu/",
    ):
        assert "Целевая встреча" not in (await joined.get(path)).text
    for role, client in {
        "owner": owner,
        "joined": joined,
        "invited": invited,
        "reporter": reporter,
        "mod": mod,
    }.items():
        items = json_result(await client.get("/api/notifications"), 200)["items"]
        expected = role == "joined" or (by_moderator and role == "owner")
        assert len(items) == int(expected), (role, items)
        if not expected:
            continue
        item = items[0]
        assert (
            item["event_title"] == "Целевая встреча" and item["kind"] == "EVENT_DELETED"
        )
        assert item["deleted_by_moderator"] is by_moderator and item["read_at"] is None
        assert item["reason"] == (REASON if by_moderator else "")
        stamp = datetime.fromisoformat(item["created_at"])
        assert (
            before - timedelta(seconds=1)
            <= stamp
            <= datetime.now(UTC) + timedelta(seconds=1)
        )
        read = f"/api/notifications/{item['id']}/read"
        json_result(await reporter.post(read), 404)
        acknowledged = json_result(await client.post(read), 200)
        (saved,) = json_result(await client.get("/api/notifications"), 200)["items"]
        assert datetime.fromisoformat(saved["read_at"]) == datetime.fromisoformat(
            acknowledged["read_at"]
        )


@pytest.mark.fs("F_Mod_8", "F_Mod_9", "F_Event_18", "F_Notify_2")
async def test_concurrent_moderation_deletes_once_and_notifies_once(app, dispute):
    mod, second = [await app.client(role) for role in ("moderator", "moderator-two")]
    reports = dispute["reports"]
    payload = {"action": "delete_event", "confirmed": True, "comment": REASON}
    results = await asyncio.gather(
        mod.post(f"/api/moderation/reports/{reports['event']}/action", json=payload),
        second.post(
            f"/api/moderation/reports/{reports['event-second']}/action", json=payload
        ),
    )
    assert sorted(response.status_code for response in results) == [200, 409]
    assert await app.rows(
        "SELECT recipient_id FROM fine_notification ORDER BY recipient_id"
    ) == [
        (dispute["users"]["owner"],),
        (dispute["users"]["joined"],),
    ]


@pytest.mark.fs("F_Auth_12", "F_Mod_10", "F_Mod_11", "F_Mod_12", "F_Mod_13", "F_Mod_14")
async def test_block_revokes_all_sessions_preserves_records_and_unblock_requires_new_login(
    app, dispute
):
    owner, another, mod, outsider = [
        await app.client(role) for role in ("owner", "owner", "moderator", "reporter")
    ]
    assert (await owner.get("/api/profile/me")).status_code == 200
    assert (await another.get("/api/profile/me")).status_code == 200
    paths = [
        "SELECT id,username,email FROM fine_user ORDER BY id",
        "SELECT id,name,status,author_id FROM fine_event ORDER BY id",
        "SELECT from_user_id,to_user_id,waiting FROM fine_friends ORDER BY id",
        "SELECT usergroups_id,user_id FROM fine_usergroups_members ORDER BY id",
        "SELECT event_id,user_id,status FROM fine_eventparticipation ORDER BY id",
    ]
    snapshot = [await app.rows(query) for query in paths]
    endpoint = f"/api/moderation/reports/{dispute['reports']['user']}/action"
    json_result(await mod.post(endpoint, json={"action": "block_user"}), 400)
    assert (await owner.get("/api/profile/me")).status_code == 200
    result = json_result(
        await mod.post(endpoint, json={"action": "block_user", "confirmed": True}), 200
    )
    assert result["status"] == "RESOLVED" and result["action"] == "block_user"
    for session in (owner, another):
        assert (await session.get("/api/profile/me")).status_code in (401, 403)
    outsider = await app.client()
    login = {"username": "owner", "password": PASSWORD}
    blocked = json_result(await outsider.post("/api/auth/login", json=login), 403)
    assert blocked["error"]["message"] == "Учётная запись заблокирована"
    assert [await app.rows(query) for query in paths] == snapshot
    unblock = f"/api/moderation/users/{dispute['users']['owner']}/unblock"
    json_result(await mod.post(unblock, json={"confirmed": False}), 400)
    json_result(await mod.post(unblock, json={"confirmed": True}), 200)
    for session in (owner, another):
        assert (await session.get("/api/profile/me")).status_code == 401
    assert (
        json_result(await outsider.post("/api/auth/login", json=login), 200)["user"][
            "username"
        ]
        == "owner"
    )
