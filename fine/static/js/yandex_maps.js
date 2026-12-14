(function () {
    'use strict';
    // Public client helpers use [longitude, latitude]; SDK 2.1 uses [latitude, longitude].
    const defaultCenter = [37.622093, 55.753994];
    const swap = coords => [coords[1], coords[0]];
    let apiPromise;
    const currentApi = () => typeof ymaps !== 'undefined' ? ymaps : window.ymaps;
    function loadApi() {
        if (!apiPromise) {
            apiPromise = (async () => {
                if (!currentApi()) {
                    const url = document.getElementById('yandex-maps-api')?.dataset.apiUrl;
                    if (!url) throw new Error('map-config');
                    await new Promise((resolve, reject) => {
                        const script = document.createElement('script');
                        script.src = url;
                        script.async = true;
                        script.referrerPolicy = 'origin';
                        script.onload = resolve;
                        script.onerror = () => { script.remove(); reject(new Error('map-loader')); };
                        document.head.appendChild(script);
                    });
                }
                const api = currentApi();
                if (!api) throw new Error('map-unavailable');
                await new Promise((resolve, reject) => api.ready(resolve, reject));
                return api;
            })().catch(error => { apiPromise = null; throw error; });
        }
        return apiPromise;
    }
    function mapErrorMessage() {
        if (window.location?.hostname === '127.0.0.1') {
            return 'Карта не загрузилась. Если для ключа разрешён localhost, откройте сайт через http://localhost:8000/.';
        }
        return 'Не удалось загрузить Яндекс Карты. Проверьте ключ JavaScript API, разрешённый домен и соединение с Яндексом.';
    }
    function validPoint(coords) {
        return Array.isArray(coords) && coords.length === 2 && coords.every(Number.isFinite)
            && Math.abs(coords[0]) <= 180 && Math.abs(coords[1]) <= 90;
    }
    async function createMap(node, center = defaultCenter, zoom = 11) {
        const api = await loadApi();
        return new api.Map(node, {center: swap(center), zoom, controls: ['zoomControl', 'fullscreenControl']});
    }
    function focusMap(map, coords, zoom = 14) {
        map.setCenter(swap(coords), zoom);
    }
    function fitMapBounds(map, bounds) {
        map.setBounds(bounds.map(swap), {checkZoomRange: true, zoomMargin: 24});
    }
    function escapeHtml(value) {
        return String(value).replace(/[&<>"']/g, char => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[char]));
    }
    function addMarker(map, coords, label, options = {}) {
        const properties = text => ({iconCaption: escapeHtml(text), balloonContent: escapeHtml(text)});
        const marker = new (currentApi().Placemark)(swap(coords), properties(label), {
            preset: options.red ? 'islands#redDotIconWithCaption' : 'islands#blueDotIconWithCaption',
            draggable: Boolean(options.onDragEnd),
        });
        if (options.onDragEnd) marker.events.add('dragend', () => options.onDragEnd(swap(marker.geometry.getCoordinates())));
        if (options.onClick) marker.events.add('click', options.onClick);
        map.geoObjects.add(marker);
        return {update(coordinates, text) {
            marker.geometry.setCoordinates(swap(coordinates));
            marker.properties.set(properties(text));
        }};
    }
    function listen(map, callback) {
        map.events.add('click', event => {
            const coords = swap(event.get('coords'));
            if (validPoint(coords)) callback(coords);
        });
    }
    function abortError() {
        const error = new Error('Request superseded');
        error.name = 'AbortError';
        return error;
    }
    async function geocode(query, signal) {
        if (signal?.aborted) throw abortError();
        const api = await loadApi();
        if (signal?.aborted) throw abortError();
        // SDK geocoding uses the JS API key. No separate HTTP Geocoder request or timeout.
        const result = Promise.resolve(api.geocode(Array.isArray(query) ? swap(query) : query, {results: 1})).then(response => {
            const object = response.geoObjects.get(0);
            if (!object) throw new Error('empty');
            const coords = swap(object.geometry.getCoordinates());
            if (!validPoint(coords)) throw new Error('empty');
            const label = object.getAddressLine();
            if (!label) throw new Error('empty');
            const metadata = object.properties.get('metaDataProperty');
            return {coords, label, precision: metadata?.GeocoderMetaData?.precision, kind: metadata?.GeocoderMetaData?.kind};
        });
        if (!signal) return result;
        // Cancels waiting/updates, not the SDK's underlying network request.
        return new Promise((resolve, reject) => {
            const abort = () => reject(abortError());
            signal.addEventListener('abort', abort, {once: true});
            result.then(value => {
                signal.removeEventListener('abort', abort);
                resolve(value);
            }, error => {
                signal.removeEventListener('abort', abort);
                reject(error);
            });
            if (signal.aborted) abort();
        });
    }
    function errorMessage(error) {
        if (/key|forbidden|403/i.test(error?.message || '')) return 'Поиск адреса отклонён Яндексом. Проверьте ключ JavaScript API и разрешённый домен.';
        if (error.message === 'ambiguous') return 'Уточните улицу и номер дома.';
        if (error.message === 'empty') return 'Адрес не найден. Уточните запрос или выберите другую точку.';
        return 'Не удалось получить адрес. Проверьте соединение и повторите поиск.';
    }
    async function geocodeFeedAddress(url, query, signal) {
        const params = new URLSearchParams({address: query});
        const response = await fetch(url + '?' + params, {signal});
        const point = await response.json();
        if (!response.ok) return {error: point.error?.message || 'Не удалось получить адрес.'};
        return {coords: [point.longitude, point.latitude], label: point.label};
    }

    async function mountPicker(options) {
        const byId = id => document.getElementById(id);
        const node = byId(options.map);
        if (!node) return;
        const lat = byId(options.lat), lon = byId(options.lon), address = byId(options.address);
        const form = byId(options.form), search = byId(options.search), locate = byId(options.locate);
        const status = byId(options.status), locationLabel = byId(options.locationLabel);
        const feed = options.feed;
        const message = (text, error = false) => { status.textContent = text; status.dataset.error = String(error); };
        const initial = [Number(lon.value), Number(lat.value)];
        const hasPoint = lon.value !== '' && lat.value !== '' && validPoint(initial);
        let selectedAddress = hasPoint ? (feed ? locationLabel.value : address.value.trim()) : '';
        if (feed) address.value = selectedAddress;
        let pending = false;
        form.addEventListener('submit', event => {
            if (!lat.value || !lon.value || (!feed && (!selectedAddress || pending))) {
                event.preventDefault();
                message('Выберите точку и дождитесь определения адреса перед сохранением.', true);
            } else if (address.value.trim() !== selectedAddress) {
                event.preventDefault();
                message('Нажмите «Найти адрес», чтобы применить введённый адрес.', true);
            }
        });

        search.disabled = locate.disabled = !feed;
        let map, pin, sequence = 0, controller;

        function place(coords, label = '') {
            lat.value = String(coords[1]);
            lon.value = String(coords[0]);
            if (locationLabel) locationLabel.value = [...label].slice(0, 200).join('');
            if (map) {
                if (!pin) pin = addMarker(map, coords, label || 'Выбранная точка', {red: !feed, onDragEnd: select});
                else pin.update(coords, label || 'Выбранная точка');
                focusMap(map, coords, 14);
            }
        }

        function newRequest() {
            controller?.abort();
            controller = new AbortController();
            pending = true;
            return {id: ++sequence, signal: controller.signal};
        }

        async function select(coords) {
            const request = newRequest();
            address.value = selectedAddress = '';
            place(coords);
            if (feed && !map) {
                pending = false;
                message('Точка поиска: широта ' + lat.value + '°, долгота ' + lon.value + '°.');
                return;
            }
            message('Определяю адрес выбранной точки…');
            try {
                const result = await geocode(coords, request.signal);
                if (request.id !== sequence) return;
                address.value = selectedAddress = result.label;
                place(feed ? coords : result.coords, result.label);
                message(feed ? 'Точка поиска: ' + result.label : 'Адрес найден. Можно сохранить мероприятие.');
            } catch (error) {
                if (request.id !== sequence || error.name === 'AbortError') return;
                message(errorMessage(error) + (feed ? ' Поиск мероприятий доступен по выбранным координатам.' : ''), true);
            } finally { if (request.id === sequence) pending = false; }
        }

        search.addEventListener('click', async () => {
            const query = address.value.replace(/^ +| +$/g, '');
            if (!/^[\p{L}\p{N} .,/()№-]{5,200}$/u.test(query)) {
                message('Введите адрес длиной 5–200 символов. Допустимы буквы, цифры, пробелы и знаки . , - / ( ) №.', true);
                return;
            }
            const request = newRequest();
            message('Ищу адрес…');
            try {
                const result = feed
                    ? await geocodeFeedAddress(form.dataset.geocodeUrl, query, request.signal)
                    : await geocode(query, request.signal);
                if (request.id !== sequence) return;
                if (result.error) {
                    message(result.error, true);
                    return;
                }
                if (!feed && (['country', 'province', 'area', 'district', 'locality'].includes(result.kind)
                    || (result.kind === 'house' && result.precision && !['exact', 'number'].includes(result.precision)))) {
                    throw new Error('ambiguous');
                }
                address.value = selectedAddress = result.label;
                place(result.coords, result.label);
                message(map ? 'Адрес найден. Проверьте метку на карте.' : 'Адрес найден. Точка поиска выбрана.');
            } catch (error) {
                if (request.id === sequence && error.name !== 'AbortError') message(errorMessage(error), true);
            } finally { if (request.id === sequence) pending = false; }
        });

        locate.addEventListener('click', () => {
            if (!navigator.geolocation) { message('Геолокация недоступна.', true); return; }
            const request = newRequest();
            message('Определяю местоположение…');
            navigator.geolocation.getCurrentPosition(position => {
                if (request.id === sequence) select([position.coords.longitude, position.coords.latitude]);
            }, () => {
                if (request.id === sequence) {
                    pending = false;
                    message(feed ? 'Геолокация недоступна. Найдите адрес или выберите точку на карте.'
                        : 'Геолокация недоступна. Выберите точку на карте.', true);
                }
            });
        });

        try {
            map = await createMap(node, hasPoint ? initial : defaultCenter, hasPoint ? 14 : 10);
            const current = [Number(lon.value), Number(lat.value)];
            if (lon.value && lat.value && validPoint(current)) {
                place(current, selectedAddress);
                if (!feed) message(selectedAddress || 'Точка выбрана. Можно переместить метку или найти адрес.');
            }
            listen(map, select);
            search.disabled = locate.disabled = false;
        } catch (error) {
            if (feed) {
                byId('feed-map-error').hidden = false;
            } else {
                message(mapErrorMessage(), true);
            }
            console.error('Yandex Maps 2.1:', error);
        }
    }

    window.FineMaps = {createMap, focusMap, fitMapBounds, addMarker, listen, geocode, validPoint, defaultCenter, mountPicker, errorMessage, mapErrorMessage};
})();
