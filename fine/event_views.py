from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError, PermissionDenied
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from fine.models import Event, User, UserGroups
from fine.services import participation, invitations
from fine.views import get_context


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def detail(request, event_id):
    event = Event.objects.select_related('author').filter(pk=event_id, status=True, deleted_at__isnull=True).first()
    if not event:
        return render(request, 'pages/invitations/unavailable.html', {**get_context(request, 'Мероприятие'), 'unavailable': 'Мероприятие недоступно'}, status=404)
    if request.method == 'POST':
        try:
            action = request.POST.get('action')
            if action == 'share_group':
                invitations.share_event(request.user, event.pk, int(request.POST.get('group_id', '')))
                messages.success(request, 'Приглашение опубликовано в группе. Участники должны подтвердить участие самостоятельно.')
            else:
                participation.act(request.user, event.pk, action, request.POST.get('confirmed') == 'on')
                if action == 'delete':
                    return redirect('feed')
        except (ValidationError, PermissionDenied, ValueError, Event.DoesNotExist) as exc:
            messages.error(request, '; '.join(exc.messages) if isinstance(exc, ValidationError) else str(exc))
        return redirect('event', event_id=event.pk)
    status = 'ORGANIZER' if event.author_id == request.user.pk else event.participations.filter(user=request.user).values_list('status', flat=True).first()
    people = User.objects.filter(Q(pk=event.author_id) | Q(event_participations__event=event, event_participations__status__in=['JOINED', 'ORGANIZER'])).distinct().order_by('username')
    context = get_context(request, event.name)
    context.update(event=event, people=people, participant_count=people.count(), participation_status=status,
                   participation_label={'ORGANIZER': 'Организатор', 'JOINED': 'Участвует', 'INVITED': 'Приглашён'}.get(status, 'Не участвует'),
                   can_share=status in ('JOINED', 'ORGANIZER'), before_start=event.effective_starts_at > timezone.now())
    if context['can_share']:
        context['invite_url'] = request.build_absolute_uri(reverse('event_invitation', args=[event.invite_token]))
        context['share_groups'] = UserGroups.objects.filter(Q(founder=request.user) | Q(members=request.user), deleted_at__isnull=True).distinct()
    return render(request, 'pages/main/event.html', context)
