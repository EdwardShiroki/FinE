from datetime import UTC, datetime, timedelta

import pytest

from acceptance.app import PASSWORD, set_csrf
from acceptance.scenarios import json_result

pytestmark = pytest.mark.api


@pytest.fixture
async def participants(app):
    return await app.seed(
        users={name: {} for name in ("owner", "member", "other")},
        events={
            "Открытое": {"author": "owner"},
            "Закрытое": {
                "author": "owner",
                "type": 0,
                "participants": {"other": "JOINED"},
            },
            "Начавшееся": {
                "author": "owner",
                "participants": {"member": "JOINED"},
                "starts_at": (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),
            },
        },
    )


@pytest.mark.fs("F_Part_1", "F_Part_2", "F_Part_3", "F_Part_4", "F_Part_7")
async def test_join_leave_and_denials_change_only_allowed_status(app, participants):
    owner, member = [await app.client(user) for user in ("owner", "member")]
    open_id, closed_id, started_id = [
        participants["events"][kind]["id"]
        for kind in ("Открытое", "Закрытое", "Начавшееся")
    ]
    path = f"/api/events/{open_id}"
    assert json_result(await member.get(path), 200)["own_status"] is None
    assert json_result(await owner.post(path + "/leave"), 409)["error"]["message"]
    assert json_result(await owner.get(path), 200)["own_status"] == "ORGANIZER"
    assert (
        json_result(await member.post(f"/api/events/{closed_id}/join"), 403)["error"][
            "message"
        ]
        == "Требуется приглашение"
    )
    assert (
        json_result(await member.get(f"/api/events/{closed_id}"), 200)["own_status"]
        is None
    )
    assert json_result(await member.post(path + "/join"), 200)["status"] == "JOINED"
    assert json_result(await member.get(path), 200)["participant_count"] == 2
    assert json_result(await member.post(path + "/leave"), 200)["status"] is None
    assert json_result(await member.get(path), 200)["participant_count"] == 1
    json_result(await member.post(f"/api/events/{started_id}/leave"), 409)
    assert (
        json_result(await member.get(f"/api/events/{started_id}"), 200)["own_status"]
        == "JOINED"
    )


@pytest.mark.fs("F_Part_5", "F_Part_6", "F_Part_8", "F_Part_9", "F_Part_10")
async def test_closed_event_invitation_changes_status_only_after_redeem_and_join(
    app, participants
):
    event = participants["events"]["Закрытое"]
    path = f"/api/events/{event['id']}"
    owner, recipient, joined = [
        await app.client(user) for user in ("owner", "member", "other")
    ]
    before = json_result(await recipient.get(path), 200)
    assert before["invite_path"] is None and before["own_status"] is None
    link = f"/invites/events/{event['token']}/"
    assert json_result(await owner.get(path), 200)["invite_path"] == link
    assert json_result(await joined.get(path), 200)["invite_path"] == link
    json_result(await recipient.get(f"/api/invites/events/{event['token']}"), 200)
    invited = json_result(await recipient.post("/api/invites/events/redeem"), 200)
    assert (
        invited["own_status"],
        invited["participant_count"],
        invited["invite_path"],
    ) == ("INVITED", 2, None)
    json_result(await recipient.post(path + "/join"), 200)
    final = json_result(await recipient.get(path), 200)
    assert (final["own_status"], final["participant_count"], final["invite_path"]) == (
        "JOINED",
        3,
        link,
    )


@pytest.mark.fs("F_Auth_11", "F_Part_11", "F_Part_12")
@pytest.mark.parametrize("kind", ["Открытое", "Закрытое"])
async def test_invitation_survives_guest_session_rotation(app, participants, kind):
    event = participants["events"][kind]
    guest = await app.client()
    invite = json_result(await guest.get(f"/api/invites/events/{event['token']}"), 200)
    assert invite["event_id"] == event["id"] and invite["requires_login"] is True
    result = await guest.post(
        "/api/auth/login", json={"username": "member", "password": PASSWORD}
    )
    assert json_result(result, 200)["return_target"] == "/invites/continue/"
    set_csrf(guest)
    redeemed = json_result(await guest.post("/api/invites/events/redeem"), 200)
    assert redeemed["id"] == event["id"]
    assert redeemed["own_status"] == ("INVITED" if kind == "Закрытое" else None)
