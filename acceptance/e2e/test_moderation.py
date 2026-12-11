import re

import pytest
from playwright.async_api import expect

from acceptance.e2e.conftest import sign_in

pytestmark = pytest.mark.e2e
TITLE = "Встреча для модерации"
COMMENT = "Комментарии о нарушении правил сервиса."
REASON = "Нарушение подтверждено"


@pytest.fixture
async def prepared(app):
    return await app.seed(
        users={
            role: ({"role": "MODERATOR"} if role == "moderator" else {})
            for role in ("owner", "member", "invited", "reporter", "moderator")
        },
        events={
            TITLE: {
                "author": "owner",
                "participants": {"member": "JOINED", "invited": "INVITED"},
            }
        },
        reports={
            "event": {"author": "reporter", "event": TITLE, "comment": COMMENT},
            "user": {"author": "reporter", "user": "owner", "comment": COMMENT},
        },
    )


@pytest.mark.fs("F_Mod_1", "F_Mod_3", "F_Mod_4")
@pytest.mark.parametrize("kind", ["Мероприятие", "Пользователь"])
async def test_user_submits_both_types_of_report_after_correcting_error(
    app, browsers, prepared, kind
):
    page = await browsers.actor("reporter")
    await page.goto("/reports/my_reports/")
    await page.get_by_text("Создать Жалобу", exact=True).click()
    await expect(page.get_by_role("heading", name="Отправить жалобу")).to_be_visible()
    await page.get_by_label("Тип объекта").select_option(label=kind)
    id_ = (
        prepared["events"][TITLE]["id"]
        if kind == "Мероприятие"
        else prepared["users"]["owner"]
    )
    await page.get_by_label("ID объекта").fill("999999")
    await page.get_by_label("Категория жалобы").select_option(label="Спам")
    await page.get_by_label(re.compile(r"^Комментарий:?$")).fill(COMMENT)
    await page.get_by_role("button", name="Отправить", exact=True).click()
    await expect(page.locator(".invalid-feedback").first).to_be_visible()
    assert await app.rows("SELECT count(*) FROM fine_report") == [(2,)]
    await page.get_by_label("ID объекта").fill(str(id_))
    await page.get_by_role("button", name="Отправить", exact=True).click()
    await expect(
        page.get_by_role("heading", name="Жалоба №3", exact=True)
    ).to_be_visible()
    assert await app.rows("SELECT count(*) FROM fine_report") == [(3,)]


@pytest.mark.fs("F_Mod_5", "F_Mod_6", "F_Mod_7")
async def test_moderator_reads_report_from_queue_and_rejects_it(
    app, browsers, prepared
):
    report = prepared["reports"]["event"]
    page = await browsers.actor("moderator")
    await page.get_by_role("link", name="Модерация", exact=True).click()
    await expect(page.get_by_role("heading", name="Жалобы", exact=True)).to_be_visible()
    item = page.get_by_role("article").filter(
        has=page.get_by_role("heading", name=f"Жалоба №{report}", exact=True)
    )
    for content in (TITLE, "@reporter", "Спам", COMMENT, "Новая"):
        await expect(item).to_contain_text(content)
    await expect(item).to_contain_text(re.compile(r"\d{2}\.\d{2}\.\d{4}"))
    await item.get_by_role("link", name="Открыть жалобу").click()
    await page.get_by_label("Решение").select_option("reject")
    await page.get_by_role("button", name="Применить решение").click()
    await expect(page.get_by_text("Отклонена", exact=True)).to_be_visible()
    await expect(page.get_by_role("heading", name="Решение сохранено")).to_be_visible()
    assert await app.rows("SELECT status FROM fine_event") == [(True,)]


@pytest.mark.parametrize(
    "moderated",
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
                "F_Event_18",
                "F_Notify_2",
                "F_Notify_3",
                "F_Notify_4",
                "F_Notify_5",
                "F_Mod_8",
                "F_Mod_9",
            ),
        ),
    ],
)
async def test_confirmation_removes_event_and_recipient_can_read_notice(
    app, browsers, prepared, moderated
):
    event = prepared["events"][TITLE]
    if moderated:
        mod = await browsers.actor("moderator")
        await mod.goto(f"/moderation/reports/{prepared['reports']['event']}/")
        await mod.get_by_label("Решение").select_option("delete_event")
        await mod.get_by_label("Комментарий модератора").fill(REASON)
        submit = mod.get_by_role("button", name="Применить решение")
        await submit.click()
        await expect(mod.get_by_text("Новая", exact=True)).to_be_visible()
        assert await app.rows("SELECT status FROM fine_event") == [(True,)]
        await mod.get_by_role(
            "checkbox", name=re.compile("Подтверждаю удаление")
        ).check()
        await submit.click()
        await expect(mod.get_by_text("Решена", exact=True)).to_be_visible()
    else:
        owner = await browsers.actor("owner")
        await owner.goto(f"/menu/event/{event['id']}")
        submit = owner.get_by_role("button", name="Удалить мероприятие")
        await submit.click()
        await expect(
            owner.get_by_role("heading", name=TITLE, exact=True)
        ).to_be_visible()
        assert await app.rows("SELECT status FROM fine_event") == [(True,)]
        await owner.get_by_role(
            "checkbox", name=re.compile("Подтверждаю удаление")
        ).check()
        await submit.click()
        await expect(
            owner.get_by_role("heading", name=TITLE, exact=True)
        ).to_have_count(0)
    member = await browsers.actor("member")
    await member.get_by_role("link", name="Уведомления", exact=True).click()
    notice = member.get_by_role("article").filter(has_text=TITLE)
    await expect(notice.get_by_text("Новое", exact=True)).to_be_visible()
    await expect(notice).to_contain_text("Удалено:")
    await expect(notice).to_contain_text("Модератор" if moderated else "Организатор")
    if moderated:
        await expect(notice).to_contain_text(REASON)
    await notice.get_by_role("button", name="Отметить прочитанным").click()
    await expect(notice).to_be_visible()
    await expect(notice.get_by_text("Новое", exact=True)).to_have_count(0)
    await member.goto(f"/invites/events/{event['token']}/")
    await expect(
        member.get_by_text("Мероприятие недоступно", exact=True)
    ).to_be_visible()


@pytest.mark.fs("F_Mod_10", "F_Mod_11", "F_Mod_13", "F_Mod_14")
async def test_moderator_blocks_user_then_restores_access_through_ui(
    app, browsers, prepared
):
    owner = await browsers.actor("owner")
    another = await browsers.actor("owner")
    mod = await browsers.actor("moderator")
    await mod.goto(f"/moderation/reports/{prepared['reports']['user']}/")
    await mod.get_by_label("Решение").select_option("block_user")
    apply = mod.get_by_role("button", name="Применить решение")
    await apply.click()
    await expect(mod.get_by_text("Новая", exact=True)).to_be_visible()
    await mod.get_by_role(
        "checkbox", name=re.compile("Подтверждаю удаление мероприятия или блокировку")
    ).check()
    await apply.click()
    await expect(mod.get_by_text("Решена", exact=True)).to_be_visible()
    for page in (owner, another):
        await page.goto("/feed/")
        await expect(
            page.get_by_role("heading", name="Вход", exact=True)
        ).to_be_visible()
    await sign_in(owner, "owner")
    await expect(
        owner.get_by_text("Учётная запись заблокирована", exact=True)
    ).to_be_visible()
    await mod.get_by_role("link", name="Перейти к разблокировке").click()
    await mod.get_by_role(
        "checkbox", name=re.compile("Подтверждаю восстановление")
    ).check()
    await mod.get_by_role("button", name="Разблокировать", exact=True).click()
    await expect(
        mod.get_by_role("heading", name="Заблокированных пользователей нет")
    ).to_be_visible()
    await sign_in(owner, "owner")
    await expect(owner.get_by_role("heading", name="Мероприятия рядом")).to_be_visible()
