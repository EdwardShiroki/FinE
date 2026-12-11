import re

import pytest
from playwright.async_api import expect

from acceptance.app import PASSWORD
from acceptance.e2e.conftest import sign_in
from acceptance.scenarios import image

pytestmark = pytest.mark.e2e
FIELDS = {
    "Имя пользователя": "guest-user",
    "Отображаемое имя": "Имя Гостя",
    "E-mail": "guest@example.test",
    "Пароль": PASSWORD,
    "Подтверждение пароля": PASSWORD,
}


async def fill_registration(page, **overrides):
    form = page.locator("form").filter(
        has=page.get_by_role("button", name="Зарегистрироваться", exact=True)
    )
    for label, value in (FIELDS | overrides).items():
        await form.get_by_label(re.compile(rf"^{re.escape(label)}:?$")).fill(value)
    return form


@pytest.mark.fs(
    "F_Auth_1", "F_Auth_2", "F_Auth_3", "F_Auth_6", "F_Auth_7", "F_Auth_8", "F_Auth_10"
)
async def test_guest_corrects_registration_then_signs_in_and_out(app, browsers):
    page = await browsers.new()
    await page.goto("/")
    await page.get_by_role("link", name=re.compile("Регистрац|Зарегистр")).first.click()
    await expect(page.get_by_role("heading", name="Создание аккаунта")).to_be_visible()
    form = await fill_registration(page, **{"Подтверждение пароля": "Different$4Pass"})
    await form.get_by_role("button", name="Зарегистрироваться").click()
    await expect(form.locator(".invalid-feedback").first).to_contain_text(
        re.compile("совпад")
    )
    assert await app.rows("SELECT count(*) FROM fine_user") == [(0,)]

    await fill_registration(page)
    await form.get_by_role("button", name="Зарегистрироваться").click()
    await expect(page.get_by_role("heading", name="Вход", exact=True)).to_be_visible()
    await sign_in(page, "guest-user")
    await page.get_by_role("link", name=re.compile("Лента")).first.click()
    await expect(page.get_by_role("heading", name="Мероприятия рядом")).to_be_visible()
    await page.get_by_role("link", name="Выйти", exact=True).click()
    await page.goto("/feed/")
    await expect(page.get_by_role("heading", name="Вход", exact=True)).to_be_visible()


@pytest.mark.parametrize(
    ("blocked", "password", "message"),
    [
        pytest.param(
            False,
            "Wrong$1Pass",
            "Неверное имя пользователя или пароль",
            id="bad-password",
            marks=pytest.mark.fs("F_Auth_9"),
        ),
        pytest.param(
            True,
            PASSWORD,
            "Учётная запись заблокирована",
            id="blocked",
            marks=pytest.mark.fs("F_Auth_12"),
        ),
    ],
)
async def test_login_shows_failure_without_granting_session(
    app, browsers, blocked, password, message
):
    await app.seed(users={"owner": {"is_blocked": blocked}})
    page = await browsers.new()
    await page.goto("/login/")
    await sign_in(page, "owner", password)
    await expect(page.get_by_text(message, exact=True)).to_be_visible()
    assert not any(
        cookie["name"] == "sessionid" for cookie in await page.context.cookies()
    )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        pytest.param(
            "Имя пользователя",
            "GUEST-USER",
            "занято",
            id="duplicate-username",
            marks=pytest.mark.fs("F_Auth_4"),
        ),
        pytest.param(
            "E-mail",
            "GUEST@EXAMPLE.TEST",
            "используется",
            id="duplicate-email",
            marks=pytest.mark.fs("F_Auth_5"),
        ),
    ],
)
async def test_duplicate_registration_shows_field_error(
    app, browsers, field, value, message
):
    await app.seed(users={"guest-user": {"email": "guest@example.test"}})
    page = await browsers.new()
    await page.goto("/registration/")
    values = {
        "Имя пользователя": "another",
        "E-mail": "another@example.test",
        field: value,
    }
    form = await fill_registration(page, **values)
    await form.get_by_role("button", name="Зарегистрироваться").click()
    await expect(form.locator(".invalid-feedback").first).to_contain_text(message)
    assert await app.rows("SELECT count(*) FROM fine_user") == [(1,)]


@pytest.mark.fs(
    "F_Profile_1", "F_Profile_2", "F_Profile_3", "F_Profile_4", "F_Profile_5"
)
async def test_owner_views_profile_and_edits_name_and_avatar(app, browsers):
    ids = await app.seed(
        users={"owner": {}, "friend": {}},
        events={
            "Моё мероприятие": {"author": "owner"},
            "Чужое мероприятие": {
                "author": "friend",
                "participants": {"owner": "JOINED"},
            },
        },
    )
    page = await browsers.actor("owner")
    await page.goto(f"/profile/{ids['users']['owner']}")
    await expect(page.get_by_role("heading", name="Owner", exact=True)).to_be_visible()
    await expect(page.get_by_text("owner@example.test")).to_be_visible()
    await expect(
        page.locator(".profile-info-box").get_by_text("@owner", exact=True)
    ).to_be_visible()
    avatar = page.get_by_role("img", name="Аватар пользователя")
    await expect(avatar).to_have_attribute("src", re.compile("default_avatar"))
    await expect(page.get_by_role("heading", name="Участвовал в:")).to_be_visible()
    await expect(page.get_by_role("heading", name="Организовал:")).to_be_visible()
    await expect(page.get_by_role("heading", name="Моё мероприятие")).to_be_visible()
    await expect(page.get_by_role("heading", name="Чужое мероприятие")).to_be_visible()

    await page.get_by_role("link", name="Редактировать профиль").click()
    await page.get_by_label("Отображаемое имя").fill("Новое Имя")
    await page.locator("input[type=file]").set_input_files(
        {
            "name": "new.png",
            "mimeType": "image/png",
            "buffer": image(),
        }
    )
    await page.get_by_role("button", name="Сохранить", exact=True).click()
    await expect(
        page.get_by_role("heading", name="Новое Имя", exact=True).and_(
            page.locator("h1")
        )
    ).to_be_visible()
    await expect(avatar).to_have_attribute("src", re.compile("/media/"))
