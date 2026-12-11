import re

import pytest
from playwright.async_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.fs("F_Group_1", "F_Group_2", "F_Group_3", "F_Group_4")
async def test_user_creates_group_and_sees_owner_card(app, browsers):
    await app.seed(users={"owner": {}, "other": {}})
    page = await browsers.actor("owner")
    await page.goto("/groups/")
    await page.get_by_role("link", name="Создать группу").click()
    await expect(page.get_by_role("heading", name="Новая группа")).to_be_visible()
    title = page.get_by_label("Название группы")
    await title.fill("Аб")
    save = page.get_by_role("button", name="Сохранить изменения")
    await save.click()
    assert await app.rows("SELECT count(*) FROM fine_usergroups") == [(0,)]
    await title.fill("Книжный клуб")
    await page.get_by_label("Описание группы").fill("Клуб книголюбов.")
    await save.click()
    await expect(page.get_by_role("heading", name="Книжный клуб")).to_be_visible()
    await page.goto("/groups/")
    card = page.get_by_role("article").filter(has_text="Книжный клуб")
    await expect(card).to_contain_text("Ваша роль: Владелец · Участников: 1 из 50")
    assert await app.rows("SELECT title, description FROM fine_usergroups") == [
        ("Книжный клуб", "Клуб книголюбов.")
    ]


@pytest.mark.fs(
    "F_Group_5", "F_Group_6", "F_Group_7", "F_Group_11", "F_Group_12", "F_Group_13"
)
async def test_owner_invites_friend_and_members_manage_their_places(app, browsers):
    ids = await app.seed(
        users={role: {} for role in ("owner", "friend", "member")},
        groups={"Клуб": {"founder": "owner", "members": ["member"]}},
        friends=[("owner", "friend", False), ("friend", "owner", False)],
    )
    group = ids["groups"]["Клуб"]
    path = f"/groups/group/{group['id']}/"
    owner = await browsers.actor(
        "owner", permissions=["clipboard-read", "clipboard-write"]
    )
    await owner.goto(path)
    await expect(owner.get_by_role("button", name="Покинуть группу")).to_have_count(0)
    await owner.get_by_role("button", name="Скопировать ссылку").click()
    await expect(
        owner.get_by_role("button", name=re.compile("Скопирован"))
    ).to_be_visible()
    assert (
        await owner.evaluate("navigator.clipboard.readText()")
        == f"{browsers.origin}/invites/groups/{group['token']}/"
    )

    await owner.get_by_role("button", name="Показать список участников").click()
    await owner.get_by_text("Добавить пользователя", exact=True).click()
    await owner.get_by_role("button", name="Пригласить", exact=True).click()

    friend = await browsers.actor("friend")
    await friend.goto("/groups/")
    await expect(friend.get_by_text("Вы пока не состоите в группах.")).to_be_visible()
    await friend.get_by_role("button", name="Принять приглашение").click()
    await expect(
        friend.get_by_text("Ваша роль: Участник · Участников: 3 из 50")
    ).to_be_visible()

    member = await browsers.actor("member")
    await member.goto(path)
    await expect(member.get_by_role("button", name="Скопировать ссылку")).to_have_count(
        0
    )
    await member.get_by_role("button", name="Покинуть группу").click()
    await expect(member.get_by_text("Вы пока не состоите в группах.")).to_be_visible()

    await owner.goto(path)
    await owner.get_by_role("button", name="Показать список участников").click()
    await owner.get_by_text("Удалить пользователя", exact=True).click()
    await owner.get_by_role("button", name="Удалить", exact=True).click()
    await friend.goto("/groups/")
    await expect(friend.get_by_text("Вы пока не состоите в группах.")).to_be_visible()


@pytest.mark.parametrize(
    "kind",
    [
        pytest.param("group", marks=pytest.mark.fs("F_Group_8")),
        pytest.param("user", marks=pytest.mark.fs("F_Group_9", "F_Group_10")),
    ],
)
async def test_invited_user_sees_membership_limit(app, browsers, kind):
    groups = {"Целевой клуб": {"founder": "owner"}}
    extras = {}
    if kind == "group":
        extras = {"bulk_users": {"stub": 49}}
        groups["Целевой клуб"]["members"] = [f"stub{i}" for i in range(49)]
    else:
        groups.update({f"Клуб {i}": {"founder": "actor"} for i in range(20)})
    ids = await app.seed(users={"owner": {}, "actor": {}}, groups=groups, **extras)
    group = ids["groups"]["Целевой клуб"]
    page = await browsers.actor("actor")
    await page.goto(f"/invites/groups/{group['token']}/")
    await page.get_by_role("button", name="Вступить в группу").click()
    message = (
        "В группе уже 50 участников" if kind == "group" else "Достигнут лимит 20 групп"
    )
    await expect(page.get_by_text(message, exact=True)).to_be_visible()
    await page.goto("/groups/")
    await expect(
        page.get_by_role("heading", name="Целевой клуб", exact=True)
    ).to_have_count(0)


@pytest.mark.fs("F_Group_14", "F_Group_15", "F_Group_16")
async def test_owner_cancels_then_confirms_group_deletion(app, browsers):
    ids = await app.seed(
        users={"owner": {}, "member": {}},
        groups={"Книжный клуб": {"founder": "owner", "members": ["member"]}},
    )
    group = ids["groups"]["Книжный клуб"]
    owner = await browsers.actor("owner")
    await owner.goto(f"/groups/group/{group['id']}/")
    trigger = owner.get_by_text("Удалить группу", exact=True).first
    await owner.locator("#Modal").evaluate("""element => {
        window.groupModalShown = new Promise(resolve =>
            element.addEventListener('shown.bs.modal', () => resolve(true), {once: true}));
    }""")
    await trigger.click()
    await owner.evaluate("window.groupModalShown")
    dialog = owner.get_by_role("dialog", name="Удаление группы")
    await expect(
        dialog.get_by_text("После нажатия на кнопку, группа будет навсегда удалена.")
    ).to_be_visible()
    await dialog.get_by_role("button", name="Закрыть окно").click()
    await expect(dialog).to_be_hidden()
    assert await app.rows(
        "SELECT deleted_at IS NULL FROM fine_usergroups WHERE id=%s", group["id"]
    ) == [(True,)]
    await trigger.click()
    await dialog.get_by_role("button", name="Удалить группу").click()
    await expect(owner.get_by_text("Вы пока не состоите в группах.")).to_be_visible()
    member = await browsers.actor("member")
    await member.goto("/groups/")
    await expect(member.get_by_text("Вы пока не состоите в группах.")).to_be_visible()
    await member.goto(f"/invites/groups/{group['token']}/")
    await expect(member.get_by_text("Группа недоступна", exact=True)).to_be_visible()


@pytest.mark.fs("F_Group_17")
async def test_group_event_share_leaves_recipient_to_join_independently(app, browsers):
    ids = await app.seed(
        users={"owner": {}, "member": {}, "other": {}},
        groups={"Клуб": {"founder": "owner", "members": ["member"]}},
        events={"Встреча в клубе": {"author": "owner", "type": 0}},
    )
    event = ids["events"]["Встреча в клубе"]["id"]
    group = ids["groups"]["Клуб"]["id"]
    owner = await browsers.actor("owner")
    await owner.goto(f"/menu/event/{event}")
    await owner.get_by_label("Пригласить группу").select_option(label="Клуб")
    await owner.get_by_role("button", name="Отправить приглашение группе").click()
    assert await app.rows(
        "SELECT user_id,status FROM fine_eventparticipation WHERE event_id=%s", event
    ) == [
        (ids["users"]["owner"], "ORGANIZER"),
    ]
    other = await browsers.actor("other")
    denied = await other.goto(f"/groups/group/{group}/")
    assert denied.status == 403
    member = await browsers.actor("member")
    await member.goto(f"/groups/group/{group}/")
    await member.get_by_role("link", name="Встреча в клубе").click()
    await expect(
        member.get_by_role("heading", name="Ваш статус: Приглашён")
    ).to_be_visible()
    await member.get_by_role("button", name="Подтвердить участие").click()
    await expect(
        member.get_by_role("heading", name="Ваш статус: Участвует")
    ).to_be_visible()


@pytest.mark.fs("F_Group_10")
async def test_user_at_membership_limit_cannot_create_group_in_browser(app, browsers):
    await app.seed(
        users={"owner": {}},
        groups={f"Группа {index}": {"founder": "owner"} for index in range(20)},
    )
    page = await browsers.actor("owner")
    await page.goto("/groups/")
    await page.get_by_role("link", name="Создать группу").click()
    await page.get_by_label("Название группы").fill("Двадцать первая группа")
    async with page.expect_response(
        lambda response: response.request.method == "POST"
    ) as submitted:
        await page.get_by_role("button", name="Сохранить изменения").click()
    response = await submitted.value
    assert response.status == 403 or "Достигнут лимит 20 групп" in await response.text()
    assert await app.rows(
        "SELECT count(*) FROM fine_usergroups WHERE deleted_at IS NULL"
    ) == [(20,)]
