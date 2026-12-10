"""Transactional event updates shared by HTML and JSON clients."""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from fine.models import Event, User
from fine.services.moderation import _invalidate


class EventUpdateError(ValidationError):
    def __init__(self, message, status=409, code='event_conflict'):
        super().__init__(message, code=code)
        self.status = status


def parse_version(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise EventUpdateError('Укажите версию мероприятия.', code='version_conflict')
    if isinstance(value, str) and (not value or len(value) > 10 or any(char not in '0123456789' for char in value)):
        raise EventUpdateError('Укажите версию мероприятия.', code='version_conflict')
    try:
        version = int(value)
    except ValueError:
        raise EventUpdateError('Укажите версию мероприятия.', code='version_conflict')
    if not 1 <= version <= 2147483647:
        raise EventUpdateError('Укажите версию мероприятия.', code='version_conflict')
    return version


@transaction.atomic
def update_event(user, event_id, changes, expected_version):
    actor = User.objects.select_for_update().get(pk=user.pk)
    if actor.is_blocked or not actor.is_active or actor.session_version != user.session_version:
        raise EventUpdateError('Учётная запись заблокирована или сеанс завершён.', 403, 'account_blocked')
    event = Event.objects.select_for_update().filter(pk=event_id, status=True, deleted_at__isnull=True).first()
    if event is None:
        raise EventUpdateError('Мероприятие недоступно.', 404, 'not_found')
    if event.author_id != actor.pk:
        raise EventUpdateError('Недостаточно прав.', 403, 'forbidden')
    now = timezone.now()
    if event.effective_starts_at <= now:
        raise EventUpdateError('Начавшееся мероприятие нельзя изменить.', code='event_started')
    if parse_version(expected_version) != event.version:
        raise EventUpdateError('Мероприятие изменилось. Обновите страницу и повторите изменения.', code='version_conflict')

    starts = changes.get('starts_at', event.starts_at)
    if starts != event.starts_at and not now + timedelta(minutes=15) <= starts <= now + timedelta(days=365):
        raise EventUpdateError('Начало должно быть через 15 минут – 365 дней.', 400, 'invalid_start')
    allowed_fields = {
        'name', 'description', 'entertainment_type', 'type', 'address',
        'latitude', 'longitude', 'starts_at', 'ends_at', 'start_day', 'finish_day', 'cover',
    }
    fields = allowed_fields.intersection(changes)
    for field in fields:
        setattr(event, field, changes[field])
    event.version += 1
    event.save(update_fields=[*fields, 'version', 'updated_at'])
    transaction.on_commit(_invalidate)
    return event
