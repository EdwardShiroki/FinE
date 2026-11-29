from django.contrib.auth import get_user_model
from django.test import TestCase


class MapPageTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='mapviewer', password='Demo123!')
        self.client.force_login(self.user)

    def test_feed_shows_map_and_persists_search_point(self):
        response = self.client.get('/feed/', {'lat': '55.75', 'lon': '37.62', 'radius_km': '12'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['Referrer-Policy'], 'strict-origin-when-cross-origin')
        self.assertContains(response, 'id="feed-map"')
        self.assertContains(response, 'https://api-maps.yandex.ru/2.1/')
        self.assertNotContains(response, 'api-maps.yandex.ru/v3/')
        self.user.usersettings.refresh_from_db()
        self.assertEqual(self.user.usersettings.search_radius_km, 12)
        again = self.client.get('/feed/')
        self.assertContains(again, 'value="55.75"')

    def test_event_and_profile_forms_render(self):
        for url, marker in [('/menu/event/create/', 'id="map"'),
                            ('/profile/edit/about', 'class="app-form"'),
                            ('/registration/', 'class="app-form"')]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, marker)
                if url == '/menu/event/create/':
                    self.assertContains(response, 'https://api-maps.yandex.ru/2.1/')
