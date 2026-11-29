"""Read-only browser QA of the moderator cabinet; does not submit decisions."""
from pathlib import Path
from playwright.sync_api import sync_playwright


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True)
    page = browser.new_page(reduced_motion='reduce')
    page.goto('http://localhost:8000/login/', wait_until='domcontentloaded')
    page.locator('[name=username]').fill('demo_moderator')
    page.locator('[name=password]').fill('DemoMod2026!')
    page.locator('button[type=submit]').click()
    page.wait_for_url(lambda url: '/login/' not in url)
    Path('backups').mkdir(exist_ok=True)
    for width in [360, 1280]:
        page.set_viewport_size({'width': width, 'height': 900})
        response = page.goto('http://localhost:8000/moderation/', wait_until='domcontentloaded')
        assert response.status == 200
        assert page.get_by_role('link', name='Модерация', exact=True).get_attribute('href') == '/moderation/'
        assert page.locator('.moderation-card').count() > 0
        assert not page.evaluate('document.documentElement.scrollWidth > innerWidth')
        page.screenshot(path=f'backups/moderation-list-{width}.png', animations='disabled')
        page.get_by_role('link', name='Открыть жалобу', exact=True).first.click()
        page.locator('#moderation-decision-form').wait_for()
        assert page.locator('[name=comment]').get_attribute('maxlength') == '500'
        assert page.locator('[name=action] option[value=reject]').count() == 1
        assert page.locator('[name=confirmed]').bounding_box()['width'] <= 20
        page.get_by_role('button', name='Применить решение').click(trial=True)
        assert not page.evaluate('document.documentElement.scrollWidth > innerWidth')
        page.screenshot(path=f'backups/moderation-report-{width}.png', full_page=True, animations='disabled')
        for path in ['/moderation/?status=', '/moderation/?status=REJECTED', '/moderation/?status=RESOLVED', '/moderation/users/']:
            response = page.goto('http://localhost:8000' + path, wait_until='domcontentloaded')
            assert response.status == 200, (path, response.status)
            assert not page.evaluate('document.documentElement.scrollWidth > innerWidth'), path
        print(f'{width}px: menu, queue, report, controls, filters and blocked users OK; no destructive actions', flush=True)
    browser.close()
