(async function () {
    const node = document.getElementById('map');
    if (!node) return;
    const read = id => JSON.parse(document.getElementById(id)?.textContent || 'null');
    const message = text => { document.getElementById('event-map-status').textContent = text; };
    const lat = read('event-latitude'), lon = read('event-longitude');
    const coordinates = [Number(lon), Number(lat)];
    const hasPoint = lat !== '' && lat !== null && lon !== '' && lon !== null && window.FineMaps.validPoint(coordinates);
    let mapReady = false;
    try {
        const map = await window.FineMaps.createMap(node, hasPoint ? coordinates : window.FineMaps.defaultCenter, hasPoint ? 14 : 10);
        mapReady = true;
        const address = read('alfa') || '';
        if (hasPoint) window.FineMaps.addMarker(map, coordinates, address);
        else if (address) {
            message('Ищу адрес…');
            const result = await window.FineMaps.geocode(address);
            window.FineMaps.addMarker(map, result.coords, result.label);
            window.FineMaps.focusMap(map, result.coords, 14);
        }
        message('');
    } catch (error) {
        message(mapReady ? window.FineMaps.errorMessage(error) : window.FineMaps.mapErrorMessage());
        console.error('Event map:', error);
    }
})();
