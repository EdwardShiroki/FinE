import json
import math
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.core.cache import cache
from django.core.exceptions import ValidationError, PermissionDenied
from fine import validators
from fine.throttle import allow
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.urls import reverse
from django.utils.dateparse import parse_date, parse_datetime
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods

from fine.models import (
    Event,
    EventParticipation,
    Friends,
    GroupEventInvite,
    GroupInvitation,
    Notification,
    Report,
    UserGroups,
)

User = get_user_model()


def error(message, status=400, code="invalid_request", fields=None):
    body = {"error": {"code": code, "message": message}}
    if fields:
        body["error"]["fields"] = fields
    return JsonResponse(body, status=status)


def payload(request):
    if not request.body:
        return {}
    try:
        value = json.loads(request.body)
    except (TypeError, ValueError):
        raise ValueError("Тело запроса должно быть корректным JSON")
    if not isinstance(value, dict):
        raise ValueError("Тело запроса должно быть JSON-объектом")
    return value


def api_login_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return error("Требуется вход", 401, "authentication_required")
        if request.user.is_blocked:
            logout(request)
            return error("Учётная запись заблокирована", 403, "account_blocked")
        try:
            return view(request, *args, **kwargs)
        except ValidationError as exc:
            return error('; '.join(exc.messages))
    return wrapped


def moderator_required(view):
    @wraps(view)
    @api_login_required
    def wrapped(request, *args, **kwargs):
        if not request.user.is_moderator:
            return error("Недостаточно прав", 403, "forbidden")
        return view(request, *args, **kwargs)
    return wrapped


def user_dto(user):
    return {"id": user.id, "username": user.username, "display_name": user.display_name,
            "avatar_url": user.avatar.url if user.avatar else None}


def participant_count(event):
    explicit = event.participations.filter(status__in=[EventParticipation.Status.JOINED, EventParticipation.Status.ORGANIZER]).count()
    return explicit


def event_dto(event, viewer=None, distance_km=None):
    own = None
    if viewer and viewer.is_authenticated:
        if event.author_id == viewer.id:
            own = EventParticipation.Status.ORGANIZER
        else:
            own = event.participations.filter(user=viewer).values_list("status", flat=True).first()
    return {
        "id": event.id, "name": event.name, "description": event.description,
        "category": event.entertainment_type, "format": event.get_type_display(),
        "address": event.address, "latitude": event.latitude, "longitude": event.longitude,
        "starts_at": event.effective_starts_at.isoformat(),
        "ends_at": event.ends_at.isoformat() if event.ends_at else event.finish_day.isoformat(),
        "cover_url": event.cover.url if event.cover else None,
        "organizer": user_dto(event.author), "participant_count": participant_count(event),
        "own_status": own, "distance_km": round(distance_km, 1) if distance_km is not None else None,
        "version": event.version,
        "invite_path": reverse('event_invitation', args=[event.invite_token]) if own in ('JOINED', 'ORGANIZER') else None,
    }


def haversine(lat1, lon1, lat2, lon2):
    radius = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    value = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return radius * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


@require_http_methods(["POST"])
def register_api(request):
    try:
        data = payload(request)
    except ValueError as exc:
        return error(str(exc))
    username = str(data.get("username", "")).strip()
    display_name = str(data.get("display_name", "")).strip()
    email = str(data.get("email", "")).strip()
    password = str(data.get("password", ""))
    repeated = str(data.get("password_repeat", ""))
    fields = {}
    for key, value, validator in [('username', username, validators.username), ('display_name', display_name, validators.display_name), ('email', email, validators.email), ('password', password, validators.password)]:
        try:
            validator(value)
        except ValidationError as exc:
            fields[key] = '; '.join(exc.messages)
    if not 3 <= len(username) <= 30:
        fields["username"] = "От 3 до 30 символов"
    if not 1 <= len(display_name) <= 100:
        fields["display_name"] = "От 1 до 100 символов"
    if "@" not in email or len(email) > 254:
        fields["email"] = "Некорректный адрес"
    if len(password) < 8:
        fields["password"] = "Минимум 8 символов"
    if password != repeated:
        fields["password_repeat"] = "Пароли не совпадают"
    if User.objects.filter(username__iexact=username).exists():
        fields["username"] = "Имя уже занято"
    if User.objects.filter(email__iexact=email).exists():
        fields["email"] = "Адрес уже используется"
    if fields:
        return error("Исправьте поля формы", 400, fields=fields)
    try:
        with transaction.atomic():
            user = User.objects.create_user(username=username, email=email, password=password, first_name=display_name)
    except IntegrityError:
        return error('Имя пользователя или адрес уже используется', 409)
    return JsonResponse({"user": user_dto(user)}, status=201)


@require_http_methods(["POST"])
def login_api(request):
    try:
        data = payload(request)
    except ValueError as exc:
        return error(str(exc))
    username = str(data.get("username", "")).strip()
    ip = request.META.get("REMOTE_ADDR", "unknown")
    attempt_key = f"login-attempt:{ip}:{username.casefold()}"
    blocked_key = f"login-block:{ip}:{username.casefold()}"
    if cache.get(blocked_key):
        return error("Слишком много неуспешных попыток. Повторите через 15 минут", 429, "login_rate_limited")
    user = authenticate(request, username=username, password=data.get("password"))
    if user is None:
        if not allow(attempt_key, 9, 300):
            cache.set(blocked_key, True, timeout=settings.LOGIN_BLOCK_TTL_SECONDS)
        return error("Неверное имя пользователя или пароль", 401, "invalid_credentials")
    if user.is_blocked:
        return error("Учётная запись заблокирована", 403, "account_blocked")
    login(request, user)
    cache.delete(attempt_key)
    request.session["session_version"] = user.session_version
    target = data.get('return_target') or '/'
    if not isinstance(target, str) or not url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        target = '/'
    if request.session.get('pending_event_invite'):
        target = reverse('continue_invitation')
    return JsonResponse({"user": user_dto(user), "return_target": target})


@require_http_methods(["POST"])
@api_login_required
def logout_api(request):
    logout(request)
    return HttpResponse(status=204)


@require_http_methods(["GET", "PATCH"])
@api_login_required
def profile_me_api(request):
    if request.method == "PATCH":
        try:
            name = str(payload(request).get("display_name", "")).strip()
        except ValueError as exc:
            return error(str(exc))
        validators.display_name(name)
        if not 1 <= len(name) <= 50:
            return error("Отображаемое имя должно содержать 1–100 символов", fields={"display_name": "Недопустимая длина"})
        request.user.first_name, request.user.last_name = name, ""
        request.user.save(update_fields=["first_name", "last_name"])
    return JsonResponse(user_dto(request.user))


@require_http_methods(["GET"])
@api_login_required
def feed_api(request):
    try:
        lat, lon = float(request.GET["lat"]), float(request.GET["lon"])
        radius = int(request.GET.get("radius_km", 10))
    except (KeyError, TypeError, ValueError):
        return error("Нужны числовые lat, lon и radius_km")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 1 <= radius <= 100):
        return error("Координаты или радиус вне допустимого диапазона")
    events = Event.objects.filter(status=True, deleted_at__isnull=True, start_day__gte=timezone.localdate()).select_related("author")
    category, event_format = request.GET.get("category"), request.GET.get("format")
    if category not in (None, '') and category not in {str(v) for v in range(7)}:
        return error('Неизвестная категория')
    if category not in (None, ""):
        events = events.filter(entertainment_type=category)
    if event_format in {"0", "1"}:
        events = events.filter(type=event_format)
    try:
        date_from, date_to = parse_date(request.GET.get("date_from", "")), parse_date(request.GET.get("date_to", ""))
    except ValueError:
        return error('Некорректная дата')
    if any(request.GET.get(key) and value is None for key, value in [('date_from', date_from), ('date_to', date_to)]):
        return error('Некорректная дата')
    if date_from:
        events = events.filter(start_day__gte=date_from)
    if date_to:
        events = events.filter(start_day__lte=date_to)
    if date_from and date_to and (date_to < date_from or (date_to - date_from).days > 365):
        return error("Диапазон дат должен быть от 0 до 365 дней")
    if category not in (None, '') and category not in {str(v) for v in range(7)}:
        return error("Неизвестная категория")
    if event_format not in (None, '', '0', '1'):
        return error("Неизвестный формат")
    located = []
    for event in events:
        if event.effective_starts_at <= timezone.now():
            continue
        if event.latitude is None or event.longitude is None:
            continue
        distance = haversine(lat, lon, event.latitude, event.longitude)
        if distance <= radius:
            located.append((event, distance))
    sort = request.GET.get("sort", "date")
    if sort == "distance":
        located.sort(key=lambda pair: (pair[1], pair[0].effective_starts_at, pair[0].name))
    elif sort == "participants":
        located.sort(key=lambda pair: (-participant_count(pair[0]), pair[0].effective_starts_at, pair[0].name))
    else:
        if sort != 'date':
            return error("Неизвестная сортировка")
        located.sort(key=lambda pair: (pair[0].effective_starts_at, pair[0].name))
    return JsonResponse({"items": [event_dto(e, request.user, d) for e, d in located[:100]], "count": len(located)})


def _event_input(data, existing=None):
    required = ["name", "description", "category", "format", "address", "latitude", "longitude", "starts_at"]
    if existing is None and any(data.get(key) in (None, "") for key in required):
        raise ValueError("Заполните все обязательные поля")
    starts = parse_datetime(str(data.get("starts_at", ""))) if "starts_at" in data else existing.starts_at
    ends = parse_datetime(str(data.get("ends_at", ""))) if "ends_at" in data else (existing.ends_at if existing else starts)
    if not starts or not ends or ends < starts:
        raise ValueError("Время окончания должно быть позже начала")
    now = timezone.now()
    if timezone.is_naive(starts) or timezone.is_naive(ends):
        raise ValueError("Укажите часовой пояс даты и времени")
    if (existing is None or starts != existing.starts_at) and (starts < now + timedelta(minutes=15) or starts > now + timedelta(days=365)):
        raise ValueError("Начало должно быть через 15 минут – 365 дней")
    result = dict(data)
    for key, validator in [('name', validators.title), ('description', validators.description), ('address', validators.address)]:
        if key in data:
            validator(data[key])
    for key, allowed in [('category', range(7)), ('format', (0, 1))]:
        if key in data and str(data[key]) not in {str(v) for v in allowed}:
            raise ValueError("Недопустимая категория или формат")
    for key, limit in [('latitude', 90), ('longitude', 180)]:
        if key in data and (isinstance(data[key], bool) or not -limit <= float(data[key]) <= limit):
            raise ValueError("Координаты вне допустимого диапазона")
    from fine.services.geocoding import validate_event_location
    validate_event_location(data.get('address', existing.address if existing else ''),
                            float(data.get('latitude', existing.latitude if existing else 0)),
                            float(data.get('longitude', existing.longitude if existing else 0)), existing)
    result["starts_at"], result["ends_at"] = starts, ends
    return result


@require_http_methods(["POST"])
@api_login_required
def events_api(request):
    try:
        data = _event_input(payload(request))
        with transaction.atomic():
            event = Event.objects.create(
                name=str(data["name"]).strip(), description=str(data["description"]).strip(),
                entertainment_type=int(data["category"]), type=int(data["format"]), address=str(data["address"]).strip(),
                latitude=float(data["latitude"]), longitude=float(data["longitude"]),
                starts_at=data["starts_at"], ends_at=data["ends_at"], start_day=data["starts_at"].date(),
                finish_day=data["ends_at"].date(), author=request.user,
            )
            EventParticipation.objects.create(event=event, user=request.user, status=EventParticipation.Status.ORGANIZER)
    except (KeyError, TypeError, ValueError, ValidationError) as exc:
        return error(str(exc))
    return JsonResponse(event_dto(event, request.user), status=201)


@require_http_methods(["GET", "PATCH", "DELETE"])
@api_login_required
def event_api(request, event_id):
    event = Event.objects.filter(id=event_id, status=True, deleted_at__isnull=True).select_related("author").first()
    if event is None:
        return error("Мероприятие не найдено", 404, "not_found")
    if request.method == "GET":
        return JsonResponse(event_dto(event, request.user))
    if event.author_id != request.user.id:
        return error("Недостаточно прав", 403, "forbidden")
    if request.method == "PATCH":
        if timezone.now() >= event.effective_starts_at:
            return error("Начавшееся мероприятие нельзя изменить", 409, "event_started")
        try:
            from fine.services.events import EventUpdateError, parse_version, update_event
            body = payload(request)
            expected_version = request.headers.get('If-Match', body.get('version'))
            if isinstance(expected_version, str):
                expected_version = expected_version.strip('"')
            expected_version = parse_version(expected_version)
            if expected_version != event.version:
                raise EventUpdateError('Мероприятие изменилось. Обновите страницу и повторите изменения.', code='version_conflict')
            data = _event_input(body, event)
            changes = {}
            for source, target in [("name", "name"), ("description", "description"), ("category", "entertainment_type"), ("format", "type"), ("address", "address"), ("latitude", "latitude"), ("longitude", "longitude")]:
                if source in data:
                    changes[target] = data[source]
            changes.update(starts_at=data['starts_at'], ends_at=data['ends_at'],
                           start_day=data['starts_at'].date(), finish_day=data['ends_at'].date())
            event = update_event(request.user, event_id, changes, expected_version)
        except EventUpdateError as exc:
            return error('; '.join(exc.messages), exc.status, exc.code)
        except (TypeError, ValueError, ValidationError) as exc:
            return error(str(exc))
        return JsonResponse(event_dto(event, request.user))
    try:
        confirmed = payload(request).get("confirmed") is True
    except ValueError as exc:
        return error(str(exc))
    if not confirmed:
        return error("Требуется явное подтверждение", 409, "confirmation_required")
    response = _participation_action(request, event_id, 'delete', confirmed=True)
    if response is not None:
        return response
    return JsonResponse({}, status=204)


def _participation_action(request, event_id, action, confirmed=False):
    from fine.services.participation import act
    try:
        act(request.user, event_id, action, confirmed)
    except Event.DoesNotExist:
        return error('Мероприятие недоступно', 404, 'not_found')
    except PermissionDenied as exc:
        return error(str(exc), 403, 'forbidden')
    except ValidationError as exc:
        invitation_required = action == 'join' and 'Требуется приглашение' in exc.messages
        return error('; '.join(exc.messages), 403 if invitation_required else 409,
                     'invite_required' if invitation_required else 'event_conflict')
    return None


@require_http_methods(["POST"])
@api_login_required
def join_event_api(request, event_id):
    response = _participation_action(request, event_id, 'join')
    if response is not None:
        return response
    return JsonResponse({"status": EventParticipation.Status.JOINED})


@require_http_methods(["POST"])
@api_login_required
def leave_event_api(request, event_id):
    response = _participation_action(request, event_id, 'leave')
    if response is not None:
        return response
    return JsonResponse({"status": None})


@require_http_methods(["GET"])
def event_invite_api(request, token):
    event = Event.objects.filter(invite_token=token, status=True, deleted_at__isnull=True).first()
    if not event:
        return error("Мероприятие недоступно", 404, "not_found")
    request.session["pending_event_invite"] = token
    return JsonResponse({"event_id": event.id, "requires_login": not request.user.is_authenticated, "format": event.get_type_display(), 'continue_url': reverse('continue_invitation')})


@require_http_methods(['POST'])
@api_login_required
def redeem_event_invitation_api(request):
    from fine.services.invitations import redeem_event
    token = request.session.get('pending_event_invite')
    try:
        event = redeem_event(request.user, token)
    except ValidationError as exc:
        return error('; '.join(exc.messages), 404, 'not_found')
    request.session.pop('pending_event_invite', None)
    return JsonResponse(event_dto(event, request.user))


@require_http_methods(["GET"])
@api_login_required
def users_search_api(request):
    query = request.GET.get("q", "").strip()
    validators.user_search(query)
    if not 2 <= len(query) <= 30:
        return error("Строка поиска должна содержать 2–30 символов")
    users = User.objects.filter(Q(username__icontains=query) | Q(first_name__icontains=query)).exclude(id=request.user.id).order_by("username")[:20]
    return JsonResponse({"items": [user_dto(user) for user in users]})


@require_http_methods(["POST"])
@api_login_required
def friend_requests_api(request):
    try:
        target = User.objects.get(id=payload(request).get("user_id"), is_blocked=False)
    except (User.DoesNotExist, ValueError):
        return error("Пользователь не найден", 404, "not_found")
    if target.id == request.user.id:
        return error("Нельзя добавить себя", 409, "self_friend")
    try:
        from fine.services.queries import send_friend_request
        relation = send_friend_request(request.user, target.pk)
    except (IntegrityError, ValidationError):
        return error("Запрос или дружба уже существует. Примите входящий запрос отдельно.", 409, "already_exists")
    return JsonResponse({"id": relation.id, "user": user_dto(target), "status": "PENDING"}, status=201)


@require_http_methods(["POST"])
@api_login_required
def accept_friend_request(request, request_id):
    from fine.services.queries import accept_friend
    try:
        friend = accept_friend(request.user, request_id)
    except Friends.DoesNotExist:
        return error('Запрос не найден', 404, 'not_found')
    except PermissionDenied as exc:
        return error(str(exc), 409, 'friend_limit')
    return JsonResponse({"user": user_dto(friend), "status": "FRIEND"})


@require_http_methods(["GET", "POST"])
@api_login_required
@transaction.atomic
def groups_api(request):
    if request.method == "GET":
        groups = UserGroups.objects.filter(Q(founder=request.user) | Q(members=request.user), deleted_at__isnull=True).distinct()
        return JsonResponse({"items": [{"id": g.id, "title": g.title, "owner_id": g.founder_id, 'participant_count': g.members.exclude(pk=g.founder_id).count()+1, 'role': 'OWNER' if g.founder_id == request.user.pk else 'MEMBER'} for g in groups]})
    try:
        data = payload(request)
        title = str(data.get("title", "")).strip()
    except ValueError as exc:
        return error(str(exc))
    validators.group_title(title)
    validators.group_description(data.get('description', ''))
    if not 3 <= len(title) <= 60:
        return error("Название должно содержать 3–60 символов")
    User.objects.select_for_update().get(pk=request.user.pk)
    if UserGroups.objects.filter(Q(founder=request.user) | Q(members=request.user), deleted_at__isnull=True).distinct().count() >= 20:
        return error("Достигнут лимит 20 групп", 409, "group_limit")
    group = UserGroups.objects.create(title=title, description=str(data.get("description", ""))[:1000], founder=request.user)
    return JsonResponse({"id": group.id, "title": group.title, "owner_id": group.founder_id}, status=201)


@require_http_methods(["POST"])
@api_login_required
def group_invitations_api(request, group_id):
    group = UserGroups.objects.filter(id=group_id, founder=request.user, deleted_at__isnull=True).first()
    if not group:
        return error("Группа не найдена или недостаточно прав", 404, "not_found")
    try:
        invitee = User.objects.get(id=payload(request).get("friend_id"))
    except (User.DoesNotExist, ValueError):
        return error("Пользователь не найден", 404, "not_found")
    if not Friends.objects.filter(from_user=request.user, to_user=invitee, waiting=False).exists():
        return error("Приглашать можно только друзей", 409, "not_friend")
    from fine.services.invitations import invite_to_group
    try:
        invitation = invite_to_group(request.user, group.pk, invitee.pk)
    except ValidationError as exc:
        return error('; '.join(exc.messages), 409)
    return JsonResponse({"id": invitation.id, "group_id": group.id, "invitee": user_dto(invitee)}, status=201)


@require_http_methods(["POST"])
@api_login_required
def accept_group_invitation_api(request, invitation_id):
    from fine.services.invitations import accept_group
    invitation = GroupInvitation.objects.filter(pk=invitation_id, invitee=request.user, accepted_at__isnull=True).first()
    if not invitation:
        return error('Приглашение не найдено', 404, 'not_found')
    try:
        group = accept_group(request.user, invitation.group_id, invitation.pk)
    except ValidationError as exc:
        return error('; '.join(exc.messages), 409)
    return JsonResponse({"id": group.id, "title": group.title})


@require_http_methods(["GET"])
@api_login_required
def notifications_api(request):
    items = request.user.notifications.order_by("-created_at")[:100]
    return JsonResponse({"items": [{"id": n.id, "kind": n.kind, "event_title": n.event_title, "event_starts_at": n.event_starts_at.isoformat() if n.event_starts_at else None, "created_at": n.created_at.isoformat(), "deleted_by_moderator": n.deleted_by_moderator, "reason": n.reason, "read_at": n.read_at.isoformat() if n.read_at else None} for n in items]})


@require_http_methods(["POST"])
@api_login_required
def notification_read_api(request, notification_id):
    notification = Notification.objects.filter(id=notification_id, recipient=request.user).first()
    if not notification:
        return error("Уведомление не найдено", 404, "not_found")
    if notification.read_at is None:
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at"])
    return JsonResponse({"id": notification.id, "read_at": notification.read_at.isoformat()})


@require_http_methods(["POST"])
@api_login_required
def reports_api(request):
    try:
        data = payload(request)
        target_type, target_id = data.get("target_type"), int(data.get("target_id"))
        comment = str(data.get("comment", "")).strip()
    except (ValueError, TypeError):
        return error("Некорректные данные жалобы")
    if not 20 <= len(comment) <= 1000:
        return error("Комментарий должен содержать 20–1000 символов")
    validators.comment(comment)
    if data.get('category') not in Report.Category.values:
        return error("Неизвестная категория жалобы")
    kwargs = {"author": request.user, "target_type": target_type, "category": data['category'], "report_text": comment}
    if target_type == Report.TargetType.USER:
        if target_id == request.user.id:
            return error("Нельзя пожаловаться на себя", 409, "self_report")
        if not User.objects.filter(pk=target_id).exists():
            return error('Пользователь не найден', 404)
        kwargs["target_user_id"] = target_id
    elif target_type == Report.TargetType.EVENT:
        if not Event.objects.filter(pk=target_id, status=True, deleted_at__isnull=True).exists():
            return error("Мероприятие недоступно", 404)
        kwargs["target_event_id"] = target_id
    else:
        return error("Неизвестный тип объекта")
    try:
        report = Report.objects.create(**kwargs)
    except IntegrityError:
        return error("Объект жалобы не найден", 404, "not_found")
    return JsonResponse({"id": report.id, "status": report.moderation_status}, status=201)


def moderation_report_dto(report):
    target = report.target_event if report.target_type == Report.TargetType.EVENT else report.target_user
    return {
        "id": report.pk, "author": user_dto(report.author),
        "target_type": report.target_type, "target_id": report.target_event_id or report.target_user_id,
        "target": {"type": report.target_type, "id": report.target_event_id or report.target_user_id,
                   "label": str(target.name if report.target_type == Report.TargetType.EVENT else target.username) if target else "Объект недоступен"},
        "category": report.category, "comment": report.report_text, "created_at": report.created_at,
        "status": report.moderation_status, "moderator": user_dto(report.moderator) if report.moderator else None,
        "action": report.moderation_action, "moderator_comment": report.answer_text or "",
        "resolved_at": report.closed_at,
    }


@require_http_methods(["GET"])
@moderator_required
def moderation_reports_api(request):
    reports = Report.objects.select_related("author", "target_user", "target_event", "moderator").order_by("-created_at", "-pk")
    status = request.GET.get("status")
    if status:
        if status not in Report.Status.values:
            return error("Неизвестный статус жалобы")
        reports = reports.filter(moderation_status=status)
    from django.core.paginator import Paginator
    page = Paginator(reports, 20).get_page(request.GET.get("page"))
    return JsonResponse({"items": [moderation_report_dto(r) for r in page], "count": page.paginator.count,
                         "page": page.number, "pages": page.paginator.num_pages})


@require_http_methods(["GET"])
@moderator_required
def moderation_report_api(request, report_id):
    report = Report.objects.select_related("author", "target_user", "target_event", "moderator").filter(pk=report_id).first()
    if not report:
        return error("Жалоба не найдена", 404, "not_found")
    return JsonResponse(moderation_report_dto(report))


@require_http_methods(["POST"])
@moderator_required
def moderate_report_api(request, report_id):
    from fine.services.moderation import ModerationError, resolve_report
    try:
        data = payload(request)
        report = resolve_report(request.user.pk, report_id, data.get("action"),
                                data.get("comment", data.get("moderator_comment", "")),
                                data.get("confirmed") is True)
    except ValueError as exc:
        return error(str(exc))
    except ModerationError as exc:
        return error(str(exc), exc.status, exc.code)
    return JsonResponse(moderation_report_dto(report))


@require_http_methods(["GET"])
@moderator_required
def moderation_users_api(request):
    from django.core.paginator import Paginator
    users = User.objects.filter(is_blocked=True).order_by("username", "pk")
    query = request.GET.get("q", "").strip(" ")[:30]
    if query:
        users = users.filter(Q(username__icontains=query) | Q(first_name__icontains=query))
    page = Paginator(users, 20).get_page(request.GET.get("page"))
    return JsonResponse({"items": [{**user_dto(u), "is_blocked": u.is_blocked} for u in page],
                         "count": page.paginator.count, "page": page.number, "pages": page.paginator.num_pages})


@require_http_methods(["POST"])
@moderator_required
def unblock_user_api(request, user_id):
    from fine.services.moderation import ModerationError, unblock_user
    try:
        if payload(request).get("confirmed") is not True:
            return error("Требуется подтверждение", 400, "confirmation_required")
        user = unblock_user(request.user.pk, user_id)
    except ValueError as exc:
        return error(str(exc))
    except ModerationError as exc:
        return error(str(exc), exc.status, exc.code)
    return JsonResponse({"id": user.pk, "is_blocked": False})
