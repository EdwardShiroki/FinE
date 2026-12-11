import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from playwright.async_api import expect

from acceptance.geocoder import ADDRESS, LATITUDE, LONGITUDE, OTHER_ADDRESS
from acceptance.scenarios import image

pytestmark = [pytest.mark.e2e, pytest.mark.geocoder]


def future_time(days):
    return (datetime.now(ZoneInfo("Europe/Moscow")) + timedelta(days=days)).strftime(
        "%Y-%m-%dT%H:%M"
    )


async def fill_event(
    page, title, *, address=ADDRESS, category="Музыка", event_format="Открытое", days=2
):
    form = page.locator("#event-form")
    await form.get_by_label(re.compile(r"^Название:?$")).fill(title)
    await form.get_by_label(re.compile(r"^Описание:?$")).fill(
        "Отмечаем встречу в центре Петербурга."
    )
    await form.get_by_label(re.compile(r"^Категория:?$")).select_option(label=category)
    await form.get_by_label(re.compile(r"^Формат:?$")).select_option(label=event_format)
    await form.get_by_label(re.compile(r"^Дата и время начала:?$")).fill(
        future_time(days)
    )
    await form.get_by_label(re.compile(r"^Дата и время окончания:?$")).fill("")
    await form.get_by_label(re.compile(r"^Адрес локации:?$")).fill(address)
    await form.get_by_role("button", name="Найти адрес на карте").click()
    return form


async def attach_cover(form):
    await form.locator("input[type=file]").set_input_files(
        {
            "name": "cover.png",
            "mimeType": "image/png",
            "buffer": image((640, 360)),
        }
    )


@pytest.mark.fs(
    "F_Event_1",
    "F_Event_2",
    "F_Event_3",
    "F_Event_4",
    "F_Event_5",
    "F_Event_6",
    "F_Event_7",
)
async def test_user_creates_event_after_correcting_location(app, browsers):
    await app.seed(users={"owner": {}})
    page = await browsers.actor("owner")
    await page.goto("/menu/event/create/")
    await expect(
        page.get_by_role("heading", name="Создание мероприятия")
    ).to_be_visible()
    title = "Вечерняя встреча"
    form = await fill_event(page, title, address="Санкт-Петербург")
    await expect(page.get_by_role("status")).to_contain_text(
        re.compile("Уточните|Адрес не найден")
    )
    await form.get_by_role("button", name="Создать", exact=True).click()
    await expect(form).to_be_visible()
    assert await app.rows("SELECT count(*) FROM fine_event") == [(0,)]
    await fill_event(page, title)
    await expect(page.get_by_role("status")).to_contain_text("Адрес найден")
    await attach_cover(form)
    await form.get_by_role("button", name="Создать", exact=True).click()
    await expect(page.get_by_role("heading", name=title)).to_be_visible()
    await expect(
        page.get_by_text("Отмечаем встречу в центре Петербурга.")
    ).to_be_visible()
    await expect(page.get_by_text("Музыка", exact=True)).to_be_visible()
    await expect(page.get_by_text("Открытое", exact=True)).to_be_visible()
    await expect(page.get_by_text(ADDRESS, exact=True)).to_be_visible()
    await expect(page.get_by_label("Расположение мероприятия")).to_be_visible()
    await expect(page.get_by_role("img", name="Обложка мероприятия")).to_be_visible()
    await expect(
        page.get_by_role("heading", name="Ваш статус: Организатор")
    ).to_be_visible()
    await expect(page.get_by_role("heading", name="Участники · 1")).to_be_visible()
    await expect(page.get_by_role("link", name="Owner · @owner")).to_be_visible()
    assert await app.rows("SELECT name, latitude, longitude FROM fine_event") == [
        (title, LATITUDE, LONGITUDE)
    ]


@pytest.mark.fs("F_Event_8", "F_Event_9", "F_Event_10", "F_Event_12", "F_Event_13")
async def test_owner_edits_real_form_and_participation_is_retained(app, browsers):
    seeded = await app.seed(
        users={name: {} for name in ("owner", "joined", "invited")},
        events={
            "Встреча": {
                "author": "owner",
                "participants": {"joined": "JOINED", "invited": "INVITED"},
            }
        },
    )
    event = seeded["events"]["Встреча"]["id"]
    page = await browsers.actor("owner")
    await page.goto(f"/menu/event/{event}")
    await page.get_by_role("link", name="Редактировать", exact=True).click()
    title = "Изменённая встреча"
    form = await fill_event(
        page,
        title,
        address=OTHER_ADDRESS,
        category="Спорт",
        event_format="Закрытое",
        days=4,
    )
    await expect(form.get_by_label("Организатор", exact=True)).to_have_count(0)
    await expect(form.get_by_label("Участники", exact=True)).to_have_count(0)
    await expect(page.get_by_role("status")).to_contain_text("Адрес найден")
    await attach_cover(form)
    await form.get_by_role("button", name="Сохранить", exact=True).click()
    await expect(form.locator("input[name=version]")).to_have_value("2")
    await page.goto(f"/menu/event/{event}")
    await expect(page.get_by_role("heading", name=title)).to_be_visible()
    await expect(page.get_by_text("Закрытое", exact=True)).to_be_visible()
    await expect(page.get_by_text("Спорт", exact=True)).to_be_visible()
    await expect(page.get_by_text(OTHER_ADDRESS, exact=True)).to_be_visible()
    await expect(page.get_by_role("heading", name="Участники · 2")).to_be_visible()
    await page.get_by_role("link", name="Редактировать", exact=True).click()
    await page.get_by_label(re.compile(r"^Формат:?$")).select_option(label="Открытое")
    await page.get_by_role("button", name="Сохранить", exact=True).click()
    await expect(form.locator("input[name=version]")).to_have_value("3")
    await page.goto(f"/menu/event/{event}")
    await expect(page.get_by_text("Открытое", exact=True)).to_be_visible()
    assert await app.rows(
        "SELECT status FROM fine_eventparticipation WHERE event_id=%s ORDER BY status",
        event,
    ) == [
        ("INVITED",),
        ("JOINED",),
        ("ORGANIZER",),
    ]


@pytest.mark.fs("F_Event_11")
async def test_started_event_has_no_edit_action(app, browsers):
    starts = datetime.now(ZoneInfo("Europe/Moscow")) - timedelta(minutes=5)
    seeded = await app.seed(
        users={"owner": {}},
        events={"Встреча": {"author": "owner", "starts_at": starts.isoformat()}},
    )
    event = seeded["events"]["Встреча"]["id"]
    page = await browsers.actor("owner")
    await page.goto(f"/menu/event/{event}")
    await expect(
        page.get_by_text("После начала редактирование недоступно.")
    ).to_be_visible()
    await expect(
        page.get_by_role("link", name="Редактировать", exact=True)
    ).to_have_count(0)
