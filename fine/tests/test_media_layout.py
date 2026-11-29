from html.parser import HTMLParser
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class ImageTags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag == 'img':
            self.images.append(dict(attrs))


class MediaMarkupTests(SimpleTestCase):
    def test_all_app_images_have_explicit_role_size_and_alternative_text(self):
        for path in (Path(settings.BASE_DIR) / 'fine/templates').rglob('*.html'):
            parser = ImageTags()
            parser.feed(path.read_text(encoding='utf-8'))
            for attrs in parser.images:
                with self.subTest(template=str(path), image=attrs.get('src')):
                    classes = attrs.get('class', '').split()
                    self.assertTrue('app-avatar' in classes or 'app-cover' in classes)
                    self.assertGreater(int(attrs['width']), 0)
                    self.assertGreater(int(attrs['height']), 0)
                    self.assertTrue(attrs.get('alt'))

    def test_group_dialog_backdrops_stay_disabled(self):
        source = (Path(settings.BASE_DIR) / 'fine/templates/pages/groups/group.html').read_text(encoding='utf-8')
        self.assertEqual(source.count('data-bs-backdrop="false"'), 2)
