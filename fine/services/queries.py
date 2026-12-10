from asgiref.sync import sync_to_async
from django.db.models import Q
from django.utils import timezone

import math

from fine.models import Event, EventParticipation, Friends, Report, User, UserGroups, GroupInvitation, GroupEventInvite
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.core.exceptions import ValidationError


@transaction.atomic
def send_friend_request(user, friend_id):
    list(User.objects.select_for_update().filter(pk__in=[user.pk, friend_id]).order_by('pk'))
    target = User.objects.get(pk=friend_id)
    if user.pk == target.pk:
        raise ValidationError('Нельзя отправить запрос самому себе.')
    if Friends.objects.filter(Q(from_user_id=user.pk, to_user_id=target.pk) | Q(from_user_id=target.pk, to_user_id=user.pk)).exists():
        raise ValidationError('Запрос или дружба уже существует. Входящий запрос нужно принять отдельно.')
    return Friends.objects.create(from_user_id=user.pk, to_user_id=target.pk, waiting=True)


@transaction.atomic
def remove_friend(user, relation_id):
    relation = Friends.objects.filter(Q(from_user_id=user.pk) | Q(to_user_id=user.pk), pk=relation_id, waiting=False).first()
    if not relation:
        raise PermissionDenied('Дружба не найдена или нет доступа.')
    ids = [relation.from_user_id, relation.to_user_id]
    list(User.objects.select_for_update().filter(pk__in=ids).order_by('pk'))
    Friends.objects.filter(Q(from_user_id=ids[0], to_user_id=ids[1]) | Q(from_user_id=ids[1], to_user_id=ids[0])).delete()


def accept_friend(user, relation_id):
    with transaction.atomic():
        relation = Friends.objects.get(pk=relation_id, to_user=user, waiting=True)
        ids = [user.pk, relation.from_user_id]
        list(User.objects.select_for_update().filter(pk__in=ids).order_by('pk'))
        relation = Friends.objects.select_for_update().get(pk=relation_id, to_user=user, waiting=True)
        if any(Friends.objects.filter(from_user_id=pk, waiting=False).count() >= 200 for pk in ids):
            raise PermissionDenied('Достигнут лимит 200 друзей')
        relation.waiting = False
        relation.save(update_fields=['waiting'])
        Friends.objects.update_or_create(from_user=user, to_user_id=relation.from_user_id, defaults={'waiting': False})
        return User.objects.get(pk=relation.from_user_id)


async def _alist(queryset):
    return [item async for item in queryset]


async def _aadd(manager, *objects):
    return await sync_to_async(manager.add, thread_sensitive=True)(*objects)


async def _aremove(manager, *objects):
    return await sync_to_async(manager.remove, thread_sensitive=True)(*objects)


async def _adelete(instance):
    return await sync_to_async(instance.delete, thread_sensitive=True)()


def resolve_request_user(request):
    user = request.user
    user.is_authenticated
    request.user = user
    return user


async def update_user_theme(user):
    new_theme = "dark" if user.theme == "white" else "white"
    await User.objects.filter(id=user.id).aupdate(theme=new_theme)
    user.theme = new_theme
    return new_theme


async def get_index_events():
    queryset = Event.objects.filter(type=Event.Type.OPEN, status=True, deleted_at__isnull=True).select_related("author")[:3]
    return await _alist(queryset)


async def get_menu_querysets(user, entertainment_type=None):
    filters = {"type": Event.Type.OPEN, "status": True, "deleted_at__isnull": True}
    if entertainment_type and entertainment_type != "-1":
        filters["entertainment_type"] = entertainment_type

    events = await _alist(
        Event.objects.filter(**filters).select_related("author").order_by("start_day", "id")
    )

    private_events = []
    if user.is_authenticated:
        private_filters = {"type": Event.Type.CLOSE, "status": True, "deleted_at__isnull": True}
        if entertainment_type and entertainment_type != "-1":
            private_filters["entertainment_type"] = entertainment_type
        private_events = await _alist(
            user.event_members.filter(**private_filters).select_related("author").order_by("start_day", "id")
        )

    return events, private_events


async def serialize_events_for_map(events):
    return [
        {
            "id": event.id,
            "name": event.name,
            "address": event.address,
            "latitude": event.latitude,
            "longitude": event.longitude,
            "start_day": event.start_day.isoformat(),
            "finish_day": event.finish_day.isoformat(),
        }
        for event in events
        if event.latitude is not None and event.longitude is not None
    ]


async def get_feed_data(params):
    """Non-personalized geographic event feed from F_Feed_1–F_Feed_20."""
    try:
        latitude = float(params.get("lat", ''))
        longitude = float(params.get("lon", ''))
        radius = int(params.get("radius_km", 10))
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180 and 1 <= radius <= 100):
            raise ValueError
    except (TypeError, ValueError):
        return [], {'radius_km': 10, 'sort': 'date', 'error': 'Выберите точку поиска и радиус 1–100 км'}

    queryset = Event.objects.filter(
        status=True,
        deleted_at__isnull=True,
        start_day__gte=timezone.localdate(),
    ).select_related("author")
    if params.get("entertainment_type") not in (None, "", "-1"):
        if params['entertainment_type'] not in {str(v) for v in range(7)}:
            return [], {'error': 'Неизвестная категория'}
        queryset = queryset.filter(entertainment_type=params["entertainment_type"])
    from django.utils.dateparse import parse_date
    try:
        dates = [parse_date(params.get(key, '')) for key in ('date_from', 'date_to')]
        if any(params.get(key) and not value for key, value in zip(('date_from', 'date_to'), dates)):
            raise ValueError
        if all(dates) and not 0 <= (dates[1] - dates[0]).days <= 365:
            raise ValueError
    except ValueError:
        return [], {'error': 'Некорректный диапазон дат'}
    if params.get('format') in ('0', '1'):
        queryset = queryset.filter(type=params['format'])
    elif params.get('format') not in (None, ''):
        return [], {'error': 'Неизвестный формат'}
    if params.get("date_from"):
        queryset = queryset.filter(start_day__gte=params["date_from"])
    if params.get("date_to"):
        queryset = queryset.filter(start_day__lte=params["date_to"])

    events = []
    async for event in queryset:
        if event.effective_starts_at <= timezone.now():
            continue
        if event.latitude is None or event.longitude is None:
            continue
        p1, p2 = math.radians(latitude), math.radians(event.latitude)
        dp = math.radians(event.latitude - latitude)
        dl = math.radians(event.longitude - longitude)
        value = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        distance = 6371.0088 * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))
        if distance <= radius:
            event.distance_km = round(distance, 1)
            event.distance_sort_km = distance
            event.feed_participant_count = await event.participations.filter(status__in=("JOINED", "ORGANIZER")).acount()
            events.append(event)

    ordering = params.get("sort", "date")
    if ordering == "distance":
        events.sort(key=lambda item: (item.distance_sort_km, item.effective_starts_at, item.name))
    elif ordering == "participants":
        events.sort(key=lambda item: (-item.feed_participant_count, item.effective_starts_at, item.name))
    else:
        if ordering != 'date':
            return [], {'error': 'Неизвестная сортировка'}
        events.sort(key=lambda item: (item.effective_starts_at, item.name))
    return events, {"lat": latitude, "lon": longitude, "radius_km": radius, "sort": ordering}


async def create_event_from_form(user, form):
    def save():
        with transaction.atomic():
            event = form.save(commit=False)
            event.author = user
            event.start_day, event.finish_day = form.cleaned_data['start_day'], form.cleaned_data['finish_day']
            event.save()
            EventParticipation.objects.create(event=event, user=user, status='ORGANIZER')
            return event
    return await sync_to_async(save, thread_sensitive=True)()


async def get_event_for_edit(event_id):
    return await Event.objects.select_related("author").aget(pk=event_id)


async def update_event_from_form(event_id, form, user, expected_version):
    def save():
        from fine.services.events import update_event
        event = form.save(commit=False)
        changes = {field: getattr(event, field) for field in form.Meta.fields}
        changes.update(start_day=form.cleaned_data['start_day'], finish_day=form.cleaned_data['finish_day'])
        return update_event(user, event_id, changes, expected_version)
    return await sync_to_async(save, thread_sensitive=True)()

async def add_user_to_event(user, event_id):
    event = await Event.objects.aget(pk=event_id, status=True, deleted_at__isnull=True)
    if user.id == event.author_id:
        return event
    if event.effective_starts_at <= timezone.now():
        raise PermissionDenied('Мероприятие уже началось')
    if event.type == Event.Type.CLOSE and not await event.participations.filter(user=user, status__in=['INVITED', 'JOINED']).aexists():
        raise PermissionDenied('Нужно приглашение')
    await EventParticipation.objects.aupdate_or_create(event=event, user=user, defaults={'status': 'JOINED'})
    await _aadd(user.event_members, event)
    return event


async def add_group_members_to_event(user, event_id, group_id):
    from fine.services.invitations import share_event
    return await sync_to_async(share_event, thread_sensitive=True)(user, event_id, group_id)


async def get_profile_page_data(current_user, code):
    profile_user = await User.objects.aget(id=code)
    visible_events = Event.objects.filter(status=True, deleted_at__isnull=True).select_related("author")
    # Closed events are private to the profile owner; other viewers see only open events.
    if not current_user.is_authenticated or current_user.pk != profile_user.pk:
        visible_events = visible_events.filter(type=Event.Type.OPEN)

    joined_event_ids = EventParticipation.objects.filter(
        user=profile_user, status=EventParticipation.Status.JOINED
    ).values("event_id")
    events = await _alist(
        visible_events.filter(pk__in=joined_event_ids).exclude(author=profile_user)
    )
    my_events = await _alist(
        visible_events.filter(author=profile_user)
    )

    data = {
        "user": profile_user,
        "events": events,
        "my_events": my_events,
        "waiting_friend": None,
        "already_friend": None,
        "have_request": False,
    }

    if current_user.is_authenticated:
        relation = await Friends.objects.filter(
            from_user=current_user,
            to_user=profile_user,
        ).afirst()
        if relation is None:
            data["already_friend"] = False
        else:
            data["waiting_friend"] = relation.waiting

        data["have_request"] = await Friends.objects.filter(
            from_user=profile_user,
            to_user=current_user,
            waiting=True,
        ).aexists()

    return data


async def apply_profile_friend_action(current_user, code, action):
    target_user = await User.objects.aget(id=code)

    if action == "friend_button":
        await create_friend_request(current_user, target_user.pk)
        return

    if action == "del_request":
        relation = await Friends.objects.aget(from_user=current_user, to_user=target_user)
        await _adelete(relation)
        return

    if action == "del_friend":
        relation = await Friends.objects.aget(from_user=current_user, to_user=target_user)
        await sync_to_async(remove_friend, thread_sensitive=True)(current_user, relation.pk)
        return

    if action == "acp_friend":
        relation = await Friends.objects.aget(to_user=current_user, from_user=target_user, waiting=True)
        await sync_to_async(accept_friend, thread_sensitive=True)(current_user, relation.pk)


async def get_event_page_data(current_user, event_id):
    event = await Event.objects.select_related("author").aget(id=event_id, status=True, deleted_at__isnull=True)
    people = await _alist(User.objects.filter(event_members__id=event_id))
    friend_ids = [
        relation.from_user_id
        async for relation in Friends.objects.filter(to_user=current_user, waiting=False)
    ]
    friends = await _alist(User.objects.filter(id__in=friend_ids, event_members__id=event_id))
    return event, people, friends


async def leave_event(user, event_id):
    event = await Event.objects.aget(id=event_id)
    if user.id == event.author_id or event.effective_starts_at <= timezone.now():
        raise PermissionDenied('Выход недоступен')
    await EventParticipation.objects.filter(user=user, event=event).adelete()
    await _aremove(user.event_members, event)


async def get_friends_page_data(user):
    return {
        "friends": await _alist(Friends.objects.filter(to_user=user, waiting=False).select_related("from_user")),
        "friends_request_to_user": await _alist(
            Friends.objects.filter(to_user=user, waiting=True).select_related("from_user")
        ),
        "friends_request_by_user": await _alist(
            Friends.objects.filter(from_user=user, waiting=True).select_related("to_user")
        ),
    }


async def apply_friends_action(user, post_data):
    cancel_to_request = post_data.get("cancel_to_request")
    if cancel_to_request:
        relation = await Friends.objects.aget(id=cancel_to_request, from_user=user, waiting=True)
        await _adelete(relation)
        return

    accept_from_request = post_data.get("accept_from_request")
    if accept_from_request:
        await sync_to_async(accept_friend, thread_sensitive=True)(user, accept_from_request)
        return

    cancel_from_request = post_data.get("cancel_from_request")
    if cancel_from_request:
        relation = await Friends.objects.aget(id=cancel_from_request, to_user=user, waiting=True)
        await _adelete(relation)
        return

    delete_friend = post_data.get("del_friend")
    if delete_friend:
        await sync_to_async(remove_friend, thread_sensitive=True)(user, delete_friend)


async def create_group_from_form(user, form):
    def create():
        with transaction.atomic():
            User.objects.select_for_update().get(pk=user.pk)
            if UserGroups.objects.filter(Q(founder=user) | Q(members=user), deleted_at__isnull=True).distinct().count() >= 20:
                raise PermissionDenied('Достигнут лимит 20 групп')
            return UserGroups.objects.create(title=form.cleaned_data['title'], description=form.cleaned_data['description'], founder=user)
    return await sync_to_async(create, thread_sensitive=True)()


async def get_groups_page_data(user, action, event_id=None):
    data = {
        "action": action,
        "buttons": "Информация" if action == "watch" else "Добавить",
        "my_groups": await _alist(UserGroups.objects.filter(founder=user)),
    }

    if action == "watch":
        data["groups"] = await _alist(user.members.all())
    elif action == "invite":
        data["event_id"] = event_id

    return data


async def get_group_page_data(user, group_id):
    group = await UserGroups.objects.select_related("founder").aget(id=group_id)
    group_users = await _alist(User.objects.filter(members__id=group_id))
    member_ids = [member_id async for member_id in user.members.values_list("id", flat=True)]
    return group, group_users, member_ids


async def delete_group(group):
    await _adelete(group)


async def remove_user_from_group(user, group):
    if group.founder_id == user.id:
        raise PermissionDenied('Владелец не может выйти из группы')
    await _aremove(user.members, group)


async def get_search_friends_data(user, search_value=None):
    related_ids = {
        relation.to_user_id
        async for relation in Friends.objects.filter(from_user=user)
    }
    related_ids.update(
        {
            relation.from_user_id
            async for relation in Friends.objects.filter(to_user=user)
        }
    )

    queryset = User.objects.exclude(id__in=related_ids).exclude(id=user.id)
    if search_value:
        queryset = queryset.filter(
            Q(first_name__icontains=search_value)
            | Q(last_name__icontains=search_value)
            | Q(username__icontains=search_value)
        )

    users = await _alist(queryset.order_by("username")[:20])
    return users, len(users)


async def create_friend_request(user, friend_id):
    return await sync_to_async(send_friend_request, thread_sensitive=True)(user, friend_id)


async def get_add_to_group_data(user, group_id, search_value=None):
    group = await UserGroups.objects.select_related("founder").aget(id=group_id)
    friend_ids = [
        relation.to_user_id
        async for relation in Friends.objects.filter(from_user=user, waiting=False)
    ]
    group_member_ids = [
        member_id async for member_id in User.objects.filter(members__id=group_id).values_list("id", flat=True)
    ]

    queryset = User.objects.filter(id__in=friend_ids).exclude(id__in=group_member_ids).exclude(id=user.id)
    if search_value:
        queryset = queryset.filter(
            Q(first_name__icontains=search_value)
            | Q(last_name__icontains=search_value)
            | Q(username__icontains=search_value)
        )

    users = await _alist(queryset.order_by("username"))
    return group, users, len(users)


async def invite_user_to_group(_current_user, group, invite_user_id):
    from fine.services.invitations import invite_to_group
    return await sync_to_async(invite_to_group, thread_sensitive=True)(_current_user, group.pk, invite_user_id)


async def get_remove_from_group_data(user, group_id, search_value=None):
    group = await UserGroups.objects.select_related("founder").aget(id=group_id)
    queryset = User.objects.filter(members__id=group_id).exclude(id=user.id)
    if search_value:
        queryset = queryset.filter(
            Q(first_name__icontains=search_value)
            | Q(last_name__icontains=search_value)
            | Q(username__icontains=search_value)
        )

    users = await _alist(queryset.order_by("username"))
    return group, users, len(users)


async def remove_member_from_group(delete_id, group_id):
    user = await User.objects.aget(id=delete_id)
    group = await UserGroups.objects.aget(id=group_id)
    if user.pk == group.founder_id:
        raise PermissionDenied('Нельзя удалить владельца из группы')
    await _aremove(user.members, group)


async def get_report_page_data(user, report_id):
    report = await Report.objects.select_related("author").aget(id=report_id)
    if report.author_id != user.id:
        return None
    return report


async def create_report(user, form):
    return await Report.objects.acreate(
        author=user,
        report_text=form.cleaned_data["report_text"],
        target_type=form.cleaned_data['target_type'],
        category=form.cleaned_data['category'],
        **({'target_user_id': form.cleaned_data['target_id']} if form.cleaned_data['target_type'] == Report.TargetType.USER else {'target_event_id': form.cleaned_data['target_id']}),
        type=Report.Type.WAITING,
        created_at=timezone.now(),
    )


async def get_my_reports_data(user):
    reports = await _alist(Report.objects.filter(author=user).order_by("-created_at"))
    checked_reports = await Report.objects.filter(author=user, type=Report.Type.CLOSE).acount()
    return reports, checked_reports
