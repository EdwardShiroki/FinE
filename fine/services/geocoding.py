"""Server-side address/point validation; never trusts only the browser's marker."""
import json
import math
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError


def resolve_address(address):
    import hashlib
    key = 'verified-address:' + hashlib.sha256(address.casefold().encode()).hexdigest()
    cached = cache.get(key)
    if cached:
        return cached
    params = urlencode({'apikey': settings.YANDEX_GEOCODER_API_KEY, 'geocode': address, 'format': 'json', 'results': 2, 'lang': 'ru_RU'})
    try:
        request = Request('https://geocode-maps.yandex.ru/1.x/?' + params, headers={'Referer': settings.YANDEX_GEOCODER_REFERER})
        with urlopen(request, timeout=20) as response:
            data = json.load(response)['response']['GeoObjectCollection']
        matches = data.get('featureMember', [])
        if int(data['metaDataProperty']['GeocoderResponseMetaData']['found']) != 1 or len(matches) != 1:
            raise ValidationError('Адрес не найден однозначно. Уточните адрес и выберите конкретную точку.')
        obj = matches[0]['GeoObject']
        metadata = obj['metaDataProperty']['GeocoderMetaData']
        if metadata.get('kind') in ('country', 'province', 'area', 'district', 'locality') or (metadata.get('kind') == 'house' and metadata.get('precision') not in ('exact', 'number')):
            raise ValidationError('Уточните конкретное место мероприятия; одного города или района недостаточно.')
        longitude, latitude = map(float, obj['Point']['pos'].split())
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError('invalid geocoder coordinates')
    except ValidationError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValidationError('Сервис проверки адреса недоступен. Данные не сохранены; повторите попытку позже.') from exc
    result = {'latitude': latitude, 'longitude': longitude}
    cache.set(key, result, 300)
    return result


def validate_event_location(address, latitude, longitude, existing=None):
    # Unchanged, already stored locations do not depend on external service availability.
    if existing and address == existing.address and latitude == existing.latitude and longitude == existing.longitude:
        return
    point = resolve_address(address)
    lat1, lat2 = math.radians(float(latitude)), math.radians(point['latitude'])
    delta_lat = lat2 - lat1
    delta_lon = math.radians(point['longitude'] - float(longitude))
    a = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    distance_m = 6371008.8 * 2 * math.asin(min(1, math.sqrt(a)))
    if distance_m > 100:
        raise ValidationError('Адрес не соответствует выбранной точке. Найдите новый адрес на карте и проверьте метку.')
