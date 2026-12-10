from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from fine.models import Event, EventParticipation, Friends, GroupInvitation, GroupEventInvite, User, UserGroups
from fine.services.moderation import _invalidate


def active_event(token):
    return Event.objects.filter(invite_token=token, status=True, deleted_at__isnull=True).first()


@transaction.atomic
def redeem_event(user, token):
    User.objects.select_for_update().get(pk=user.pk)
    event = Event.objects.select_for_update().filter(invite_token=token, status=True, deleted_at__isnull=True).first()
    if not event:
        raise ValidationError('Мероприятие недоступно')
    if event.type == Event.Type.CLOSE and event.author_id != user.pk:
        EventParticipation.objects.get_or_create(event=event, user=user, defaults={'status': 'INVITED'})
    return event


@transaction.atomic
def accept_group(user, group_id, invitation_id=None):
    User.objects.select_for_update().get(pk=user.pk)
    group = UserGroups.objects.select_for_update().filter(pk=group_id, deleted_at__isnull=True).first()
    if not group:
        raise ValidationError('Группа недоступна')
    invitation = None
    if invitation_id:
        invitation = GroupInvitation.objects.filter(pk=invitation_id, group=group, invitee=user, accepted_at__isnull=True).first()
        if not invitation:
            raise PermissionDenied('Приглашение недоступно')
    if group.founder_id == user.pk or group.members.filter(pk=user.pk).exists():
        return group
    if group.members.exclude(pk=group.founder_id).count() + 1 >= 50:
        raise ValidationError('В группе уже 50 участников')
    if UserGroups.objects.filter(Q(founder=user) | Q(members=user), deleted_at__isnull=True).distinct().count() >= 20:
        raise ValidationError('Достигнут лимит 20 групп')
    group.members.add(user)
    if invitation:
        invitation.accepted_at = timezone.now()
        invitation.save(update_fields=['accepted_at'])
    transaction.on_commit(_invalidate)
    return group


@transaction.atomic
def invite_to_group(user, group_id, invitee_id):
    group = UserGroups.objects.select_for_update().get(pk=group_id, founder=user, deleted_at__isnull=True)
    if not Friends.objects.filter(from_user=user, to_user_id=invitee_id, waiting=False).exists():
        raise ValidationError('Приглашать можно только друзей')
    if group.founder_id == int(invitee_id) or group.members.filter(pk=invitee_id).exists():
        raise ValidationError('Пользователь уже состоит в группе')
    invitation, _ = GroupInvitation.objects.update_or_create(group=group, invitee_id=invitee_id, defaults={'inviter': user, 'accepted_at': None})
    transaction.on_commit(_invalidate)
    return invitation


@transaction.atomic
def share_event(user, event_id, group_id):
    group = UserGroups.objects.select_for_update().filter(pk=group_id, deleted_at__isnull=True).first()
    event = Event.objects.filter(pk=event_id, status=True, deleted_at__isnull=True).first()
    if not group or not event:
        raise ValidationError('Группа или мероприятие недоступны')
    if group.founder_id != user.pk and not group.members.filter(pk=user.pk).exists():
        raise PermissionDenied('Нет доступа к группе')
    if event.author_id != user.pk and not event.participations.filter(user=user, status='JOINED').exists():
        raise PermissionDenied('Делиться приглашением может только организатор или участник')
    GroupEventInvite.objects.get_or_create(group=group, event=event, defaults={'author': user})
    transaction.on_commit(_invalidate)
    return event
