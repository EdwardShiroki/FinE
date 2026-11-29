"""Check group dialogs without submitting any destructive action."""
import argparse
from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--group-id', type=int, required=True)
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={'width': 1280, 'height': 900})
        page.goto('http://localhost:8000/login/', wait_until='domcontentloaded')
        page.locator('[name=username]').fill('demo_user_0001')
        page.locator('[name=password]').fill('demo-pass-123')
        page.locator('button[type=submit]').click()
        page.wait_for_url(lambda url: '/login/' not in url)
        for width in [360, 1280]:
            page.set_viewport_size({'width': width, 'height': 900})
            page.goto(f'http://localhost:8000/groups/group/{args.group_id}/', wait_until='domcontentloaded')
            page.wait_for_function('Boolean(window.bootstrap)')
            for modal_id in ['ModalScrollable', 'Modal']:
                for _ in range(2):
                    page.locator(f'[data-bs-target="#{modal_id}"]').click()
                    dialog = page.locator(f'#{modal_id}')
                    dialog.wait_for(state='visible')
                    page.wait_for_function('id => !bootstrap.Modal.getInstance(document.getElementById(id))._isTransitioning', arg=modal_id)
                    assert page.locator('.modal-backdrop').count() == 0
                    if modal_id == 'ModalScrollable':
                        dialog.get_by_role('link', name='Профиль', exact=True).first.click(trial=True)
                    dialog.locator('.btn-close').click()
                    dialog.wait_for(state='hidden')
                    assert page.locator('.modal-backdrop').count() == 0
            print(f'{width}px: both dialogs open/close and links clickable; no backdrop', flush=True)
        browser.close()


if __name__ == '__main__':
    main()
