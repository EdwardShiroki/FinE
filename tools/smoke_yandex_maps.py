"""Real SDK 2.1 + forward/reverse geocoding test in an isolated headless browser.

Requires Playwright and its Chromium. Does not create users or modify the database.
Run against the running application: python tools/smoke_yandex_maps.py
"""
import argparse
import json
import re
import sys
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def redact(text):
    text = re.sub(r"(?i)apikey=[^&\s\"']+", "apikey=<redacted>", str(text))
    return re.sub(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", "<key>", text)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base-url', default='http://localhost:8000')
    parser.add_argument('--screenshot')
    args = parser.parse_args()
    requests = []
    failed_requests = []
    errors = []
    result = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        print('Browser started', file=sys.stderr, flush=True)
        page = browser.new_page(viewport={'width': 1200, 'height': 900})

        def record(response):
            url = urlsplit(response.url)
            if url.hostname in {'api-maps.yandex.ru', 'geocode-maps.yandex.ru'}:
                requests.append({'host': url.hostname, 'path': url.path,
                                 'status': response.status,
                                 'referer': response.request.headers.get('referer')})
                print(f'{url.hostname}{url.path}: HTTP {response.status}', file=sys.stderr, flush=True)

        page.on('response', record)
        def record_failed(request):
            failed_requests.append({'host': urlsplit(request.url).hostname,
                                    'path': urlsplit(request.url).path, 'error': request.failure})

        page.on('requestfailed', record_failed)
        page.on('pageerror', lambda error: errors.append(redact(error.message)))
        try:
            response = page.goto(args.base_url.rstrip('/') + '/menu/?map-smoke=2.1', wait_until='domcontentloaded')
            assert response.status == 200, f'Page returned {response.status}'
            print('Application page loaded', file=sys.stderr, flush=True)
            assert response.headers.get('referrer-policy') == 'strict-origin-when-cross-origin'
            page.wait_for_function('window.FineMaps', timeout=15000)
            page.evaluate("""async () => {
                const section = document.createElement('section');
                section.style.cssText = 'position:fixed;left:16px;top:16px;z-index:999999;padding:16px;background:white';
                section.innerHTML = `<form id="smoke-form">
                    <input id="smoke-lat" type="hidden"><input id="smoke-lon" type="hidden">
                    <input id="smoke-address"><button type="button" id="smoke-search">Найти</button>
                    <button type="button" id="smoke-locate">Местоположение</button>
                    <p id="smoke-status"></p><div id="smoke-map" style="height:350px;width:700px"></div>
                </form>`;
                document.body.appendChild(section);
                const mounted = FineMaps.mountPicker({map:'smoke-map',lat:'smoke-lat',lon:'smoke-lon',
                    address:'smoke-address',form:'smoke-form',search:'smoke-search',
                    locate:'smoke-locate',status:'smoke-status'});
                await Promise.race([mounted, new Promise((_, reject) =>
                    setTimeout(() => reject(new Error('SDK readiness test deadline exceeded')), 45000))]);
            }""")
            assert page.evaluate('Boolean(window.ymaps?.Map)'), 'SDK script failed to load'
            result['sdk'] = page.evaluate('({version: ymaps.meta.version, mapAvailable: Boolean(ymaps.Map)})')
            assert result['sdk']['version'].startswith('2.1'), 'Unexpected SDK version'
            assert page.locator('#smoke-search').is_enabled(), 'Map initialization failed'
            print('SDK and map ready; searching address', file=sys.stderr, flush=True)
            page.locator('#smoke-address').fill('Москва, Тверская улица, 1')
            page.locator('#smoke-search').click()
            page.wait_for_function("document.getElementById('smoke-status').textContent.includes('Адрес найден')", timeout=45000)
            result['forward'] = page.evaluate("""() => ({
                latitude:Number(document.getElementById('smoke-lat').value),
                longitude:Number(document.getElementById('smoke-lon').value),
                address:document.getElementById('smoke-address').value
            })""")
            assert 54 < result['forward']['latitude'] < 57, 'Latitude/longitude mismatch'
            assert 36 < result['forward']['longitude'] < 39, 'Latitude/longitude mismatch'
            print('Forward geocoding passed; requesting reverse geocoding', file=sys.stderr, flush=True)
            result['reverse'] = page.evaluate("""async coords => {
                const response = await Promise.race([FineMaps.geocode(coords), new Promise((_, reject) =>
                    setTimeout(() => reject(new Error('Reverse geocoding test deadline exceeded')), 45000))]);
                return response.label;
            }""", [result['forward']['longitude'], result['forward']['latitude']])
            assert result['reverse'], 'Reverse geocoding returned no address'
            print('Reverse geocoding passed', file=sys.stderr, flush=True)
            if args.screenshot:
                page.locator('#smoke-form').screenshot(path=args.screenshot)
            result['passed'] = True
        except Exception as error:
            result['passed'] = False
            result['error'] = redact(error)
            if page.locator('#smoke-status').count():
                result['status'] = page.locator('#smoke-status').text_content()
        finally:
            result['requests'] = requests
            result['failed_requests'] = failed_requests
            result['page_errors'] = errors
            print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
            page.remove_listener('response', record)
            page.remove_listener('requestfailed', record_failed)
            page.close()
            browser.close()
    if not result['passed'] or errors:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
