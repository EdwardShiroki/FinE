import json
from datetime import timedelta
from unittest.mock import patch
from unittest import skipUnless
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.test import Client, TestCase, TransactionTestCase
from django.db import connection, connections
from django.utils import timezone

from fine.models import Event, EventParticipation, Friends, Notification, Report, User, UserGroups
from fine.services.moderation import ModerationError, resolve_report, unblock_user


class ModerationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.moderator = User.objects.create_user(username='moderator', email='mod@example.test', password='Mod2026!', role=User.Role.MODERATOR)
        self.author = User.objects.create_user(username='author', email='author@example.test', password='Author2026!')
        self.target = User.objects.create_user(username='target', email='target@example.test', password='Target2026!')
        self.member = User.objects.create_user(username='member', email='member@example.test')
        start = timezone.now() + timedelta(days=2)
        self.event = Event.objects.create(author=self.target, name='Test event', description='A valid long event description', type=1, address='Test street 12',
            latitude=59, longitude=30, starts_at=start, ends_at=start, start_day=start.date(), finish_day=start.date())
        EventParticipation.objects.create(event=self.event, user=self.target, status='ORGANIZER')
        EventParticipation.objects.create(event=self.event, user=self.member, status='JOINED')
        EventParticipation.objects.create(event=self.event, user=self.author, status='INVITED')
        self.report = self.make_report()
        self.client.force_login(self.moderator)

    def make_report(self, user=False):
        return Report.objects.create(author=self.author, report_text='Please check this reported content', category='RULES',
            target_type='USER' if user else 'EVENT', target_user=self.target if user else None, target_event=None if user else self.event)

    def post_action(self, action, report=None, **kwargs):
        return self.client.post(f'/api/moderation/reports/{(report or self.report).pk}/action',
            json.dumps({'action': action, **kwargs}), content_type='application/json')

    def test_moderator_menu_and_all_pages_work_without_superuser(self):
        self.assertFalse(self.moderator.is_superuser)
        for path in ['/moderation/', f'/moderation/reports/{self.report.pk}/', '/moderation/users/',
                     '/reports/unverifed_reports', f'/reports/verify/report/{self.report.pk}']:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertContains(response, 'Кабинет модератора')
        response = self.client.get('/menu/')
        self.assertContains(response, 'href="/moderation/"')
        self.assertContains(response, 'Модерация')

    def test_regular_user_and_guest_cannot_moderate(self):
        self.client.force_login(self.author)
        for path in ['/moderation/', '/moderation/users/', f'/moderation/reports/{self.report.pk}/']:
            self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.post_action('delete_event', confirmed=True).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get('/moderation/').status_code, 302)
        self.assertEqual(self.post_action('reject').status_code, 401)
        self.report.refresh_from_db()
        self.assertEqual(self.report.moderation_status, 'NEW')

    def test_reject_only_changes_report_and_records_decision(self):
        response = self.post_action('reject', comment='Не подтвердилось')
        self.assertEqual(response.status_code, 200, response.content)
        self.report.refresh_from_db()
        self.event.refresh_from_db()
        self.assertEqual(self.report.moderation_status, 'REJECTED')
        self.assertEqual(self.report.moderator_id, self.moderator.pk)
        self.assertEqual(self.report.moderation_action, 'reject')
        self.assertEqual(self.report.answer_text, 'Не подтвердилось')
        self.assertIsNotNone(self.report.closed_at)
        self.assertTrue(self.event.status)
        self.assertFalse(Notification.objects.exists())

    def test_delete_requires_explicit_boolean_confirmation(self):
        for value in [False, 'true', 1, None]:
            self.assertEqual(self.post_action('delete_event', confirmed=value).status_code, 400)
        self.event.refresh_from_db()
        self.assertFalse(self.event.is_deleted)
        self.assertFalse(Notification.objects.exists())

    def test_delete_notifies_joined_and_organizer_only_and_revokes_link(self):
        token = self.event.invite_token
        response = self.post_action('delete_event', confirmed=True, comment='Нарушение правил')
        self.assertEqual(response.status_code, 200, response.content)
        self.event.refresh_from_db()
        self.assertTrue(self.event.is_deleted)
        self.assertNotEqual(self.event.invite_token, token)
        self.assertEqual(set(Notification.objects.values_list('recipient_id', flat=True)), {self.target.pk, self.member.pk})
        self.assertTrue(all(n.deleted_by_moderator and n.reason == 'Нарушение правил' and n.event_title == 'Test event' for n in Notification.objects.all()))
        self.assertEqual(self.client.get(f'/api/events/{self.event.pk}').status_code, 404)
        self.assertEqual(self.client.get(f'/api/invites/events/{token}').status_code, 404)
        self.assertNotContains(self.client.get(f'/profile/{self.target.pk}'), 'Test event')
        self.assertNotContains(self.client.get('/menu/'), 'Test event')
        self.assertNotContains(self.client.get('/'), 'Test event')
        self.client.force_login(self.member)
        notification_page = self.client.get('/notifications/')
        self.assertContains(notification_page, 'Модератор')
        self.assertContains(notification_page, 'Нарушение правил')
        self.report.refresh_from_db()
        self.assertEqual(self.report.moderation_status, 'RESOLVED')

    def test_repeated_resolution_and_second_report_do_not_duplicate_notifications(self):
        second = self.make_report()
        self.assertEqual(self.post_action('delete_event', confirmed=True).status_code, 200)
        self.assertEqual(self.post_action('delete_event', confirmed=True).status_code, 409)
        response = self.post_action('delete_event', report=second, confirmed=True)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['error']['code'], 'target_already_unavailable')
        self.assertEqual(Notification.objects.count(), 2)
        second.refresh_from_db()
        self.assertEqual(second.moderation_status, 'NEW')
        self.assertEqual(self.post_action('reject', report=second).status_code, 200)

    def test_wrong_action_target_and_unknown_action_rejected(self):
        self.assertEqual(self.post_action('block_user', confirmed=True).status_code, 409)
        self.assertEqual(self.post_action('unknown').status_code, 400)
        report = self.make_report(user=True)
        self.assertEqual(self.post_action('delete_event', report=report, confirmed=True).status_code, 409)

    def test_moderator_cannot_edit_or_delete_other_events_outside_report_resolution(self):
        path = f'/api/events/{self.event.pk}'
        self.assertEqual(self.client.patch(path, json.dumps({'name': 'Changed title'}), content_type='application/json').status_code, 403)
        self.assertEqual(self.client.delete(path, json.dumps({'confirmed': True}), content_type='application/json').status_code, 403)

    def test_comment_boundaries_and_controls(self):
        for comment in ['x' * 501, 'bad\tcomment', 'bad\x00comment', 123, None]:
            with self.subTest(comment=comment):
                self.assertEqual(self.post_action('reject', comment=comment).status_code, 400)
        self.assertEqual(self.post_action('reject', comment='x' * 500).status_code, 200)

    def test_block_revokes_all_sessions_preserves_data_and_unblock_requires_new_login(self):
        report = self.make_report(user=True)
        browsers = [Client(), Client()]
        for browser in browsers:
            self.assertTrue(browser.login(username='target', password='Target2026!'))
        old_keys = [b.session.session_key for b in browsers]
        group = UserGroups.objects.create(title='Target group', founder=self.target)
        Friends.objects.create(from_user=self.target, to_user=self.author, waiting=False)
        response = self.post_action('block_user', report=report, confirmed=True)
        self.assertEqual(response.status_code, 200, response.content)
        self.target.refresh_from_db()
        self.assertTrue(self.target.is_blocked)
        self.assertEqual(self.target.session_version, 2)
        self.assertFalse(Session.objects.filter(session_key__in=old_keys).exists())
        self.assertTrue(UserGroups.objects.filter(pk=group.pk).exists())
        self.assertTrue(Friends.objects.filter(from_user=self.target).exists())
        self.assertTrue(Event.objects.filter(pk=self.event.pk, status=True).exists())
        self.assertEqual(self.event.participations.count(), 3)
        blocked_login = Client().post('/api/auth/login', json.dumps({'username': 'target', 'password': 'Target2026!'}), content_type='application/json')
        self.assertEqual(blocked_login.status_code, 403)
        unblock_user(self.moderator.pk, self.target.pk)
        for browser in browsers:
            self.assertEqual(browser.get('/api/profile/me').status_code, 401)
        self.assertTrue(Client().login(username='target', password='Target2026!'))
        self.assertFalse(Session.objects.filter(session_key__in=old_keys).exists())

    def test_block_already_blocked_and_self_block_rejected(self):
        report = self.make_report(user=True)
        self.target.is_blocked = True
        self.target.save()
        self.assertEqual(self.post_action('block_user', report=report, confirmed=True).status_code, 409)
        report.target_user = self.moderator
        report.save()
        self.assertEqual(self.post_action('block_user', report=report, confirmed=True).status_code, 409)

    def test_html_decision_confirmation_validation_and_completed_readonly(self):
        path = f'/moderation/reports/{self.report.pk}/'
        response = self.client.post(path, {'action': 'delete_event', 'comment': 'Reason'})
        self.assertContains(response, 'Необходимо явно подтвердить')
        self.event.refresh_from_db()
        self.assertFalse(self.event.is_deleted)
        response = self.client.post(path, {'action': 'reject', 'comment': '<script>alert(1)</script>'}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Решение сохранено')
        self.assertNotContains(response, 'id="moderation-decision-form"')
        self.assertContains(response, '&lt;script&gt;alert(1)&lt;/script&gt;')

    def test_html_unblock_and_list_search(self):
        self.target.is_blocked = True
        self.target.save()
        response = self.client.get('/moderation/users/', {'q': 'target'})
        self.assertContains(response, '@target')
        self.client.post('/moderation/users/', {'user_id': self.target.pk})
        self.target.refresh_from_db()
        self.assertTrue(self.target.is_blocked)
        self.client.post('/moderation/users/', {'user_id': self.target.pk, 'confirmed': 'on'})
        self.target.refresh_from_db()
        self.assertFalse(self.target.is_blocked)

    def test_filters_and_detail_api_include_required_fields(self):
        self.assertEqual(self.client.get('/moderation/', {'status': 'BAD'}).status_code, 400)
        self.assertEqual(self.client.get('/api/moderation/reports', {'status': 'BAD'}).status_code, 400)
        data = self.client.get(f'/api/moderation/reports/{self.report.pk}').json()
        self.assertTrue({'id', 'author', 'target', 'category', 'comment', 'created_at', 'status', 'moderator', 'action', 'moderator_comment', 'resolved_at'} <= data.keys())
        self.assertContains(self.client.get('/moderation/', {'status': 'REJECTED'}), 'Жалоб не найдено')

    def test_failure_rolls_back_all_business_changes(self):
        with patch('fine.services.moderation.Notification.objects.bulk_create', side_effect=RuntimeError('storage failure')):
            with self.assertRaises(RuntimeError):
                resolve_report(self.moderator.pk, self.report.pk, 'delete_event', confirmed=True)
        self.report.refresh_from_db()
        self.event.refresh_from_db()
        self.assertEqual(self.report.moderation_status, 'NEW')
        self.assertFalse(self.event.is_deleted)
        self.assertFalse(Notification.objects.exists())

    def test_csrf_is_required_for_html_and_api(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.moderator)
        self.assertEqual(client.post(f'/moderation/reports/{self.report.pk}/', {'action': 'reject'}).status_code, 403)
        self.assertEqual(client.post(f'/api/moderation/reports/{self.report.pk}/action', json.dumps({'action': 'reject'}), content_type='application/json').status_code, 403)

    def test_pagination_and_type_filter(self):
        for _ in range(21):
            self.make_report(user=True)
        response = self.client.get('/moderation/', {'target_type': 'USER', 'status': 'NEW'})
        self.assertContains(response, 'Страница 1 из 2')
        self.assertEqual(len(response.context['page_obj']), 20)
        self.assertNotContains(response, 'Test event')
        response = self.client.get('/moderation/', {'target_type': 'USER', 'page': 2})
        self.assertEqual(len(response.context['page_obj']), 1)

    def test_blocked_users_api_has_no_credentials_or_sessions(self):
        self.target.is_blocked = True
        self.target.save()
        response = self.client.get('/api/moderation/users', {'q': 'target'})
        self.assertEqual(response.status_code, 200)
        items = response.json()['items']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['id'], self.target.pk)
        self.assertFalse({'password', 'session_version', 'email'} & items[0].keys())


@skipUnless(connection.vendor == 'postgresql', 'Concurrency checks require PostgreSQL row locks')
class ModerationConcurrencyTests(TransactionTestCase):
    def setUp(self):
        cache.clear()
        self.mods = [User.objects.create_user(username=f'mod{i}', email=f'mod{i}@example.test', role='MODERATOR') for i in range(2)]
        self.author = User.objects.create_user(username='author', email='author@example.test')

    def parallel(self, operations):
        barrier = Barrier(2)
        def run(operation):
            connections.close_all()
            try:
                barrier.wait(timeout=10)
                operation()
                return 200
            except ModerationError as exc:
                return exc.status
            finally:
                connections.close_all()
        with patch('fine.services.moderation._invalidate'), ThreadPoolExecutor(max_workers=2) as pool:
            return sorted(pool.map(run, operations))

    def test_two_reports_for_one_event_only_notify_once(self):
        start = timezone.now() + timedelta(days=2)
        event = Event.objects.create(author=self.author, name='Concurrent event', description='A valid event description', type=1,
            address='Test street 12', latitude=59, longitude=30, starts_at=start, ends_at=start, start_day=start.date(), finish_day=start.date())
        reports = [Report.objects.create(author=self.author, report_text='A valid detailed report comment', target_type='EVENT', target_event=event) for _ in range(2)]
        operations = [lambda i=i: resolve_report(self.mods[i].pk, reports[i].pk, 'delete_event', confirmed=True) for i in range(2)]
        self.assertEqual(self.parallel(operations), [200, 409])
        self.assertEqual(Notification.objects.count(), 1)
        self.assertEqual(Report.objects.filter(moderation_status='RESOLVED').count(), 1)

    def test_two_moderators_blocking_each_other_do_not_deadlock(self):
        reports = [Report.objects.create(author=self.author, report_text='A valid detailed report comment', target_type='USER', target_user=self.mods[1-i]) for i in range(2)]
        operations = [lambda i=i: resolve_report(self.mods[i].pk, reports[i].pk, 'block_user', confirmed=True) for i in range(2)]
        self.assertEqual(self.parallel(operations), [200, 403])
        self.assertEqual(User.objects.filter(is_blocked=True).count(), 1)
