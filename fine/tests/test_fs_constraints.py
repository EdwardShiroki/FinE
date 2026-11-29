from datetime import timedelta
from io import BytesIO
from unittest.mock import patch

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from PIL import Image

from fine import validators
from fine.api import _event_input
from fine.throttle import allow
from fine.forms import CreateEvent


class FsValidationTests(TestCase):
    def test_registration_boundaries(self):
        validators.username('a.b-12')
        validators.display_name('Иван Петров 2')
        validators.password('Abcd123!')
        for validator, value in [(validators.username, 'a..b'), (validators.username, '_user'),
                                 (validators.display_name, 'Иван  Петров'),
                                 (validators.password, 'password123'), (validators.password, 'Abcd123! '),
                                 (validators.email, 'name@localhost')]:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                validator(value)

    def test_text_limits(self):
        validators.title('A' * 100)
        validators.description('A' * 20)
        validators.group_title('A' * 60)
        for validator, value in [(validators.title, 'A' * 101), (validators.description, 'x' * 19),
                                 (validators.group_title, 'x' * 61), (validators.comment, 'x' * 1001),
                                 (validators.description, 'A' * 20 + '\x00')]:
            with self.subTest(validator=validator), self.assertRaises(ValidationError):
                validator(value)

    def test_image_dimensions_and_content(self):
        for size, valid in [((128, 128), True), ((127, 128), False)]:
            stream = BytesIO()
            Image.new('RGB', size).save(stream, format='PNG')
            upload = SimpleUploadedFile('avatar.png', stream.getvalue())
            if valid:
                validators.avatar(upload)
            else:
                with self.assertRaises(ValidationError):
                    validators.avatar(upload)

    def test_event_coordinates_and_time(self):
        start = timezone.now() + timedelta(days=1)
        data = dict(name='Test event', description='Valid description for event', category=0, format=1,
                    address='Test street 1', latitude=90, longitude=180,
                    starts_at=start.isoformat(), ends_at=(start + timedelta(hours=1)).isoformat())
        _event_input(data)
        for changes in [dict(latitude=91), dict(longitude=float('nan')), dict(category=7), dict(format=3),
                        dict(starts_at=(timezone.now() + timedelta(minutes=1)).isoformat())]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                _event_input({**data, **changes})

    def test_html_event_form_requires_time_and_valid_coordinates(self):
        start = timezone.now() + timedelta(days=1)
        data = dict(name='Valid event', description='A sufficiently long description', entertainment_type=0,
                    type=1, address='Test street 12', latitude=59, longitude=30,
                    starts_at=start.isoformat())
        form = CreateEvent(data)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['start_day'], start.date())
        self.assertFalse(CreateEvent({**data, 'latitude': 91}).is_valid())


class RollingLimitTests(TestCase):
    def test_window_does_not_reset_at_minute_boundary(self):
        cache.clear()
        with patch('fine.throttle.time.time', return_value=59):
            for _ in range(60):
                self.assertTrue(allow('test-window'))
        with patch('fine.throttle.time.time', return_value=61):
            self.assertFalse(allow('test-window'))
        with patch('fine.throttle.time.time', return_value=119):
            self.assertTrue(allow('test-window'))
