"""FS field boundaries, HTML/API validation and actual database constraints."""
import json
from datetime import timedelta
from io import BytesIO, StringIO

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from PIL import Image
from unittest.mock import patch

from fine import validators
from fine.api import _event_input
from fine.forms import (RegistrationForm, CreateEvent, CreateGroup, CreateReportForm,
                        EditProfile, VerifyReportForm, SearchFriends)
from fine.models import (User, Event, UserGroups, UserSettings, Friends,
                         EventParticipation, GroupInvitation, GroupEventInvite, Report)


class FieldBoundaryAuditTests(TestCase):
    def test_all_text_length_boundaries(self):
        for validator, low, high in [
            (validators.username, 3, 30), (validators.display_name, 1, 50),
            (validators.title, 3, 100), (validators.group_title, 3, 60),
            (validators.description, 20, 2000), (validators.comment, 20, 1000),
            (validators.group_description, 0, 500), (validators.moderator_comment, 0, 500),
            (validators.address, 5, 200), (validators.user_search, 2, 30),
        ]:
            with self.subTest(validator=validator.__name__):
                validator('a' * low)
                validator('a' * high)
                with self.assertRaises(ValidationError):
                    validator('a' * (high + 1))
                if low:
                    with self.assertRaises(ValidationError):
                        validator('a' * (low - 1))
                for control in ['\x00', '\t', '\r']:
                    with self.assertRaises(ValidationError):
                        validator('a' * max(low, 3) + control)

    def test_password_boundaries_and_each_required_character_class(self):
        for value in ['Abcd123!', 'A1!' + 'x' * 61]:
            validators.password(value)
        for value in ['Abc123!', 'A1!' + 'x' * 62, 'abcdefgh!', '1234567!',
                      'abcdefgh1', 'Абвг123!', 'Abcd123! ', 'Abcd123!/', 'Abcd123!\n']:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                validators.password(value)

    def test_email_and_symbol_rules(self):
        validators.email('a@b.co')
        validators.email('x' * 64 + '@example.test')
        for value in ['x' * 65 + '@example.test', 'a@@b.co', 'a@localhost', 'а@b.co', 'a b@c.co']:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                validators.email(value)
        for validator, value in [(validators.title, '...'), (validators.title, 'Test  title'),
                                 (validators.title, 'Title_1'), (validators.username, 'a.-b'),
                                 (validators.username, 'abc-'), (validators.address, 'Street_12'),
                                 (validators.display_name, 'Иван-Петров')]:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                validator(value)
        validators.description('Описание с переносом\nи эмодзи 🙂')

    def test_image_formats_sizes_dimensions_and_corruption(self):
        for cover, minimum, limit in [(False, (128, 128), 3), (True, (640, 360), 5)]:
            validator = validators.cover if cover else validators.avatar
            for fmt in ['JPEG', 'PNG', 'WEBP']:
                stream = BytesIO()
                Image.new('RGB', minimum).save(stream, format=fmt)
                upload = SimpleUploadedFile('picture.' + fmt.lower(), stream.getvalue())
                upload.size = limit * 1024 * 1024
                validator(upload)
                self.assertEqual(upload.tell(), 0)
                upload.size += 1
                with self.assertRaises(ValidationError):
                    validator(upload)
            for size, valid in [(minimum, True), ((4096, 4096), True),
                                ((minimum[0] - 1, minimum[1]), False),
                                ((minimum[0], minimum[1] - 1), False), ((4097, 4096), False)]:
                stream = BytesIO()
                Image.new('RGB', size).save(stream, format='PNG')
                upload = SimpleUploadedFile('picture.png', stream.getvalue())
                if valid:
                    validator(upload)
                else:
                    with self.assertRaises(ValidationError):
                        validator(upload)
            stream = BytesIO()
            Image.new('RGB', minimum).save(stream, format='GIF')
            for data in [stream.getvalue(), b'not an image']:
                with self.assertRaises(ValidationError):
                    validator(SimpleUploadedFile('fake.png', data))

    def test_every_visible_form_field_has_constraint_help(self):
        for form_class in [RegistrationForm, CreateEvent, CreateGroup, CreateReportForm,
                           EditProfile, VerifyReportForm, SearchFriends]:
            for field in form_class():
                if not field.is_hidden:
                    with self.subTest(form=form_class.__name__, field=field.name):
                        self.assertTrue(field.help_text)

    def test_html_does_not_silently_strip_forbidden_control_characters(self):
        self.assertFalse(CreateGroup({'title': '\tValid title', 'description': ''}).is_valid())
        self.assertFalse(SearchFriends({'search': 'ab\n'}).is_valid())
        self.assertFalse(CreateGroup({'title': 'Valid title', 'description': 'Text\t'}).is_valid())

    def test_event_time_boundaries_in_html_and_json(self):
        now = timezone.now().replace(second=0, microsecond=0)
        base = dict(name='Valid title', description='Valid detailed description', category=0, format=1,
                    address='Test street 12', latitude=59, longitude=30)
        for offset, valid in [(timedelta(minutes=15), True), (timedelta(days=365), True),
                              (timedelta(minutes=15, seconds=-1), False),
                              (timedelta(days=365, seconds=1), False)]:
            start = now + offset
            data = {**base, 'starts_at': start.isoformat()}
            with self.subTest(offset=offset), patch('django.utils.timezone.now', return_value=now):
                html = CreateEvent({**data, 'type': 1, 'entertainment_type': 0})
                self.assertEqual(html.is_valid(), valid, html.errors)
                if valid:
                    _event_input(data)
                else:
                    with self.assertRaises(ValueError):
                        _event_input(data)
        start = now + timedelta(days=1)
        with self.assertRaises(ValueError):
            _event_input({**base, 'starts_at': start.isoformat(), 'ends_at': (start - timedelta(seconds=1)).isoformat()})


class DatabaseConstraintAuditTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username='owner', email='owner@example.test')
        self.other = User.objects.create_user(username='other', email='other@example.test')
        start = timezone.now() + timedelta(days=2)
        self.event = Event.objects.create(name='Valid event', description='Valid long event description',
            type=1, address='Test street 12', latitude=59, longitude=30, author=self.owner,
            starts_at=start, ends_at=start, start_day=start.date(), finish_day=start.date())
        self.group = UserGroups.objects.create(title='Valid group', founder=self.owner)

    def rejects(self, operation):
        with self.assertRaises(IntegrityError), transaction.atomic():
            operation()

    def test_event_checks_enforced_even_without_form_or_model_validation(self):
        for change in [dict(latitude=91), dict(latitude=-91), dict(longitude=181),
                       dict(longitude=-181), dict(type=2), dict(entertainment_type=7),
                       dict(finish_day=self.event.start_day - timedelta(days=1))]:
            with self.subTest(change=change):
                self.rejects(lambda: Event.objects.filter(pk=self.event.pk).update(**change))
        for latitude, longitude in [(-90, -180), (90, 180)]:
            Event.objects.filter(pk=self.event.pk).update(latitude=latitude, longitude=longitude)

    def test_radius_and_case_insensitive_unique_accounts(self):
        settings = UserSettings.objects.create(user=self.owner)
        for radius in [0, 101]:
            self.rejects(lambda: UserSettings.objects.filter(pk=settings.pk).update(search_radius_km=radius))
        self.rejects(lambda: User.objects.create(username='OWNER', email='third@example.test'))
        self.rejects(lambda: User.objects.create(username='third', email='OWNER@EXAMPLE.TEST'))

    def test_unique_relations_and_invitation_tokens(self):
        self.rejects(lambda: Friends.objects.create(from_user=self.owner, to_user=self.owner))
        factories = [
            lambda: Friends.objects.create(from_user=self.owner, to_user=self.other),
            lambda: EventParticipation.objects.create(event=self.event, user=self.owner, status='ORGANIZER'),
            lambda: GroupInvitation.objects.create(group=self.group, inviter=self.owner, invitee=self.other),
            lambda: GroupEventInvite.objects.create(group=self.group, event=self.event, author=self.owner),
        ]
        for factory in factories:
            factory()
            self.rejects(factory)
        self.rejects(lambda: UserGroups.objects.create(title='Another group', founder=self.owner, invite_token=self.group.invite_token))

    def test_reports_cannot_target_self_missing_or_deleted_object(self):
        data = dict(target_type='USER', target_id=self.owner.pk, category='OTHER', report_text='A valid detailed report comment')
        self.assertFalse(CreateReportForm(data, user=self.owner).is_valid())
        self.assertTrue(CreateReportForm({**data, 'target_id': self.other.pk}, user=self.owner).is_valid())
        self.assertFalse(CreateReportForm({**data, 'target_id': 999999}, user=self.owner).is_valid())
        self.event.deleted_at = timezone.now()
        self.event.save()
        self.assertFalse(CreateReportForm({**data, 'target_type': 'EVENT', 'target_id': self.event.pk}, user=self.owner).is_valid())

    def test_group_creation_limit_twenty(self):
        self.client.force_login(self.owner)
        UserGroups.objects.bulk_create([UserGroups(title=f'Group {i}', founder=self.owner) for i in range(18)])
        body = json.dumps({'title': 'New valid group'})
        self.assertEqual(self.client.post('/api/groups', body, content_type='application/json').status_code, 201)
        self.assertEqual(self.client.post('/api/groups', body, content_type='application/json').status_code, 409)

    def test_fiftieth_group_member_allowed_but_fifty_first_rejected(self):
        others = User.objects.bulk_create([User(username=f'member{i}', email=f'member{i}@example.test') for i in range(48)])
        self.group.members.add(self.owner, *others)
        invitation = GroupInvitation.objects.create(group=self.group, inviter=self.owner, invitee=self.other)
        self.client.force_login(self.other)
        response = self.client.post(f'/api/group-invitations/{invitation.pk}/accept')
        self.assertEqual(response.status_code, 200, response.content)
        extra = User.objects.create_user(username='extra', email='extra@example.test')
        invitation = GroupInvitation.objects.create(group=self.group, inviter=self.owner, invitee=extra)
        self.client.force_login(extra)
        self.assertEqual(self.client.post(f'/api/group-invitations/{invitation.pk}/accept').status_code, 409)

    def test_two_hundred_friends_limit(self):
        friends = User.objects.bulk_create([User(username=f'friend{i}', email=f'friend{i}@example.test') for i in range(199)])
        Friends.objects.bulk_create([Friends(from_user=self.owner, to_user=user, waiting=False) for user in friends])
        relation = Friends.objects.create(from_user=self.other, to_user=self.owner)
        self.client.force_login(self.owner)
        response = self.client.post(f'/api/friend-requests/{relation.pk}/accept')
        self.assertEqual(response.status_code, 200, response.content)
        extra = User.objects.create_user(username='extra', email='extra@example.test')
        relation = Friends.objects.create(from_user=extra, to_user=self.owner)
        response = self.client.post(f'/api/friend-requests/{relation.pk}/accept')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Friends.objects.filter(from_user=self.owner, waiting=False).count(), 200)

    def test_feed_filters_reject_invalid_boundaries(self):
        base = {'lat': 59, 'lon': 30, 'radius_km': 1}
        self.assertEqual(self.client.get('/api/feed', base).status_code, 200)
        self.assertEqual(self.client.get('/api/feed', {**base, 'radius_km': 100}).status_code, 200)
        for changes in [dict(lat=91), dict(lon=-181), dict(lat='nan'), dict(radius_km=0),
                        dict(radius_km=101), dict(radius_km='1.5'), dict(category=7),
                        dict(format=2), dict(sort='invalid'),
                        dict(date_from='2027-01-02', date_to='2027-01-01'),
                        dict(date_from='2027-01-01', date_to='2028-01-02')]:
            with self.subTest(changes=changes):
                self.assertEqual(self.client.get('/api/feed', {**base, **changes}).status_code, 400)


class SeedDataAuditTests(TestCase):
    def test_single_user_seed_and_every_generated_row_valid(self):
        owner = User.objects.create_user(username='realuser', email='real@example.test')
        for count in [1, 3, 50]:
            call_command('seed_demo_data', count=count, stdout=StringIO())
            self.assertTrue(User.objects.filter(pk=owner.pk).exists())
            for model in [User, UserSettings, Event, UserGroups, Friends, EventParticipation, Report]:
                for row in model.objects.all():
                    row.full_clean()
            for user in User.objects.filter(username__startswith='demo_user_'):
                self.assertLessEqual(user.members.count(), 20)
            for event in Event.objects.all():
                self.assertIsNotNone(event.starts_at)
                self.assertGreaterEqual(event.ends_at, event.starts_at)

    def test_invalid_seed_password_does_not_remove_existing_data(self):
        call_command('seed_demo_data', count=1, stdout=StringIO())
        with self.assertRaises(ValidationError):
            call_command('seed_demo_data', count=1, password='invalid', stdout=StringIO())
        self.assertEqual(User.objects.filter(username='demo_user_0001').count(), 1)
