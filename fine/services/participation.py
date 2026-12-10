from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from fine.models import Event, EventParticipation, Notification, User, new_token
from fine.services.moderation import _invalidate


@transaction.atomic
def act(user, event_id, action, confirmed=False):
    actor = User.objects.select_for_update().get(pk=user.pk)
    if actor.is_blocked or not actor.is_active or actor.session_version != user.session_version:
        raise PermissionDenied('Учётная запись заблокирована')
    event = Event.objects.select_for_update().filter(pk=event_id, status=True, deleted_at__isnull=True).first()
    if not event:
        raise Event.DoesNotExist('Мероприятие недоступно')
    if action == 'delete':
        if event.author_id != user.pk:
            raise PermissionDenied('Удалить мероприятие может только организатор')
        if not confirmed:
            raise ValidationError('Подтвердите удаление мероприятия')
        recipients = set(event.participations.filter(status='JOINED').exclude(user_id=event.author_id).values_list('user_id', flat=True))
        Notification.objects.bulk_create([Notification(recipient_id=pk, kind='EVENT_DELETED', event_title=event.name, event_starts_at=event.effective_starts_at) for pk in recipients])
        event.status, event.deleted_at, event.invite_token = False, timezone.now(), new_token()
        event.version += 1
        event.save(update_fields=['status', 'deleted_at', 'invite_token', 'version', 'updated_at'])
    else:
        if event.author_id == user.pk:
            raise ValidationError('Организатор не может изменить свой статус участия')
        if timezone.now() >= event.effective_starts_at:
            raise ValidationError('Мероприятие уже началось')
        part = event.participations.filter(user=user).first()
        if action == 'join':
            if event.type == Event.Type.CLOSE and (not part or part.status not in ('INVITED', 'JOINED')):
                raise ValidationError('Требуется приглашение')
            EventParticipation.objects.update_or_create(event=event, user=user, defaults={'status': 'JOINED'})
            event.members.add(user)
        elif action == 'leave':
            event.participations.filter(user=user).exclude(status='ORGANIZER').delete()
            event.members.remove(user)
        else:
            raise ValidationError('Неизвестное действие')
    transaction.on_commit(_invalidate)
    return event
