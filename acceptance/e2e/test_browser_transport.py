import pytest
from playwright.async_api import expect

from acceptance.scenarios import image

pytestmark = [pytest.mark.e2e, pytest.mark.infra]


async def test_https_form_session_upload_redirect_and_static(app, browsers):
    ids = await app.seed(users={"owner": {}})
    page = await browsers.actor("owner")
    cookie_jar = {cookie["name"]: cookie for cookie in await page.context.cookies()}
    assert cookie_jar["sessionid"]["secure"] and cookie_jar["sessionid"]["httpOnly"]
    await page.goto("/profile/edit/about")
    await page.locator("input[type=file]").set_input_files(
        {
            "name": "avatar.png",
            "mimeType": "image/png",
            "buffer": image(),
        }
    )
    await page.get_by_role("button", name="Сохранить", exact=True).click()
    await expect(page).to_have_url(f"{browsers.origin}/profile/{ids['users']['owner']}")
    avatar = page.locator("img[src*='/media/']").first
    await expect(avatar).to_be_visible()
    src = await avatar.get_attribute("src")
    assert (
        await page.evaluate(
            "async url => (await fetch(url)).headers.get('content-type')", src
        )
        == "image/png"
    )
    assert await page.evaluate(
        "async () => (await fetch('/fine/static/css/base.css')).ok"
    )

    # Authenticated session plus a same-origin form is permitted. A tokenless
    # POST on the same origin is rejected by Django CSRF middleware.
    assert (
        await page.evaluate(
            "async () => (await fetch('/api/auth/logout', {method: 'POST'})).status"
        )
        == 403
    )
