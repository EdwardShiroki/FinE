import asyncio

import pytest

from acceptance.scenarios import json_result

pytestmark = pytest.mark.api


async def groups(client):
    return json_result(await client.get("/api/groups"), 200)["items"]


@pytest.mark.fs("F_Group_1", "F_Group_2", "F_Group_3", "F_Group_4")
@pytest.mark.parametrize(
    ("title", "description", "valid"),
    [
        ("", "", False),
        ("ab", "", False),
        ("abc", "", True),
        ("я" * 60, "x" * 500, True),
        ("я" * 61, "", False),
        ("А  б", "", False),
        ("valid", "x" * 501, False),
        ("valid", "control\x07", False),
        ("Группа 1", "Строка 1\nСтрока 2", True),
    ],
)
async def test_group_fields_and_owner_only_initial_membership(
    app, title, description, valid
):
    ids = await app.seed(users={"owner": {}, "other": {}})
    owner, other = [await app.client(name) for name in ("owner", "other")]
    response = await owner.post(
        "/api/groups",
        json={
            "title": title,
            "description": description,
            "members": [ids["users"]["other"]],
        },
    )
    result = json_result(response, 201 if valid else 400)
    assert await groups(other) == []
    listing = await groups(owner)
    if valid:
        assert listing == [
            {
                "id": result["id"],
                "title": title,
                "owner_id": ids["users"]["owner"],
                "participant_count": 1,
                "role": "OWNER",
            }
        ]
    else:
        assert listing == [] and result["error"]["message"]


@pytest.mark.fs(
    "F_Group_5", "F_Group_6", "F_Group_7", "F_Group_11", "F_Group_12", "F_Group_13"
)
async def test_group_invitations_and_exits_require_proper_actor(app):
    ids = await app.seed(
        users={name: {} for name in ("owner", "friend", "member", "other")},
        friends=[("owner", "friend", False), ("friend", "owner", False)],
        groups={"Группа": {"founder": "owner", "members": ["member"]}},
    )
    group = ids["groups"]["Группа"]
    owner, friend, member, other = [
        await app.client(name) for name in ("owner", "friend", "member", "other")
    ]
    route = f"/api/groups/{group['id']}/invitations"
    json_result(
        await member.post(route, json={"friend_id": ids["users"]["friend"]}), 404
    )
    json_result(await owner.post(route, json={"friend_id": ids["users"]["other"]}), 409)
    invitation = json_result(
        await owner.post(route, json={"friend_id": ids["users"]["friend"]}), 201
    )
    assert await groups(friend) == []
    accept = f"/api/group-invitations/{invitation['id']}/accept"
    json_result(await other.post(accept), 404)
    json_result(await friend.post(accept), 200)
    assert (await groups(friend))[0]["role"] == "MEMBER"
    assert (await groups(owner))[0]["participant_count"] == 3
    assert (
        await owner.post(f"/groups/group/{group['id']}/", data={"del": "user"})
    ).status_code == 403
    assert (
        await member.post(f"/groups/group/{group['id']}/", data={"del": "user"})
    ).is_redirect
    assert await groups(member) == []
    remove = f"/groups/group/remove_from_the_group/{group['id']}"
    response = await owner.post(remove, data={"delete": ids["users"]["friend"]})
    assert response.status_code in (200, 302)
    assert await groups(friend) == []
    assert (await groups(owner))[0]["participant_count"] == 1


@pytest.mark.fs("F_Group_8")
@pytest.mark.parametrize("concurrent", [False, True])
async def test_group_seating_49_50_51_via_public_link(app, concurrent):
    ids = await app.seed(
        users={name: {} for name in ("owner", "first", "second")},
        bulk_users={"member": 48},
        groups={
            "Группа": {"founder": "owner", "members": [f"member{i}" for i in range(48)]}
        },
    )
    first, second, owner = [
        await app.client(name) for name in ("first", "second", "owner")
    ]
    assert (await groups(owner))[0]["participant_count"] == 49
    path = f"/invites/groups/{ids['groups']['Группа']['token']}/"
    if concurrent:
        responses = await asyncio.gather(first.post(path), second.post(path))
    else:
        responses = [await first.post(path), await second.post(path)]
    assert sorted(result.status_code for result in responses) == [200, 302]
    assert len(await groups(first)) + len(await groups(second)) == 1
    assert (await groups(owner))[0]["participant_count"] == 50
    refused = next(result for result in responses if result.status_code == 200)
    assert "В группе уже 50 участников" in refused.text


@pytest.mark.fs("F_Group_9", "F_Group_10")
@pytest.mark.parametrize("last_action", ["create", "join", "race"])
async def test_membership_limit_is_shared_by_group_creation_and_joining(
    app, last_action
):
    ids = await app.seed(
        users={"owner": {}, "actor": {}},
        groups={
            f"Группа {i:02}": {"founder": "actor"}
            if i < 10
            else {"founder": "owner", "members": ["actor"]}
            for i in range(19)
        }
        | {"Целевая группа": {"founder": "owner"}},
    )
    actor = await app.client("actor")
    previous = await groups(actor)
    assert len(previous) == 19
    path = f"/invites/groups/{ids['groups']['Целевая группа']['token']}/"
    create = "/api/groups"
    if last_action == "race":
        await asyncio.gather(
            actor.post(path), actor.post(create, json={"title": "Двадцатая группа"})
        )
    elif last_action == "create":
        json_result(await actor.post(create, json={"title": "Двадцатая группа"}), 201)
        denied = await actor.post(path)
        assert denied.status_code == 200 and "Достигнут лимит 20 групп" in denied.text
    else:
        assert (await actor.post(path)).is_redirect
        json_result(
            await actor.post(create, json={"title": "Двадцать первая группа"}), 409
        )
    final = await groups(actor)
    assert len(final) == 20
    assert {group["id"] for group in previous} < {group["id"] for group in final}
    json_result(await actor.post(create, json={"title": "Ещё одна группа"}), 409)
    assert await groups(actor) == final


@pytest.mark.fs("F_Group_14", "F_Group_15", "F_Group_16")
async def test_deleted_group_has_no_members_and_its_link_is_revoked(app):
    ids = await app.seed(
        users={"owner": {}, "member": {}},
        groups={
            "Целевая группа": {"founder": "owner", "members": ["member"]},
        },
    )
    group = ids["groups"]["Целевая группа"]
    owner, member = [await app.client(role) for role in ("owner", "member")]
    path = f"/groups/group/{group['id']}/"
    assert (await member.post(path, data={"del": "del"})).status_code == 403
    assert (await owner.get(path)).status_code == 200
    assert (await owner.post(path, data={"del": "del"})).is_redirect
    assert await groups(owner) == [] and await groups(member) == []
    assert await app.rows(
        "SELECT count(*) FROM fine_usergroups_members WHERE usergroups_id=%s",
        group["id"],
    ) == [(0,)]
    revoked = await member.get(f"/invites/groups/{group['token']}/")
    assert revoked.status_code == 404 and "Группа недоступна" in revoked.text
