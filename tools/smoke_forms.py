"""Read-only browser checks of creation-form help and layout on the running app."""
import json
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    results = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(reduced_motion='reduce')
        page.goto('http://localhost:8000/login/', wait_until='domcontentloaded')
        page.locator('[name=username]').fill('demo_user_0001')
        page.locator('[name=password]').fill('demo-pass-123')
        page.locator('button[type=submit]').click()
        page.wait_for_url(lambda url: '/login/' not in url)
        for width in [360, 1280]:
            page.set_viewport_size({'width': width, 'height': 900})
            for path in ['/menu/event/create/', '/groups/create_group/',
                         '/reports/my_reports/create/report', '/profile/edit/about']:
                response = page.goto('http://localhost:8000' + path, wait_until='domcontentloaded')
                print(f'Checking {width}px {path}', flush=True)
                assert response.status == 200, (path, response.status)
                assert page.locator('form.app-form').count() == 1, path
                check = page.evaluate('''() => ({
                    overflow: document.documentElement.scrollWidth > innerWidth,
                    missingHelp: [...document.querySelectorAll('.app-field')].filter(
                        row => !row.querySelector('.form-text')?.textContent.trim()).length,
                    footer: document.body.textContent.includes('ШП,')
                })''')
                assert page.locator('.theme-change-button').bounding_box()['width'] <= 64
                assert not check['overflow'], (width, path, check)
                assert check['missingHelp'] == 0, (width, path, check)
                assert not check['footer'], check
                results.append({'width': width, 'path': path, **check})
                if width == 360 and path == '/menu/event/create/':
                    Path('backups').mkdir(exist_ok=True)
                    page.screenshot(path='backups/event-form-mobile.png', full_page=True, animations='disabled')
        # Registration is checked as a guest, without creating an account.
        guest = browser.new_context(viewport={'width': 360, 'height': 900})
        registration = guest.new_page()
        response = registration.goto('http://localhost:8000/registration/', wait_until='domcontentloaded')
        assert response.status == 200
        assert registration.locator('.app-field .form-text').count() == 5
        assert not registration.evaluate('document.documentElement.scrollWidth > innerWidth')
        registration.screenshot(path='backups/registration-mobile.png', full_page=True, animations='disabled')
        print(json.dumps({'passed': True, 'checks': results, 'registration': True}), flush=True)
        guest.close()
        browser.close()


if __name__ == '__main__':
    main()
