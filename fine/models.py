import uuid

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone
from fine import validators


def new_token():
    return uuid.uuid4().hex


class EntertainmentType(models.IntegerChoices):
    SPORT = 0, "Спорт"
    MEETING = 1, "Музыка"
    GAME = 2, "Игры"
    ENTERTAINMENT = 3, "Другое"
    EDUCATION = 4, "Образование"
    CINEMA = 5, "Кино"
    ART = 6, "Искусство"


class User(AbstractUser):
    username = models.CharField(max_length=30, unique=True, validators=[validators.username])
    first_name = models.CharField(max_length=50, blank=True, validators=[validators.display_name])
    email = models.EmailField(max_length=254, validators=[validators.email])

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower('username'), name='unique_username_casefold'),
            models.UniqueConstraint(Lower('email'), condition=~Q(email=''), name='unique_email_casefold'),
        ]
    class Role(models.TextChoices):
        USER = "USER", "Пользователь"
        MODERATOR = "MODERATOR", "Модератор"

    status = models.CharField(max_length=255, blank=True, default="")
    avatar = models.ImageField(upload_to="images/", blank=True, null=True, validators=[validators.avatar])
    theme = models.CharField(max_length=16, default="white")
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.USER)
    is_blocked = models.BooleanField(default=False)
    session_version = models.PositiveIntegerField(default=1)

    @property
    def display_name(self):
        return self.get_full_name().strip() or self.username

    @property
    def is_moderator(self):
        return self.is_superuser or self.role == self.Role.MODERATOR


class UserSettings(models.Model):
    user = models.OneToOneField(to=get_user_model(), on_delete=models.CASCADE)
    search_latitude = models.FloatField(blank=True, null=True)
    search_longitude = models.FloatField(blank=True, null=True)
    search_location_label = models.CharField(max_length=200, blank=True, default="")
    search_radius_km = models.PositiveSmallIntegerField(default=10, validators=[MinValueValidator(1), MaxValueValidator(100)])

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(search_radius_km__gte=1, search_radius_km__lte=100), name='search_radius_range')]


class Event(models.Model):
    class Type(models.IntegerChoices):
        CLOSE = 0, "Закрытое"
        OPEN = 1, "Открытое"

    name = models.CharField(max_length=100, validators=[validators.title])
    type = models.IntegerField(choices=Type.choices)
    address = models.CharField(max_length=200, validators=[validators.address])
    status = models.BooleanField(default=True)
    start_day = models.DateField()
    finish_day = models.DateField()
    starts_at = models.DateTimeField(blank=True, null=True)
    ends_at = models.DateTimeField(blank=True, null=True)
    description = models.TextField(max_length=2000, validators=[validators.description])
    author = models.ForeignKey(get_user_model(), models.CASCADE, related_name="authored_events")
    entertainment_type = models.IntegerField(choices=EntertainmentType.choices, default=EntertainmentType.MEETING)
    latitude = models.FloatField(validators=[MinValueValidator(-90), MaxValueValidator(90)])
    longitude = models.FloatField(validators=[MinValueValidator(-180), MaxValueValidator(180)])
    cover = models.ImageField(upload_to="event-covers/", blank=True, null=True, validators=[validators.cover])
    members = models.ManyToManyField(get_user_model(), related_name="event_members", blank=True)
    invite_token = models.CharField(max_length=64, unique=True, default=new_token)
    deleted_at = models.DateTimeField(blank=True, null=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(latitude__gte=-90, latitude__lte=90), name='event_latitude_range'),
            models.CheckConstraint(condition=Q(longitude__gte=-180, longitude__lte=180), name='event_longitude_range'),
            models.CheckConstraint(condition=Q(type__in=[0, 1]), name='event_format_valid'),
            models.CheckConstraint(condition=Q(entertainment_type__in=list(range(7))), name='event_category_valid'),
            models.CheckConstraint(condition=Q(finish_day__gte=models.F('start_day')), name='event_dates_order'),
        ]
        indexes = [
            models.Index(fields=["status", "start_day"], name="event_active_start_idx"),
            models.Index(fields=["latitude", "longitude"], name="event_coordinates_idx"),
        ]

    @property
    def is_deleted(self):
        return self.deleted_at is not None or not self.status

    @property
    def effective_starts_at(self):
        if self.starts_at:
            return self.starts_at
        return timezone.make_aware(timezone.datetime.combine(self.start_day, timezone.datetime.min.time()))


class EventParticipation(models.Model):
    class Status(models.TextChoices):
        INVITED = "INVITED", "Приглашён"
        JOINED = "JOINED", "Участвует"
        ORGANIZER = "ORGANIZER", "Организатор"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="participations")
    user = models.ForeignKey(get_user_model(), on_delete=models.CASCADE, related_name="event_participations")
    status = models.CharField(max_length=16, choices=Status.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["event", "user"], name="unique_event_participant")]
        indexes = [models.Index(fields=["event", "status"], name="event_part_status_idx")]


class Report(models.Model):
    class Type(models.IntegerChoices):
        WAITING = 1, "Новая"
        CLOSE = 2, "Решена"

    class TargetType(models.TextChoices):
        EVENT = "EVENT", "Мероприятие"
        USER = "USER", "Пользователь"

    class Status(models.TextChoices):
        NEW = "NEW", "Новая"
        REJECTED = "REJECTED", "Отклонена"
        RESOLVED = "RESOLVED", "Решена"

    class Category(models.TextChoices):
        SPAM = "SPAM", "Спам"
        OFFENSIVE = "OFFENSIVE", "Оскорбительный контент"
        FRAUD = "FRAUD", "Мошенничество"
        RULES = "RULES", "Нарушение правил"
        OTHER = "OTHER", "Другое"

    author = models.ForeignKey(get_user_model(), models.CASCADE, related_name="submitted_reports")
    report_text = models.TextField(max_length=1000, validators=[validators.comment])
    answer_text = models.TextField(max_length=500, blank=True, null=True, validators=[validators.moderator_comment])
    created_at = models.DateTimeField(default=timezone.now)
    closed_at = models.DateTimeField(blank=True, null=True)
    type = models.IntegerField(choices=Type.choices, default=Type.WAITING)
    target_type = models.CharField(max_length=16, choices=TargetType.choices, blank=True, default="")
    target_user = models.ForeignKey(get_user_model(), on_delete=models.CASCADE, related_name="reports_about_user", blank=True, null=True)
    target_event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="reports", blank=True, null=True)
    category = models.CharField(max_length=16, choices=Category.choices, default=Category.OTHER)
    moderation_status = models.CharField(max_length=16, choices=Status.choices, default=Status.NEW)
    moderator = models.ForeignKey(get_user_model(), on_delete=models.SET_NULL, related_name="moderated_reports", blank=True, null=True)
    moderation_action = models.CharField(max_length=16, blank=True, default='', choices=[('reject', 'Отклонить'), ('delete_event', 'Удалить мероприятие'), ('block_user', 'Заблокировать пользователя')])


class Friends(models.Model):
    from_user = models.ForeignKey(get_user_model(), on_delete=models.CASCADE, related_name="who_send")
    to_user = models.ForeignKey(get_user_model(), on_delete=models.CASCADE, related_name="who_receive")
    waiting = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["from_user", "to_user"], name="unique_directed_friend_relation"),
            models.CheckConstraint(check=~Q(from_user=models.F("to_user")), name="friend_not_self"),
        ]


class UserGroups(models.Model):
    title = models.CharField(max_length=60, validators=[validators.group_title])
    description = models.CharField(max_length=500, blank=True, default="", validators=[validators.group_description])
    founder = models.ForeignKey(get_user_model(), models.CASCADE, related_name="owned_groups")
    members = models.ManyToManyField(get_user_model(), related_name="members", blank=True)
    invite_token = models.CharField(max_length=64, unique=True, default=new_token)
    deleted_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class GroupInvitation(models.Model):
    group = models.ForeignKey(UserGroups, on_delete=models.CASCADE, related_name="invitations")
    inviter = models.ForeignKey(get_user_model(), on_delete=models.CASCADE, related_name="sent_group_invitations")
    invitee = models.ForeignKey(get_user_model(), on_delete=models.CASCADE, related_name="group_invitations")
    accepted_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "invitee"], name="unique_group_invitee")]


class GroupEventInvite(models.Model):
    group = models.ForeignKey(UserGroups, on_delete=models.CASCADE, related_name="event_invitations")
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="group_invitations")
    author = models.ForeignKey(get_user_model(), on_delete=models.CASCADE, related_name="shared_group_events")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "event"], name="unique_group_event_invite")]


class Notification(models.Model):
    class Kind(models.TextChoices):
        EVENT_DELETED = "EVENT_DELETED", "Мероприятие удалено"

    recipient = models.ForeignKey(get_user_model(), on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=32, choices=Kind.choices)
    event_title = models.CharField(max_length=120)
    event_starts_at = models.DateTimeField(blank=True, null=True)
    deleted_by_moderator = models.BooleanField(default=False)
    reason = models.CharField(max_length=500, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        indexes = [models.Index(fields=["recipient", "read_at", "-created_at"], name="notification_user_idx")]
