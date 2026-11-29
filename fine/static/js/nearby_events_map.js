(async function () {
    const node = document.getElementById('nearby-events-map');
    if (!node) return;
    const status = document.getElementById('nearby-events-status');
    const list = document.getElementById('nearby-events-list');
    let events = [];
    try {
        events = JSON.parse(document.getElementById('events-map-data')?.textContent || '[]')
            .filter(event => window.FineMaps.validPoint([event.longitude, event.latitude]));
    } catch (_) {}
    function distance(first, second) {
        const radians = value => value * Math.PI / 180;
        const a = Math.sin(radians(second.latitude - first.latitude) / 2) ** 2
            + Math.cos(radians(first.latitude)) * Math.cos(radians(second.latitude))
            * Math.sin(radians(second.longitude - first.longitude) / 2) ** 2;
        return 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
    }
    function render(items, focus) {
        list.replaceChildren();
        if (!items.length) {
            list.textContent = 'Нет мероприятий с заполненными координатами.';
            return;
        }
        for (const event of items) {
            const card = document.createElement('button');
            card.type = 'button';
            card.className = 'nearby-events-item';
            for (const [tag, text] of [
                ['strong', event.name], ['span', event.address || 'Адрес не указан'],
                ['span', event.distance_km != null ? 'Около ' + event.distance_km.toFixed(1) + ' км' : event.start_day + ' — ' + event.finish_day],
            ]) {
                const element = document.createElement(tag);
                element.textContent = text;
                card.appendChild(element);
            }
            card.addEventListener('click', () => focus(event));
            list.appendChild(card);
        }
    }
    try {
        const first = events[0];
        const map = await window.FineMaps.createMap(node, first ? [first.longitude, first.latitude] : window.FineMaps.defaultCenter, 10);
        for (const event of events) window.FineMaps.addMarker(map, [event.longitude, event.latitude], event.name);
        const focus = event => {
            window.FineMaps.focusMap(map, [event.longitude, event.latitude], 14);
            status.textContent = event.name + ' — ' + (event.address || 'Адрес не указан');
        };
        if (events.length > 1) {
            const lng = events.map(event => event.longitude), lat = events.map(event => event.latitude);
            const bounds = [[Math.min(...lng), Math.min(...lat)], [Math.max(...lng), Math.max(...lat)]];
            if (bounds[0][0] !== bounds[1][0] || bounds[0][1] !== bounds[1][1]) window.FineMaps.fitMapBounds(map, bounds);
        }
        render(events.slice(0, 5), focus);
        status.textContent = events.length ? 'Показываю мероприятия с указанными координатами.' : 'Пока нет мероприятий с координатами.';
        if (!navigator.geolocation || !events.length) return;
        navigator.geolocation.getCurrentPosition(position => {
            const current = {latitude: position.coords.latitude, longitude: position.coords.longitude};
            window.FineMaps.addMarker(map, [current.longitude, current.latitude], 'Вы здесь', {red: true});
            const nearest = events.map(event => ({...event, distance_km: distance(current, event)}))
                .sort((left, right) => left.distance_km - right.distance_km).slice(0, 5);
            render(nearest, focus);
            status.textContent = 'Показываю ближайшие события относительно вашей геопозиции.';
        }, () => {
            status.textContent = 'Геопозиция недоступна, показываю события с координатами.';
        }, {maximumAge: 300000});
    } catch (error) {
        status.textContent = window.FineMaps.mapErrorMessage();
        render(events.slice(0, 5), () => {});
        console.error('Nearby events map:', error);
    }
})();
