import asyncio

import pytest

from acceptance.scenarios import bilateral, json_result

pytestmark = pytest.mark.api


async def request(client, user_id, status):
    return json_result(
        await client.post("/api/friend-requests", json={"user_id": user_id}), status
    )


async def count_friends(app, user):
    (count,) = await app.rows(
        "SELECT count(*) FROM fine_friends WHERE from_user_id=%s AND NOT waiting", user
    )
    return count[0]


@pytest.mark.fs("F_Friend_1")
@pytest.mark.parametrize(
    ("query", "status", "count"),
    [
        ("  fr  ", 200, 20),
        ("friend01", 200, 1),
        ("FRIEND01", 200, 1),
        ("f", 400, None),
        ("a" * 31, 400, None),
        ("фр", 400, None),
        ("bad query", 400, None),
        ("zz", 200, 0),
    ],
)
async def test_username_search_limits_and_matches(app, query, status, count):
    await app.seed(users={"owner": {}, "friend01": {}}, bulk_users={"friend": 25})
    owner = await app.client("owner")
    result = json_result(
        await owner.get("/api/users/search", params={"q": query}), status
    )
    if status == 200:
        assert len(result["items"]) == count
        assert all(
            query.strip().lower() in user["username"].lower()
            for user in result["items"]
        )
    else:
        assert result["error"]["message"]


@pytest.mark.fs("F_Friend_2", "F_Friend_3", "F_Friend_5", "F_Friend_8")
async def test_request_constraints_acceptance_and_two_sided_removal(app):
    seeded = await app.seed(users={"alice": {}, "bob": {}, "other": {}})
    uid = seeded["users"]
    alice, bob, other = [await app.client(name) for name in ("alice", "bob", "other")]
    assert (await request(alice, uid["alice"], 409))["error"]["code"] == "self_friend"
    pending = await request(alice, uid["bob"], 201)
    assert pending["status"] == "PENDING"
    await request(alice, uid["bob"], 409)
    await request(bob, uid["alice"], 409)
    path = f"/api/friend-requests/{pending['id']}/accept"
    json_result(await other.post(path), 404)
    assert json_result(await bob.post(path), 200)["status"] == "FRIEND"
    await request(alice, uid["bob"], 409)
    assert await app.rows(
        "SELECT from_user_id, to_user_id, waiting FROM fine_friends ORDER BY from_user_id"
    ) == [
        (uid["alice"], uid["bob"], False),
        (uid["bob"], uid["alice"], False),
    ]
    assert (await bob.post("/friends/", data={"del_friend": pending["id"]})).is_redirect
    assert await app.rows("SELECT * FROM fine_friends") == []


@pytest.mark.fs("F_Friend_6")
async def test_declined_request_adds_neither_friend(app):
    ids = await app.seed(users={"alice": {}, "bob": {}})
    alice, bob = [await app.client(name) for name in ("alice", "bob")]
    pending = await request(alice, ids["users"]["bob"], 201)
    assert (
        await bob.post("/friends/", data={"cancel_from_request": pending["id"]})
    ).is_redirect
    assert await app.rows("SELECT from_user_id, to_user_id FROM fine_friends") == []


@pytest.mark.fs("F_Friend_7")
@pytest.mark.parametrize("full_side", ["sender", "recipient"])
async def test_friend_limit_applies_to_both_actors_at_199_200_and_201(app, full_side):
    ids = await app.seed(
        users={name: {} for name in ("sender", "recipient", "spare")},
        bulk_users={"pal": 199},
        friends=bilateral(full_side, "pal", 199),
    )
    uids = ids["users"]
    sender, recipient, spare = [
        await app.client(role) for role in ("sender", "recipient", "spare")
    ]
    pending = await request(sender, uids["recipient"], 201)
    assert await count_friends(app, uids[full_side]) == 199
    json_result(
        await recipient.post(f"/api/friend-requests/{pending['id']}/accept"), 200
    )
    assert await count_friends(app, uids[full_side]) == 200
    if full_side == "sender":
        pending = await request(sender, uids["spare"], 201)
        accepting = spare
    else:
        pending = await request(spare, uids["recipient"], 201)
        accepting = recipient
    response = await accepting.post(f"/api/friend-requests/{pending['id']}/accept")
    assert "200" in json_result(response, 409)["error"]["message"]
    assert await count_friends(app, uids[full_side]) == 200
    assert await count_friends(app, uids["spare"]) == 0


@pytest.mark.fs("F_Friend_7")
async def test_last_friend_slot_has_one_winner_under_concurrent_accepts(app):
    ids = await app.seed(
        users={name: {} for name in ("owner", "first", "second")},
        bulk_users={"pal": 199},
        friends=bilateral("owner", "pal", 199),
    )
    owner, first, second = [
        await app.client(name) for name in ("owner", "first", "second")
    ]
    pending = [
        await request(client, ids["users"]["owner"], 201) for client in (first, second)
    ]
    results = await asyncio.gather(
        *[owner.post(f"/api/friend-requests/{item['id']}/accept") for item in pending]
    )
    assert sorted(result.status_code for result in results) == [200, 409]
    assert await count_friends(app, ids["users"]["owner"]) == 200
