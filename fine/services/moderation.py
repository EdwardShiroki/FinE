"""Shared transactional moderation rules for HTML and JSON clients."""
from asgiref.sync import async_to_sync
from importlib import import_module
from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import transaction
from django.utils import timezone

from fine import validators
from fine.cache_utils import invalidate_route_caches
from fine.models import Event, Notification, Report, User, new_token


class ModerationError(Exception):
    def __init__(self, message, status=409, code='conflict'):
        super().__init__(message)
        self.status, self.code = status, code


def _actor(users, actor_id):
    actor = users.get(actor_id)
    if not actor or not actor.is_active or actor.is_blocked or not actor.is_moderator:
        raise ModerationError('Недостаточно прав для модерации.', 403, 'forbidden')
    return actor


def _invalidate():
    async_to_sync(invalidate_route_caches)(
        'menu', 'feed', 'profile', 'event', 'notifications', 'my_reports',
        'report', 'verify_report', 'unverifed_reports',
        'groups', 'group', 'add_to_group', 'remove_from_the_group', 'friends', 'search_friends',
    )


def _revoke_sessions(user_id):
    ids = [s.session_key for s in Session.objects.filter(expire_date__gt=timezone.now()).iterator()
           if s.get_decoded().get('_auth_user_id') == str(user_id)]
    store = import_module(settings.SESSION_ENGINE).SessionStore
    for key in ids:
        # cached_db must invalidate Redis too, not only the SQL session row.
        store(session_key=key).delete()


@transaction.atomic
def resolve_report(actor_id, report_id, action, comment='', confirmed=False):
    if not isinstance(comment, str):
        raise ModerationError('Комментарий должен быть текстом.', 400, 'invalid_comment')
    comment = comment.strip(' ')
    validators.moderator_comment(comment)
    snapshot = Report.objects.filter(pk=report_id).values('target_user_id', 'target_event_id').first()
    if snapshot is None:
        raise ModerationError('Жалоба не найдена.', 404, 'not_found')
    # Stable user-lock order also handles two moderators blocking each other.
    ids = {actor_id, snapshot['target_user_id']} - {None}
    users = {u.pk: u for u in User.objects.select_for_update().filter(pk__in=ids).order_by('pk')}
    actor = _actor(users, actor_id)
    event = Event.objects.select_for_update().filter(pk=snapshot['target_event_id']).first() if snapshot['target_event_id'] else None
    report = Report.objects.select_for_update().get(pk=report_id)
    if report.moderation_status != Report.Status.NEW or report.type == Report.Type.CLOSE:
        raise ModerationError('По этой жалобе уже принято решение.', code='already_resolved')
    if action not in ('reject', 'delete_event', 'block_user'):
        raise ModerationError('Неизвестное действие.', 400, 'invalid_action')
    if action == 'delete_event' and (report.target_type != Report.TargetType.EVENT or not event):
        raise ModerationError('Удаление доступно только для жалобы на мероприятие.', code='action_target_mismatch')
    if action == 'block_user' and (report.target_type != Report.TargetType.USER or not report.target_user_id):
        raise ModerationError('Блокировка доступна только для жалобы на пользователя.', code='action_target_mismatch')
    if action != 'reject' and confirmed is not True:
        raise ModerationError('Подтвердите удаление мероприятия или блокировку пользователя.', 400, 'confirmation_required')
    now = timezone.now()
    if action == 'delete_event':
        if event.is_deleted:
            raise ModerationError('Мероприятие уже удалено. Повторное удаление недоступно.', code='target_already_unavailable')
        recipients = set(event.participations.filter(status='JOINED').values_list('user_id', flat=True)) | {event.author_id}
        Notification.objects.bulk_create([
            Notification(recipient_id=pk, kind=Notification.Kind.EVENT_DELETED,
                         event_title=event.name, event_starts_at=event.effective_starts_at,
                         deleted_by_moderator=True, reason=comment) for pk in recipients
        ])
        event.status, event.deleted_at, event.invite_token = False, now, new_token()
        event.version += 1
        event.save(update_fields=['status', 'deleted_at', 'invite_token', 'version', 'updated_at'])
    elif action == 'block_user':
        target = users[report.target_user_id]
        if target.pk == actor.pk:
            raise ModerationError('Нельзя заблокировать самого себя.', code='self_block')
        if target.is_blocked:
            raise ModerationError('Пользователь уже заблокирован.', code='target_already_unavailable')
        target.is_blocked = True
        target.session_version += 1
        target.save(update_fields=['is_blocked', 'session_version'])
        _revoke_sessions(target.pk)
    report.moderation_status = Report.Status.REJECTED if action == 'reject' else Report.Status.RESOLVED
    report.moderator, report.answer_text = actor, comment
    report.closed_at, report.type, report.moderation_action = now, Report.Type.CLOSE, action
    report.save(update_fields=['moderation_status', 'moderator', 'answer_text', 'closed_at', 'type', 'moderation_action'])
    transaction.on_commit(_invalidate)
    return report


@transaction.atomic
def unblock_user(actor_id, user_id):
    users = {u.pk: u for u in User.objects.select_for_update().filter(pk__in={actor_id, user_id}).order_by('pk')}
    _actor(users, actor_id)
    target = users.get(user_id)
    if not target or not target.is_blocked:
        raise ModerationError('Заблокированный пользователь не найден.', 404, 'not_found')
    target.is_blocked = False
    target.save(update_fields=['is_blocked'])
    transaction.on_commit(_invalidate)
    return target
