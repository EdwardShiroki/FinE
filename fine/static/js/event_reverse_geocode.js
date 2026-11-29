(function () {
    const mapNode = document.getElementById('map');
    const address = document.getElementById('id_address');
    const lat = document.getElementById('id_latitude');
    const lon = document.getElementById('id_longitude');
    const status = document.getElementById('map-status');
    const form = document.getElementById('event-form');
    if (!mapNode || !address || !lat || !lon) return;

    function message(value, error) {
        if (status) { status.textContent = value; status.dataset.error = error ? 'true' : 'false'; }
    }
    let ready = false;
    function init() {
        ready = true;
        const validInitial = lat.value !== '' && lon.value !== '' && Number.isFinite(Number(lat.value)) && Number.isFinite(Number(lon.value));
        const center = validInitial ? [Number(lat.value), Number(lon.value)] : [55.753994, 37.622093];
        const map = new ymaps.Map(mapNode, { center, zoom: validInitial ? 15 : 11, controls: ['zoomControl'] });
        let pin = null;
        let sequence = 0;
        let selectedAddress = validInitial ? address.value.trim() : '';

        function place(coords) {
            if (!pin) {
                pin = new ymaps.Placemark(coords, { iconCaption: 'Выбранная точка' }, { preset: 'islands#redDotIconWithCaption', draggable: true });
                map.geoObjects.add(pin);
                pin.events.add('dragend', () => select(pin.geometry.getCoordinates(), true));
            } else {
                pin.geometry.setCoordinates(coords);
            }
            map.setCenter(coords, 15);
            lat.value = String(coords[0]);
            lon.value = String(coords[1]);
        }

        async function select(coords, reverse) {
            const current = ++sequence;
            place(coords);
            if (!reverse) return;
            selectedAddress = '';
            address.value = '';
            message('Определяю адрес выбранной точки…');
            try {
                const result = await ymaps.geocode(coords, { results: 1 });
                if (current !== sequence) return;
                const object = result.geoObjects.get(0);
                if (!object) throw new Error('empty');
                const line = object.getAddressLine();
                address.value = line;
                selectedAddress = line;
                pin.properties.set({ iconCaption: line, balloonContent: line });
                message('Адрес найден. Можно сохранить мероприятие.');
            } catch (_) {
                if (current === sequence) message('Не удалось определить адрес. Попробуйте ещё раз или найдите адрес вручную.', true);
            }
        }

        if (validInitial) place(center);
        map.events.add('click', event => select(event.get('coords'), true));
        document.getElementById('map-search-address')?.addEventListener('click', async () => {
            const query = address.value.trim();
            if (query.length < 5) { message('Введите адрес длиной не менее 5 символов.', true); return; }
            const current = ++sequence;
            message('Ищу адрес…');
            try {
                const result = await ymaps.geocode(query, { results: 1 });
                if (current !== sequence) return;
                const object = result.geoObjects.get(0);
                if (!object) throw new Error('empty');
                const precision = object.properties.get('metaDataProperty.GeocoderMetaData.precision');
                if (precision && !['exact', 'number'].includes(precision)) throw new Error('ambiguous');
                place(object.geometry.getCoordinates());
                selectedAddress = object.getAddressLine();
                address.value = selectedAddress;
                pin.properties.set({ iconCaption: selectedAddress, balloonContent: selectedAddress });
                message('Точка найдена. Проверьте метку на карте.');
            } catch (error) {
                if (current === sequence) message(error.message === 'ambiguous' ? 'Адрес неоднозначен: укажите улицу и дом.' : 'Адрес не найден или произошла ошибка поиска. Попробуйте ещё раз.', true);
            }
        });
        document.getElementById('map-use-location')?.addEventListener('click', () => {
            if (!navigator.geolocation) { message('Геолокация недоступна в этом браузере.', true); return; }
            message('Определяю местоположение…');
            navigator.geolocation.getCurrentPosition(position => select([position.coords.latitude, position.coords.longitude], true),
                () => message('Геолокация недоступна. Выберите точку на карте.', true));
        });
        form?.addEventListener('submit', event => {
            if (!selectedAddress || address.value.trim() !== selectedAddress || !lat.value || !lon.value) {
                event.preventDefault();
                message('Выберите точку или нажмите «Найти адрес на карте» перед сохранением.', true);
            }
        });
    }
    if (!window.ymaps) { message('Карта не загрузилась. Проверьте доступ к API и ключ Яндекс Карт.', true); return; }
    ymaps.ready(init, () => message('Яндекс Карты не запустились. Проверьте API-ключ и разрешённый домен.', true));
    setTimeout(() => { if (!ready) message('Карта долго загружается. Проверьте соединение и ключ Яндекс Карт.', true); }, 10000);
})();
