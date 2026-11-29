(function () {
    const mapNode = document.getElementById('feed-map');
    if (!mapNode) return;
    const lat = document.getElementById('feed-lat');
    const lon = document.getElementById('feed-lon');
    const address = document.getElementById('feed-address');
    const status = document.getElementById('feed-map-status');
    const form = document.getElementById('feed-form');
    const search = document.getElementById('feed-search-address');
    const locationButton = document.getElementById('feed-use-location');

    function message(value, error) { status.textContent = value; status.dataset.error = error ? 'true' : 'false'; }
    let ready = false;
    function init() {
        ready = true;
        const hasPoint = lat.value !== '' && lon.value !== '' && Number.isFinite(Number(lat.value)) && Number.isFinite(Number(lon.value));
        const center = hasPoint ? [Number(lat.value), Number(lon.value)] : [55.753994, 37.622093];
        const map = new ymaps.Map(mapNode, { center, zoom: hasPoint ? 13 : 10, controls: ['zoomControl'] });
        let pin;
        let requestId = 0;
        let selectedAddress = '';
        function showPoint(coords, label) {
            if (!pin) {
                pin = new ymaps.Placemark(coords, { iconCaption: label || 'Точка поиска' }, { preset: 'islands#blueDotIconWithCaption', draggable: true });
                map.geoObjects.add(pin);
                pin.events.add('dragend', () => select(pin.geometry.getCoordinates(), true));
            } else { pin.geometry.setCoordinates(coords); }
            pin.properties.set('iconCaption', label || 'Точка поиска');
            lat.value = String(coords[0]);
            lon.value = String(coords[1]);
            map.setCenter(coords, 13);
            message(label ? `Точка поиска: ${label}` : `Точка поиска: ${coords[0].toFixed(5)}, ${coords[1].toFixed(5)}`);
        }
        async function select(coords, reverse) {
            const current = ++requestId;
            address.value = '';
            selectedAddress = '';
            localStorage.removeItem('fine-feed-address');
            showPoint(coords);
            if (!reverse) return;
            try {
                const result = await ymaps.geocode(coords, { results: 1 });
                if (current !== requestId) return;
                const object = result.geoObjects.get(0);
                if (!object) throw new Error('empty');
                const label = object.getAddressLine();
                address.value = label;
                selectedAddress = label;
                showPoint(coords, label);
                localStorage.setItem('fine-feed-address', label);
            } catch (_) {
                if (current === requestId) message('Точка выбрана, но адрес не определился. Можно искать мероприятия по координатам.', true);
            }
        }
        if (hasPoint) {
            const label = localStorage.getItem('fine-feed-address') || '';
            address.value = label;
            selectedAddress = label;
            showPoint(center, label);
        }
        map.events.add('click', event => select(event.get('coords'), true));
        search.addEventListener('click', async () => {
            const query = address.value.trim();
            if (query.length < 5) { message('Введите полный адрес от 5 символов.', true); return; }
            const current = ++requestId;
            message('Ищу адрес…');
            try {
                const result = await ymaps.geocode(query, { results: 1 });
                if (current !== requestId) return;
                const object = result.geoObjects.get(0);
                if (!object) throw new Error('empty');
                const precision = object.properties.get('metaDataProperty.GeocoderMetaData.precision');
                if (precision && !['exact', 'number'].includes(precision)) throw new Error('ambiguous');
                const label = object.getAddressLine();
                address.value = label;
                selectedAddress = label;
                localStorage.setItem('fine-feed-address', label);
                showPoint(object.geometry.getCoordinates(), label);
            } catch (error) {
                if (current === requestId) message(error.message === 'ambiguous' ? 'Уточните улицу и номер дома.' : 'Адрес не найден или произошла ошибка поиска. Попробуйте ещё раз.', true);
            }
        });
        locationButton.addEventListener('click', () => {
            if (!navigator.geolocation) { message('Геолокация недоступна.', true); return; }
            message('Определяю местоположение…');
            navigator.geolocation.getCurrentPosition(position => select([position.coords.latitude, position.coords.longitude], true),
                () => message('Геолокация недоступна. Выберите точку на карте.', true));
        });
        form.addEventListener('submit', event => {
            if (!lat.value || !lon.value) { event.preventDefault(); message('Сначала выберите точку поиска.', true); }
            else if (address.value.trim() && address.value.trim() !== selectedAddress) { event.preventDefault(); message('Нажмите «Найти адрес», чтобы применить введённый адрес.', true); }
        });
    }
    if (!window.ymaps) { message('Карта не загрузилась. Проверьте API-ключ и доступ к Яндекс Картам.', true); return; }
    ymaps.ready(init, () => message('Яндекс Карты не запустились. Проверьте ключ и разрешённый домен.', true));
    setTimeout(() => { if (!ready) message('Карта долго загружается. Проверьте сеть и ключ Яндекс Карт.', true); }, 10000);
})();
