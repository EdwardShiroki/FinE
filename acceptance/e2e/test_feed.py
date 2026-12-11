import re
from datetime import UTC, datetime, timedelta

import pytest
from playwright.async_api import expect

from acceptance.geocoder import ADDRESS, LATITUDE, LONGITUDE

pytestmark = pytest.mark.e2e


async def search_address(page, address=ADDRESS):
    await page.get_by_label("Адрес точки поиска").fill(address)
    await page.get_by_role("button", name="Найти адрес").click()


async def apply(page):
    await page.get_by_role("button", name="Показать", exact=True).click()


@pytest.mark.fs("F_Feed_1", "F_Feed_2", "F_Feed_5")
async def test_new_user_uses_browser_location(app, browsers):
    await app.seed(
        users={"owner": {}}, events={"Встреча в центре": {"author": "owner"}}
    )
    page = await browsers.actor(
        "owner",
        geolocation={"latitude": LATITUDE, "longitude": LONGITUDE},
        permissions=["geolocation"],
    )
    await page.goto("/feed/")
    await expect(page.get_by_role("alert")).to_contain_text("Выберите точку поиска")
    await expect(page.get_by_role("article")).to_have_count(0)
    await page.get_by_role("button", name="Моё местоположение").click()
    await expect(page.get_by_role("status")).to_contain_text(ADDRESS)
    await apply(page)
    await expect(page.get_by_role("heading", name="Встреча в центре")).to_be_visible()
    await expect(page.get_by_label("Адрес точки поиска")).to_have_value(ADDRESS)
    assert await app.rows(
        "SELECT search_latitude, search_longitude FROM fine_usersettings"
    ) == [(LATITUDE, LONGITUDE)]


@pytest.mark.fs("F_Feed_3", "F_Feed_4")
@pytest.mark.parametrize(
    "error", ["Сервис недоступен", "Неизвестный адрес", "Санкт-Петербург"]
)
async def test_manual_point_survives_failed_geocoding_and_can_be_reselected(
    app, browsers, error
):
    await app.seed(users={"owner": {}})
    page = await browsers.actor("owner")
    await page.goto("/feed/")
    await search_address(page)
    await expect(page.get_by_role("status")).to_contain_text("Адрес найден")
    await apply(page)
    await search_address(page, error)
    await expect(page.get_by_role("status")).to_have_attribute("data-error", "true")
    await page.goto("/feed/")
    await expect(page.get_by_label("Адрес точки поиска")).to_have_value(ADDRESS)
    assert await app.rows(
        "SELECT search_latitude, search_longitude FROM fine_usersettings"
    ) == [(LATITUDE, LONGITUDE)]
    await page.get_by_role("button", name="Выбрать точку на карте").click()
    await expect(page.get_by_role("status")).to_contain_text("Малая Морская улица, 8")
    await apply(page)
    assert await app.rows(
        "SELECT search_latitude, search_longitude FROM fine_usersettings"
    ) == [(59.942, 30.28)]


@pytest.mark.fs("F_Feed_6", "F_Feed_7", "F_Feed_8", "F_Feed_20")
async def test_cards_and_empty_state_follow_radius(app, browsers):
    now = datetime.now(UTC)
    await app.seed(
        users={"owner": {}},
        events={
            "Центр города": {"author": "owner"},
            "Чуть дальше": {"author": "owner", "latitude": 59.956},
            "Старый концерт": {
                "author": "owner",
                "starts_at": (now - timedelta(days=3)).isoformat(),
            },
            "Удалённый концерт": {"author": "owner", "deleted": True},
        },
    )
    page = await browsers.actor("owner")
    await page.goto("/feed/")
    await expect(page.get_by_label("Радиус, км")).to_have_value("10")
    await search_address(page)
    await expect(page.get_by_role("status")).to_contain_text("Адрес найден")
    await apply(page)
    await expect(page.get_by_role("article").get_by_role("heading")).to_have_text(
        ["Центр города", "Чуть дальше"]
    )
    radius = page.get_by_label("Радиус, км")
    await radius.fill("1")
    await apply(page)
    card = page.get_by_role("article")
    await expect(card).to_have_count(1)
    await expect(card.get_by_role("heading")).to_have_text("Центр города")
    await expect(card.get_by_role("img")).to_be_visible()
    await expect(card).to_contain_text(
        re.compile(r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}.*км.*участников: 1")
    )
    await expect(card).to_contain_text("Музыка · Открытое")
    await expect(card).to_contain_text(ADDRESS)
    await expect(card.get_by_role("link", name="Owner")).to_be_visible()
    await page.get_by_label("Категория").select_option(label="Игры")
    await apply(page)
    await expect(page.get_by_text("Мероприятия не найдены", exact=True)).to_be_visible()


@pytest.mark.fs(
    "F_Feed_9",
    "F_Feed_10",
    "F_Feed_11",
    "F_Feed_12",
    "F_Feed_13",
    "F_Feed_14",
    "F_Feed_15",
    "F_Feed_17",
    "F_Feed_18",
    "F_Feed_19",
)
async def test_filter_and_sort_controls_reorder_only_the_selected_feed(app, browsers):
    early = datetime.now(UTC).replace(hour=10, minute=0) + timedelta(days=1)
    late = early + timedelta(days=1)
    outside = late + timedelta(days=1)
    await app.seed(
        users={"owner": {}, "friend": {}},
        events={
            "Альфа": {
                "author": "owner",
                "starts_at": early.isoformat(),
                "latitude": 59.947,
                "participants": {"friend": "JOINED"},
            },
            "Бета": {"author": "owner", "starts_at": late.isoformat()},
            "Другая категория": {
                "author": "owner",
                "starts_at": early.isoformat(),
                "entertainment_type": 0,
            },
            "Другой формат": {
                "author": "owner",
                "starts_at": late.isoformat(),
                "type": 0,
            },
            "Другой день": {"author": "owner", "starts_at": outside.isoformat()},
        },
    )
    page = await browsers.actor("owner")
    await page.goto("/feed/")
    await search_address(page)
    await expect(page.get_by_role("status")).to_contain_text("Адрес найден")
    await apply(page)
    cards = page.get_by_role("article").get_by_role("heading")
    await expect(cards).to_have_text(
        ["Альфа", "Другая категория", "Бета", "Другой формат", "Другой день"]
    )
    await page.get_by_label("С даты").fill(early.date().isoformat())
    await page.get_by_label("По дату").fill(late.date().isoformat())
    await apply(page)
    await expect(cards).to_have_text(
        ["Альфа", "Другая категория", "Бета", "Другой формат"]
    )
    await page.get_by_label("Категория").select_option(label="Музыка")
    await apply(page)
    await expect(cards).to_have_text(["Альфа", "Бета", "Другой формат"])
    await page.get_by_label("Формат").select_option(label="Открытое")
    sort = page.get_by_label("Сортировка")
    await sort.select_option(label="По расстоянию")
    await apply(page)
    await expect(cards).to_have_text(["Бета", "Альфа"])
    await sort.select_option("participants")
    await apply(page)
    await expect(cards).to_have_text(["Альфа", "Бета"])
    await expect(page.get_by_role("article").filter(has_text="Альфа")).to_contain_text(
        "участников: 2"
    )
    await sort.select_option(label="По дате")
    await apply(page)
    await expect(cards).to_have_text(["Альфа", "Бета"])


@pytest.mark.fs("F_Feed_4")
async def test_feed_recovers_from_sdk_load_failure_without_losing_saved_point(
    app, browsers
):
    await app.seed(
        users={"owner": {}}, events={"Встреча в центре": {"author": "owner"}}
    )
    page = await browsers.actor("owner")
    await page.goto("/feed/")
    await search_address(page)
    await expect(page.get_by_role("status")).to_contain_text("Адрес найден")
    await apply(page)
    sdk = "**/2.1/**"

    async def unavailable(route):
        await route.abort()

    await page.route(sdk, unavailable)
    await page.reload()
    await expect(page.get_by_role("status")).to_contain_text("Карта не загрузилась")
    await expect(page.get_by_role("heading", name="Встреча в центре")).to_be_visible()
    assert await app.rows(
        "SELECT search_latitude, search_longitude FROM fine_usersettings"
    ) == [(LATITUDE, LONGITUDE)]
    await page.unroute(sdk, unavailable)
    await page.reload()
    await page.get_by_role("button", name="Выбрать точку на карте").click()
    await expect(page.get_by_role("status")).to_contain_text("Малая Морская улица, 8")
    await apply(page)
    assert await app.rows(
        "SELECT search_latitude, search_longitude FROM fine_usersettings"
    ) == [(59.942, 30.28)]


@pytest.mark.fs("F_Feed_12")
async def test_sort_control_displays_the_three_specified_labels(app, browsers):
    await app.seed(users={"owner": {}})
    page = await browsers.actor("owner")
    await page.goto("/feed/")
    sort = page.get_by_label("Сортировка")
    await expect(sort.get_by_role("option")).to_have_text(
        ["По дате", "По расстоянию", "По количеству участников"]
    )


@pytest.mark.fs("F_Feed_4")
async def test_unavailable_browser_position_leaves_manual_search_usable(app, browsers):
    await app.seed(
        users={"owner": {}}, events={"Встреча в центре": {"author": "owner"}}
    )
    page = await browsers.actor("owner", permissions=["geolocation"])
    await page.context.set_geolocation(None)
    await page.goto("/feed/")
    await page.get_by_role("button", name="Моё местоположение").click()
    await expect(page.get_by_role("status")).to_contain_text("Геолокация недоступна")
    await expect(page.get_by_role("article")).to_have_count(0)
    await search_address(page)
    await expect(page.get_by_role("status")).to_contain_text("Адрес найден")
    await apply(page)
    await expect(page.get_by_role("heading", name="Встреча в центре")).to_be_visible()
