/* Local implementation of the Yandex Maps 2.1 surface used by FinE. */
(() => {
    const point = [59.936, 30.313];
    const otherPoint = [59.942, 30.28];
    const address = "Невский проспект, 10";
    const otherAddress = "Малая Морская улица, 8";

    class Events {
        constructor() { this.handlers = new Map(); }
        add(name, handler) {
            const handlers = this.handlers.get(name) || [];
            handlers.push(handler);
            this.handlers.set(name, handlers);
        }
        emit(name, event) {
            for (const handler of this.handlers.get(name) || []) handler(event);
        }
    }

    class MapView {
        constructor(node) {
            this.events = new Events();
            this.geoObjects = {add() {}, removeAll() {}, remove() {}};
            const select = document.createElement("button");
            select.type = "button";
            select.textContent = "Выбрать точку на карте";
            select.addEventListener("click", () => this.events.emit("click", {get: () => [...otherPoint]}));
            node.append(select);
        }
        setCenter() {}
        setBounds() {}
        destroy() {}
    }

    class Placemark {
        constructor(coords) {
            this.events = new Events();
            this.properties = {set() {}};
            this.geometry = {
                getCoordinates: () => [...coords],
                setCoordinates: (newCoords) => { coords = [...newCoords]; },
            };
        }
    }

    window.ymaps = {
        Map: MapView,
        Placemark,
        ready: (callback) => queueMicrotask(callback),
        geocode: async (query) => {
            if (query === "Сервис недоступен") throw new Error("offline");
            if (query === "Неизвестный адрес") return {geoObjects: {get: () => undefined}};
            const manual = typeof query === "string";
            const alternate = manual ? query === otherAddress : query[1] < 30.3;
            const coords = manual ? (alternate ? otherPoint : point) : query;
            const item = {
                geometry: {getCoordinates: () => [...coords]},
                getAddressLine: () => alternate ? otherAddress : address,
                properties: {get: () => ({GeocoderMetaData: {
                    precision: query === "Санкт-Петербург" ? "other" : "exact",
                    kind: query === "Санкт-Петербург" ? "locality" : "house",
                }})},
            };
            return {geoObjects: {get: (index) => index === 0 ? item : undefined}};
        },
    };
})();
