const assert = require('node:assert/strict');
const {test} = require('node:test');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function environment() {
    class Element {
        constructor() { this.value = ''; this.textContent = ''; this.dataset = {}; this.children = []; this.handlers = {}; }
        appendChild(child) { this.children.push(child); }
        remove() { this.removed = true; }
        addEventListener(type, handler) { this.handlers[type] = handler; }
    }
    class Events {
        constructor() { this.handlers = {}; }
        add(type, callback) { this.handlers[type] = callback; }
        fire(type, event) { return this.handlers[type]?.(event); }
    }
    const nodes = Object.fromEntries(['map', 'lat', 'lon', 'address', 'form', 'search', 'locate', 'status', 'yandex-maps-api']
        .map(id => [id, new Element()]));
    nodes['yandex-maps-api'].dataset.apiUrl = 'https://api-maps.yandex.ru/2.1/?apikey=test-key&lang=ru_RU';
    const maps = [];
    class Map {
        constructor(node, state) {
            this.state = state; this.events = new Events();
            this.geoObjects = {items: [], add(marker) { this.items.push(marker); }};
            maps.push(this);
        }
        setCenter(coords, zoom) { this.state.center = coords; this.state.zoom = zoom; }
        setBounds(bounds) { this.bounds = bounds; }
    }
    class Placemark {
        constructor(coords, properties, options) {
            this.events = new Events(); this.options = options;
            this.geometry = {getCoordinates: () => coords, setCoordinates: value => { coords = value; }};
            this.properties = {value: properties, set(value) { this.value = value; }};
        }
    }
    const sdk = {Map, Placemark, env: {apikeyValid: true},
        ready(resolve) { Promise.resolve().then(() => resolve(sdk)); },
        geocode() { throw new Error('Unexpected SDK request'); }};
    const context = {AbortController, console,
        document: {head: new Element(), getElementById: id => nodes[id], createElement: () => new Element()},
        localStorage: {getItem: () => null, setItem() {}, removeItem() {}}, navigator: {},
        setTimeout() { throw new Error('Unexpected timeout in the map client'); },
        fetch() { throw new Error('Direct HTTP Geocoder must not be called'); }};
    context.window = {ymaps: sdk};
    vm.createContext(context);
    vm.runInContext(readFileSync(path.join(__dirname, '../fine/static/js/yandex_maps.js'), 'utf8'), context);
    return {context, nodes, maps, sdk, api: context.window.FineMaps};
}
const response = (label = 'Москва, Тверская улица, 1', coords = [55.75, 37.62]) => ({
    geoObjects: {get: () => ({
        geometry: {getCoordinates: () => coords},
        getAddressLine: () => label,
        properties: {get: () => ({GeocoderMetaData: {precision: 'exact'}})},
    })},
});
const picker = {map: 'map', lat: 'lat', lon: 'lon', address: 'address', form: 'form',
    search: 'search', locate: 'locate', status: 'status'};
const flush = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
const click = coords => ({get: key => key === 'coords' ? coords : null});

test('map creation waits for the script and ymaps.ready, sharing one loader', async () => {
    const {api, context, nodes, maps, sdk} = environment();
    delete context.window.ymaps;
    let resolveReady;
    sdk.ready = resolve => { resolveReady = resolve; };
    const first = api.createMap(nodes.map);
    const second = api.createMap(nodes.map);
    assert.equal(context.document.head.children.length, 1);
    assert.equal(maps.length, 0);
    const script = context.document.head.children[0];
    assert.equal(script.referrerPolicy, 'origin');
    context.window.ymaps = sdk;
    script.onload();
    await flush();
    assert.equal(maps.length, 0);
    resolveReady(sdk);
    await Promise.all([first, second]);
    assert.equal(maps.length, 2);
    assert.deepEqual(Array.from(maps[0].state.center), [55.753994, 37.622093]);
});

test('a failed API script reports a loader error and can be retried', async () => {
    const {api, context, nodes, sdk} = environment();
    delete context.window.ymaps;
    const failed = api.createMap(nodes.map);
    const rejection = assert.rejects(failed, /map-loader/);
    context.document.head.children[0].onerror();
    await rejection;
    const retried = api.createMap(nodes.map);
    assert.equal(context.document.head.children.length, 2);
    context.window.ymaps = sdk;
    context.document.head.children[1].onload();
    await retried;
});

test('SDK readiness errors are propagated', async () => {
    const {api, nodes, sdk} = environment();
    sdk.ready = (resolve, reject) => reject(new Error('SDK modules failed'));
    await assert.rejects(api.createMap(nodes.map), /SDK modules failed/);
});

test('forward geocoding uses ymaps.geocode and converts SDK latitude/longitude', async () => {
    const {api, sdk} = environment();
    sdk.geocode = async (query, options) => {
        assert.equal(query, 'Москва, Тверская, 1');
        assert.equal(options.results, 1);
        return response();
    };
    const result = await api.geocode('Москва, Тверская, 1');
    assert.deepEqual(Array.from(result.coords), [37.62, 55.75]);
    assert.equal(result.precision, 'exact');
});

test('reverse geocoding converts longitude/latitude into the SDK order', async () => {
    const {api, sdk} = environment();
    sdk.geocode = async query => {
        assert.deepEqual(Array.from(query), [55.75, 37.62]);
        return response();
    };
    await api.geocode([37.62, 55.75]);
});

test('empty and invalid results and service errors are propagated', async () => {
    const {api, sdk} = environment();
    sdk.geocode = async () => response('Invalid', [300, 400]);
    await assert.rejects(api.geocode('Москва'), /empty/);
    sdk.geocode = async () => ({geoObjects: {get: () => undefined}});
    await assert.rejects(api.geocode('Москва'), /empty/);
    sdk.geocode = async () => { throw new Error('Service unavailable'); };
    await assert.rejects(api.geocode('Москва'), /Service unavailable/);
});

test('selection preserves latitude/longitude fields and blocks event submission until the address arrives', async () => {
    const {api, nodes, maps, sdk} = environment();
    let resolve;
    sdk.geocode = () => new Promise(done => { resolve = done; });
    await api.mountPicker(picker);
    maps[0].events.fire('click', click([55.75, 37.62]));
    await flush();
    assert.equal(nodes.lat.value, '55.75');
    assert.equal(nodes.lon.value, '37.62');
    let blocked = false;
    nodes.form.handlers.submit({preventDefault() { blocked = true; }});
    assert.equal(blocked, true);
    resolve(response());
    await flush();
    blocked = false;
    nodes.form.handlers.submit({preventDefault() { blocked = true; }});
    assert.equal(blocked, false);
    assert.equal(nodes.address.value, 'Москва, Тверская улица, 1');
});

test('an older response cannot overwrite a newer dragged marker selection', async () => {
    const {api, nodes, maps, sdk} = environment();
    const requests = [];
    sdk.geocode = () => new Promise(resolve => requests.push(resolve));
    await api.mountPicker(picker);
    maps[0].events.fire('click', click([55.75, 37.62]));
    await flush();
    const marker = maps[0].geoObjects.items[0];
    marker.geometry.setCoordinates([59.94, 30.31]);
    marker.events.fire('dragend');
    await flush();
    requests[1](response('Санкт-Петербург', [59.94, 30.31]));
    await flush();
    requests[0](response('Старый адрес'));
    await flush();
    assert.equal(nodes.address.value, 'Санкт-Петербург');
    assert.equal(nodes.lat.value, '59.94');
    assert.equal(nodes.lon.value, '30.31');
});

test('aborting an obsolete request stops waiting without a timeout', async () => {
    const {api, sdk} = environment();
    sdk.geocode = () => new Promise(() => {});
    const controller = new AbortController();
    const pending = api.geocode('Москва', controller.signal);
    await flush();
    const rejection = assert.rejects(pending, error => error.name === 'AbortError');
    controller.abort();
    await rejection;
});
