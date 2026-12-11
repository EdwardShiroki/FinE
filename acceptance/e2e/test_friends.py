import pytest
from playwright.async_api import expect

from acceptance.scenarios import bilateral

pytestmark = pytest.mark.e2e


async def incoming(page):
    await page.goto("/friends/")
    await page.get_by_text("Запросы на дружбу", exact=False).first.click()


@pytest.mark.fs(
    "F_Friend_1", "F_Friend_3", "F_Friend_4", "F_Friend_5", "F_Friend_6", "F_Friend_8"
)
@pytest.mark.parametrize("accept", [False, True], ids=["decline", "accept-and-remove"])
async def test_search_request_and_manage_friendship(app, browsers, accept):
    await app.seed(users={"alice": {}, "robert": {}, "robina": {}})
    alice = await browsers.actor("alice")
    await alice.goto("/search_friends/")
    await alice.get_by_label("Введите имя пользователя").fill("robe")
    await alice.get_by_role("button", name="Поиск", exact=True).click()
    await expect(alice.get_by_role("link", name="@robert", exact=True)).to_be_visible()
    await expect(alice.get_by_role("link", name="@robina", exact=True)).to_have_count(0)
    await alice.get_by_role("button", name="Добавить в друзья", exact=True).click()

    bob = await browsers.actor("robert")
    await incoming(bob)
    await expect(bob.get_by_role("link", name="@alice", exact=True)).to_be_visible()
    await expect(bob.get_by_role("button", name="Принять", exact=True)).to_be_visible()
    await expect(
        bob.get_by_role("button", name="Отклонить", exact=True)
    ).to_be_visible()
    await bob.get_by_role(
        "button", name="Принять" if accept else "Отклонить", exact=True
    ).click()
    await alice.goto("/friends/")
    if accept:
        await expect(
            alice.get_by_role("link", name="@robert", exact=True)
        ).to_be_visible()
        await expect(bob.get_by_role("link", name="@alice", exact=True)).to_be_visible()
        await alice.get_by_role("button", name="Удалить", exact=True).click()
        await bob.reload()
    await expect(alice.get_by_role("heading", name="У Вас нет друзей.")).to_be_visible()
    await expect(bob.get_by_role("heading", name="У Вас нет друзей.")).to_be_visible()
    assert await app.rows("SELECT count(*) FROM fine_friends") == [(0,)]


@pytest.mark.fs("F_Friend_7")
async def test_full_friend_list_shows_refusal_in_ui(app, browsers):
    await app.seed(
        users={"owner": {}, "sender": {}},
        bulk_users={"pal": 200},
        friends=[*bilateral("owner", "pal", 200), ("sender", "owner", True)],
    )
    page = await browsers.actor("owner")
    await incoming(page)
    await page.get_by_role("button", name="Принять", exact=True).click()
    await expect(page.get_by_text("Достигнут лимит 200 друзей")).to_be_visible()


@pytest.mark.fs("F_Friend_2")
async def test_self_search_offers_no_friend_request_action(app, browsers):
    await app.seed(users={"actor": {}})
    page = await browsers.actor("actor")
    await page.goto("/search_friends/")
    await page.get_by_label("Введите имя пользователя").fill("actor")
    await page.get_by_role("button", name="Поиск", exact=True).click()
    await expect(page.get_by_role("button", name="Добавить в друзья")).to_have_count(0)
    assert await app.rows("SELECT count(*) FROM fine_friends") == [(0,)]
