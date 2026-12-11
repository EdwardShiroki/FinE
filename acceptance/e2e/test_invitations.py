import re

import pytest
from playwright.async_api import expect

from acceptance.e2e.conftest import sign_in
from acceptance.e2e.test_auth_profile import fill_registration

pytestmark = pytest.mark.e2e


@pytest.mark.fs("F_Part_1", "F_Part_2", "F_Part_3", "F_Part_4", "F_Part_7", "F_Part_8")
async def test_open_event_join_and_leave_and_closed_event_requires_invite(
    app, browsers
):
    ids = await app.seed(
        users={"owner": {}, "guest": {}, "invited": {}},
        events={
            "Открытая встреча": {
                "author": "owner",
                "participants": {"invited": "INVITED"},
            },
            "Закрытая встреча": {"author": "owner", "type": 0},
        },
    )
    event = ids["events"]["Открытая встреча"]["id"]
    owner = await browsers.actor("owner")
    await owner.goto(f"/menu/event/{event}")
    await expect(
        owner.get_by_role("heading", name="Ваш статус: Организатор")
    ).to_be_visible()
    await expect(
        owner.get_by_role("button", name="Выйти из мероприятия")
    ).to_have_count(0)
    await expect(owner.get_by_role("heading", name="Участники · 1")).to_be_visible()
    await expect(owner.get_by_role("link", name="Invited", exact=True)).to_have_count(0)
    guest = await browsers.actor("guest")
    await guest.goto(f"/menu/event/{event}")
    await expect(
        guest.get_by_role("heading", name="Ваш статус: Не участвует")
    ).to_be_visible()
    await guest.get_by_role("button", name="Вступить в мероприятие").click()
    await expect(
        guest.get_by_role("heading", name="Ваш статус: Участвует")
    ).to_be_visible()
    await expect(guest.get_by_role("heading", name="Участники · 2")).to_be_visible()
    await guest.get_by_role("button", name="Выйти из мероприятия").click()
    await expect(
        guest.get_by_role("heading", name="Ваш статус: Не участвует")
    ).to_be_visible()
    await expect(guest.get_by_role("heading", name="Участники · 1")).to_be_visible()
    await guest.goto(f"/menu/event/{ids['events']['Закрытая встреча']['id']}")
    await expect(guest.get_by_text("Требуется приглашение", exact=True)).to_be_visible()
    await expect(
        guest.get_by_role("button", name="Вступить в мероприятие")
    ).to_have_count(0)


@pytest.mark.fs("F_Auth_11", "F_Part_5", "F_Part_6", "F_Part_11", "F_Part_12")
@pytest.mark.parametrize("event_type", [0, 1], ids=["closed", "open"])
@pytest.mark.parametrize("register", [False, True], ids=["login", "registration"])
async def test_guest_accepts(app, browsers, event_type, register):
    ids = await app.seed(
        users={"owner": {}, "existing": {}},
        events={
            "Целевая встреча": {"author": "owner", "type": event_type},
        },
    )
    event = ids["events"]["Целевая встреча"]
    guest = await browsers.new()
    await guest.goto(f"/invites/events/{event['token']}/")
    panel = guest.get_by_role("main")
    await expect(panel.get_by_role("heading", name="Целевая встреча")).to_be_visible()
    await expect(panel.get_by_role("link", name="Войти", exact=True)).to_be_visible()
    await expect(
        panel.get_by_role("link", name="Зарегистрироваться", exact=True)
    ).to_be_visible()
    name = "existing"
    if register:
        await panel.get_by_role("link", name="Зарегистрироваться", exact=True).click()
        form = await fill_registration(guest)
        await form.get_by_role("button", name="Зарегистрироваться").click()
        name = "guest-user"
    else:
        await panel.get_by_role("link", name="Войти", exact=True).click()
    await sign_in(guest, name)
    await expect(guest).to_have_url(re.compile(rf"/menu/event/{event['id']}$"))
    await expect(guest.get_by_role("heading", name="Целевая встреча")).to_be_visible()
    await expect(
        guest.get_by_role(
            "heading",
            name=f"Ваш статус: {'Не участвует' if event_type else 'Приглашён'}",
        )
    ).to_be_visible()
    await guest.get_by_role(
        "button",
        name="Вступить в мероприятие" if event_type else "Подтвердить участие",
        exact=True,
    ).click()
    await expect(
        guest.get_by_role("heading", name="Ваш статус: Участвует")
    ).to_be_visible()


@pytest.mark.fs("F_Part_9", "F_Part_10")
async def test_organizer_and_member_copy_the_same_link(app, browsers):
    ids = await app.seed(
        users={"owner": {}, "member": {}, "other": {}},
        events={
            "Встреча": {"author": "owner", "participants": {"member": "JOINED"}},
        },
    )
    event = ids["events"]["Встреча"]
    expected = f"{browsers.origin}/invites/events/{event['token']}/"
    for role in ("owner", "member"):
        page = await browsers.actor(
            role, permissions=["clipboard-read", "clipboard-write"]
        )
        await page.goto(f"/menu/event/{event['id']}")
        await expect(page.get_by_label("Ссылка-приглашение")).to_have_value(expected)
        button = page.get_by_role("button", name="Скопировать ссылку")
        await button.click()
        await expect(
            page.get_by_role("button", name=re.compile("Скопирован"))
        ).to_be_visible()
        assert await page.evaluate("navigator.clipboard.readText()") == expected
    other = await browsers.actor("other")
    await other.goto(f"/menu/event/{event['id']}")
    await expect(other.get_by_role("button", name="Скопировать ссылку")).to_have_count(
        0
    )
