from types import SimpleNamespace

from django import forms
from django.test import SimpleTestCase
from fine.forms import CreateEvent, EditProfile
from fine.widgets import ClearableImageInput


class ClearableImageWidgetTests(SimpleTestCase):
    def test_existing_image_has_button_and_preserves_checkbox_protocol(self):
        widget = ClearableImageInput()
        html = widget.render('avatar', SimpleNamespace(url='/media/old.png'), attrs={'id': 'id_avatar'})
        self.assertIn('type="button"', html)
        self.assertIn('>Очистить</button>', html)
        self.assertIn('type="checkbox" hidden name="avatar-clear"', html)
        self.assertIn('aria-pressed="false"', html)
        data = widget.value_from_datadict({'avatar-clear': 'on'}, {}, 'avatar')
        self.assertIs(data, False)
        self.assertIs(forms.ImageField(required=False).clean(data, initial='old.png'), False)

    def test_empty_image_has_no_clear_button(self):
        html = ClearableImageInput().render('cover', None)
        self.assertNotIn('data-file-clear ', html)
        self.assertIn('type="file"', html)

    def test_both_avatar_and_cover_use_the_same_widget(self):
        self.assertIsInstance(EditProfile().fields['avatar'].widget, ClearableImageInput)
        self.assertIsInstance(CreateEvent().fields['cover'].widget, ClearableImageInput)

    def test_checked_clear_is_preserved_after_invalid_submission(self):
        widget = ClearableImageInput()
        widget.value_from_datadict({'avatar-clear': 'on'}, {}, 'avatar')
        html = widget.render('avatar', SimpleNamespace(url='/media/old.png'))
        self.assertIn('aria-pressed="true"', html)
        self.assertIn('>Отменить очистку</button>', html)
