import contextlib
import json

import pytest
from playwright.async_api import Error, async_playwright, expect

from acceptance.app import PASSWORD
from acceptance.browser import browser_origin
from acceptance.browser_install import browser_env
from acceptance.traceability import InfrastructureError


class Browsers:
    def __init__(self, browser, origin, proxy):
        self.browser = browser
        self.origin = origin
        self.proxy = proxy
        self.contexts = []
        self.evidence = []

    async def new(self, role="guest", **options):
        context = await self.browser.new_context(
            base_url=self.origin,
            proxy={"server": self.proxy, "bypass": "127.0.0.1"},
            locale="ru-RU",
            timezone_id="Europe/Moscow",
            service_workers="block",
            **options,
        )
        self.contexts.append((role, context))
        await context.tracing.start(screenshots=True, snapshots=True, sources=True)
        page = await context.new_page()
        page.set_default_timeout(8000)
        page.on(
            "console",
            lambda message: self.evidence.append(
                (role, "console", message.type, message.text)
            ),
        )
        page.on(
            "pageerror",
            lambda error: self.evidence.append((role, "pageerror", str(error))),
        )
        page.on(
            "requestfailed",
            lambda req: self.evidence.append(
                (role, "requestfailed", req.method, req.url, req.failure)
            ),
        )
        page.on(
            "response",
            lambda res: (
                self.evidence.append((role, "http_error", res.status, res.url))
                if res.status >= 400
                else None
            ),
        )
        return page

    async def actor(self, username, **options):
        page = await self.new(username, **options)
        await page.goto("/login/")
        await sign_in(page, username)
        await expect(
            page.get_by_role("heading", name="Вход", exact=True)
        ).to_have_count(0)
        return page


async def sign_in(page, username, password=PASSWORD):
    form = page.locator("form").filter(
        has=page.get_by_role("button", name="Войти", exact=True)
    )
    await form.get_by_label("Имя пользователя").fill(username)
    await form.get_by_label("Пароль", exact=True).fill(password)
    await form.get_by_role("button", name="Войти", exact=True).click()


@pytest.fixture
async def browsers(app, tmp_path, request):
    async with (
        browser_origin(app, tmp_path) as (origin, proxy, spki),
        async_playwright() as pw,
    ):
        try:
            browser = await pw.chromium.launch(
                env=browser_env(),
                args=[f"--ignore-certificate-errors-spki-list={spki}"],
            )
        except Error as exc:
            raise InfrastructureError(f"Chromium launch failed: {exc}") from exc
        async with browser:
            resources = Browsers(browser, origin, proxy)
            yield resources
            report = getattr(request.node, "fine_call", None)
            failed = report is None or report.failed
            for index, (role, context) in enumerate(resources.contexts):
                try:
                    if failed:
                        for num, page in enumerate(context.pages):
                            with contextlib.suppress(Error):
                                await page.screenshot(
                                    path=app.artifacts / f"{index}-{role}-{num}.png",
                                    timeout=2500,
                                )
                        await context.tracing.stop(
                            path=app.artifacts / f"{index}-{role}-trace.zip"
                        )
                    else:
                        await context.tracing.stop()
                except Error as exc:
                    resources.evidence.append((role, "trace_error", str(exc)))
                finally:
                    with contextlib.suppress(Error):
                        await context.close()
            (app.artifacts / "browser.json").write_text(
                json.dumps(resources.evidence, ensure_ascii=False, indent=2) + "\n"
            )
