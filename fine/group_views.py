from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from fine.models import GroupInvitation, UserGroups
from fine.services import invitations
from fine.services.moderation import _invalidate
from fine.views import get_context


def decorate(group, user):
    group.member_count = group.members.exclude(pk=group.founder_id).count() + 1
    group.viewer_role = 'Владелец' if group.founder_id == user.pk else 'Участник'
    return group


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def listing(request):
    if request.method == 'POST':
        invitation = get_object_or_404(GroupInvitation, pk=request.POST.get('invitation_id'), invitee=request.user, accepted_at__isnull=True)
        try:
            invitations.accept_group(request.user, invitation.group_id, invitation.pk)
        except ValidationError as exc:
            messages.error(request, '; '.join(exc.messages))
        else:
            messages.success(request, 'Вы вступили в группу.')
        return redirect('groups')
    groups = UserGroups.objects.filter(Q(founder=request.user) | Q(members=request.user), deleted_at__isnull=True).distinct().select_related('founder').order_by('title')
    context = get_context(request, 'Группы', reverse('groups'))
    context.update(groups=[decorate(g, request.user) for g in groups],
                   invitations=GroupInvitation.objects.filter(invitee=request.user, accepted_at__isnull=True, group__deleted_at__isnull=True).select_related('group', 'inviter'))
    return render(request, 'pages/groups/user_groups.html', context)


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def detail(request, group_id):
    group = get_object_or_404(UserGroups.objects.select_related('founder'), pk=group_id, deleted_at__isnull=True)
    owner = group.founder_id == request.user.pk
    if not owner and not group.members.filter(pk=request.user.pk).exists():
        raise PermissionDenied('Нет доступа к группе')
    if request.method == 'POST':
        if request.POST.get('del') == 'del':
            if not owner:
                raise PermissionDenied('Удалить группу может только владелец')
            group.deleted_at = timezone.now()
            group.save(update_fields=['deleted_at'])
            group.members.clear()
        elif request.POST.get('del') == 'user':
            if owner:
                raise PermissionDenied('Владелец не может выйти из группы')
            group.members.remove(request.user)
        else:
            return redirect('group', group_id=group.pk)
        _invalidate()
        return redirect('groups')
    context = get_context(request, group.title)
    context.update(group=decorate(group, request.user), users=group.members.exclude(pk=group.founder_id),
                   event_invitations=group.event_invitations.filter(event__status=True, event__deleted_at__isnull=True).select_related('event', 'author'))
    if owner:
        context['invite_url'] = request.build_absolute_uri(reverse('group_invitation', args=[group.invite_token]))
    return render(request, 'pages/groups/group.html', context)
