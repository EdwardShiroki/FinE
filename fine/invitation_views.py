from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from fine.models import UserGroups
from fine.services import invitations
from fine.views import get_context


@never_cache
@require_http_methods(['GET'])
def event_link(request, token):
    if not invitations.active_event(token):
        return render(request, 'pages/invitations/unavailable.html', {**get_context(request, 'Приглашение'), 'unavailable': 'Мероприятие недоступно'}, status=404)
    request.session['pending_event_invite'] = token
    return redirect('continue_invitation')


@never_cache
@require_http_methods(['GET', 'POST'])
def continue_invitation(request):
    token = request.session.get('pending_event_invite')
    event = invitations.active_event(token) if token else None
    if not event:
        request.session.pop('pending_event_invite', None)
        return render(request, 'pages/invitations/unavailable.html', {**get_context(request, 'Приглашение'), 'unavailable': 'Мероприятие недоступно'}, status=404)
    if request.method == 'POST' and request.user.is_authenticated:
        try:
            event = invitations.redeem_event(request.user, token)
        except ValidationError:
            return render(request, 'pages/invitations/unavailable.html', {**get_context(request, 'Приглашение'), 'unavailable': 'Мероприятие недоступно'}, status=404)
        request.session.pop('pending_event_invite', None)
        return redirect('event', event_id=event.pk)
    return render(request, 'pages/invitations/event.html', {**get_context(request, 'Приглашение'), 'invited_event': event})


@never_cache
@require_http_methods(['GET', 'POST'])
def group_link(request, token):
    group = UserGroups.objects.filter(invite_token=token, deleted_at__isnull=True).first()
    if not group:
        return render(request, 'pages/invitations/unavailable.html', {**get_context(request, 'Приглашение'), 'unavailable': 'Группа недоступна'}, status=404)
    if not request.user.is_authenticated:
        request.session['pending_group_invite'] = token
    if request.method == 'POST' and request.user.is_authenticated:
        try:
            invitations.accept_group(request.user, group.pk)
        except ValidationError as exc:
            messages.error(request, '; '.join(exc.messages))
        else:
            request.session.pop('pending_group_invite', None)
            return redirect('group', group_id=group.pk)
    return render(request, 'pages/invitations/group.html', {**get_context(request, 'Приглашение в группу'), 'invited_group': group})
