from functools import wraps

from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from fine.forms import ModerationDecisionForm
from fine.models import Report, User
from fine.services.moderation import ModerationError, resolve_report, unblock_user
from fine.views import get_context


def moderator_page(view):
    @wraps(view)
    @never_cache
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), reverse('login'))
        if request.user.is_blocked or not request.user.is_moderator:
            return HttpResponseForbidden('Этот раздел доступен только модераторам.')
        return view(request, *args, **kwargs)
    return wrapped


def _context(request, title):
    return get_context(request, title, reverse('moderation_reports'))


def _page(request, queryset):
    params = request.GET.copy()
    params.pop('page', None)
    return {'page_obj': Paginator(queryset, 20).get_page(request.GET.get('page')), 'page_query': params.urlencode()}


@moderator_page
@require_http_methods(['GET'])
def reports(request):
    status = request.GET.get('status', 'NEW')
    target_type = request.GET.get('target_type', '')
    context = _context(request, 'Модерация — жалобы')
    queryset = Report.objects.select_related('author', 'target_user', 'target_event', 'moderator').order_by('-created_at', '-pk')
    if status and status not in Report.Status.values or target_type and target_type not in Report.TargetType.values:
        return render(request, 'pages/moderation/reports.html', {**context, 'filter_error': 'Недопустимый статус или тип объекта.'}, status=400)
    context['counts'] = Report.objects.aggregate(new=Count('pk', filter=Q(moderation_status='NEW')), rejected=Count('pk', filter=Q(moderation_status='REJECTED')), resolved=Count('pk', filter=Q(moderation_status='RESOLVED')))
    if status:
        queryset = queryset.filter(moderation_status=status)
    if target_type:
        queryset = queryset.filter(target_type=target_type)
    context.update(_page(request, queryset), status=status, target_type=target_type, statuses=Report.Status.choices, target_types=Report.TargetType.choices)
    return render(request, 'pages/moderation/reports.html', context)


@moderator_page
@require_http_methods(['GET', 'POST'])
def report_detail(request, report_id):
    report = get_object_or_404(Report.objects.select_related('author', 'target_user', 'target_event', 'moderator'), pk=report_id)
    form = ModerationDecisionForm(request.POST if request.method == 'POST' else None, report=report)
    status = 200
    if request.method == 'POST' and form.is_valid():
        try:
            resolve_report(request.user.pk, report.pk, **form.cleaned_data)
        except ModerationError as exc:
            form.add_error(None, str(exc))
            status = exc.status
        else:
            messages.success(request, 'Решение сохранено.')
            return redirect('moderation_report', report_id=report.pk)
    report.refresh_from_db()
    context = _context(request, f'Модерация — жалоба №{report.pk}')
    context.update(report=report, form=form, can_resolve=report.moderation_status == 'NEW' and report.type != Report.Type.CLOSE)
    return render(request, 'pages/moderation/report.html', context, status=status)


@moderator_page
@require_http_methods(['GET', 'POST'])
def users(request):
    if request.method == 'POST':
        try:
            user_id = int(request.POST.get('user_id', ''))
            if request.POST.get('confirmed') != 'on':
                raise ModerationError('Подтвердите разблокировку пользователя.', 400)
            unblock_user(request.user.pk, user_id)
        except (ValueError, ModerationError) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, 'Пользователь разблокирован. Старые сеансы не восстановлены; необходим новый вход.')
        return redirect('moderation_users')
    query = request.GET.get('q', '').strip(' ')[:30]
    queryset = User.objects.filter(is_blocked=True).order_by('username', 'pk')
    if query:
        queryset = queryset.filter(Q(username__icontains=query) | Q(first_name__icontains=query))
    context = _context(request, 'Модерация — заблокированные пользователи')
    context.update(_page(request, queryset), query=query)
    return render(request, 'pages/moderation/users.html', context)
