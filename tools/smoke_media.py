"""Read-only responsive checks for app media, excluding third-party map tiles."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright


def check(page, label):
    result = page.evaluate('''() => ({
        overflow: document.documentElement.scrollWidth > innerWidth,
        avatars: [...document.querySelectorAll('.app-avatar')].filter(e => e.getClientRects().length).map(e => {
            const r = e.getBoundingClientRect();
            return {width:r.width, height:r.height, profile:e.classList.contains('app-avatar--profile')};
        }),
        covers: [...document.querySelectorAll('.app-cover')].filter(e => e.getClientRects().length).map(e => e.getBoundingClientRect().height),
        icon: document.querySelector('.theme-change-button > svg').getBoundingClientRect().width
    })''')
    assert not result['overflow'], (label, result)
    assert result['icon'] <= 24, (label, result)
    for avatar in result['avatars']:
        limit = 144 if avatar['profile'] else 80
        assert 0 < avatar['width'] <= limit and 0 < avatar['height'] <= limit, (label, avatar)
        assert abs(avatar['width'] - avatar['height']) < 1, (label, avatar)
    assert all(0 < height <= 240 for height in result['covers']), (label, result)
    print(json.dumps({'page': label, 'passed': True, **result}), flush=True)


def main():
    Path('backups').mkdir(exist_ok=True)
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
            for path in ['/friends/', '/search_friends/', '/profile/2', '/profile/edit/about',
                         '/groups/group/2/', '/groups/group/add_to_group/2',
                         '/groups/group/remove_from_the_group/2', '/menu/event/3', '/feed/', '/menu/']:
                response = page.goto('http://localhost:8000' + path, wait_until='domcontentloaded')
                assert response.status == 200, (path, response.status)
                check(page, f'{width}px {path}')
                if path == '/friends/':
                    page.screenshot(path=f'backups/friends-{width}.png', full_page=True, animations='disabled')
                    # Also test an oversized uploaded image without changing any stored user data.
                    page.evaluate('''() => {
                        const c = document.createElement('canvas'); c.width=2000; c.height=1800;
                        c.getContext('2d').fillRect(0,0,2000,1800);
                        const image = document.querySelector('.app-avatar');
                        if (image) image.src = c.toDataURL();
                    }''')
                    check(page, f'{width}px oversized uploaded avatar')
                if path == '/groups/group/2/':
                    page.locator('[data-bs-target="#ModalScrollable"]').click()
                    page.wait_for_function('!bootstrap.Modal.getInstance(document.getElementById("ModalScrollable"))._isTransitioning')
                    check(page, f'{width}px group members dialog')
                    assert page.locator('.modal-backdrop').count() == 0
                    page.locator('#ModalScrollable .btn-close').click()
        browser.close()


if __name__ == '__main__':
    main()
