"""Test the real file widget without uploading files or changing any DB rows."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fine_project.settings')
import django
django.setup()

from fine.widgets import ClearableImageInput
from playwright.sync_api import sync_playwright


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True)
    page = browser.new_page()
    page.goto('http://localhost:8000/registration/', wait_until='domcontentloaded')
    for width in [360, 1280]:
        page.set_viewport_size({'width': width, 'height': 900})
        for name in ['avatar', 'cover']:
            html = ClearableImageInput().render(name, SimpleNamespace(url='/media/example.png'), attrs={'id': 'id_' + name, 'class': 'form-control'})
            page.locator('form.app-form').evaluate('(form, html) => form.innerHTML = html', html)
            button = page.get_by_role('button', name='Очистить', exact=True)
            button.click()
            assert page.locator('[data-file-clear-checkbox]').is_checked()
            assert page.get_by_role('button', name='Отменить очистку', exact=True).get_attribute('aria-pressed') == 'true'
            page.get_by_role('button', name='Отменить очистку', exact=True).click()
            assert not page.locator('[data-file-clear-checkbox]').is_checked()
            button.click()
            page.locator('input[type=file]').set_input_files({'name': 'new.png', 'mimeType': 'image/png', 'buffer': b'test widget only'})
            assert not page.locator('[data-file-clear-checkbox]').is_checked()
            button.click()
            assert page.locator('input[type=file]').evaluate('input => input.files.length') == 0
            assert page.locator('[data-file-clear-checkbox]').is_checked()
            assert not page.evaluate('document.documentElement.scrollWidth > innerWidth')
            print(f'{width}px {name}: clear, undo and replacement OK; no submission', flush=True)
    browser.close()
