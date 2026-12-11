"""Create prerequisites through the models in an isolated Django process."""

import json
import sys
from datetime import datetime, timedelta

import django

django.setup()

from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.utils import timezone

from acceptance.app import PASSWORD
from fine import models


@transaction.atomic
def seed(data):
    ids = {"users": {}, "events": {}, "groups": {}, "reports": {}}
    now = timezone.now()
    users = data.get("users", {})
    password = make_password(PASSWORD) if users else None
    for name, changes in users.items():
        fields = {
            "first_name": name.title(),
            "email": f"{name}@example.test",
            "password": password,
        }
        user = models.User.objects.create(username=name, **(fields | changes))
        ids["users"][name] = user.pk
    for prefix, total in data.get("bulk_users", {}).items():
        people = models.User.objects.bulk_create(
            [
                models.User(
                    username=f"{prefix}{i}",
                    email=f"{prefix}{i}@example.test",
                    password="!",
                )
                for i in range(total)
            ]
        )
        ids["users"].update({user.username: user.pk for user in people})

    def user(value):
        return ids["users"].get(value, value)

    for name, fields in data.get("events", {}).items():
        starts_at = fields.get("starts_at", (now + timedelta(days=2)).isoformat())
        starts_at = datetime.fromisoformat(starts_at)
        ends_at = (
            datetime.fromisoformat(fields["ends_at"])
            if fields.get("ends_at")
            else starts_at + timedelta(hours=2)
        )
        author = user(fields["author"])
        defaults = {
            "name": name,
            "type": 1,
            "entertainment_type": 1,
            "address": "Невский проспект, 10",
            "description": "Событие для приёмочного тестирования.",
            "latitude": 59.936,
            "longitude": 30.313,
            "starts_at": starts_at,
            "ends_at": ends_at,
            "start_day": timezone.localtime(starts_at).date(),
            "finish_day": timezone.localtime(ends_at).date(),
        }
        extras = {
            key: value
            for key, value in fields.items()
            if key not in {"author", "starts_at", "ends_at", "participants"}
        }
        if extras.pop("deleted", False):
            extras["deleted_at"] = now
            extras["status"] = False
        event = models.Event.objects.create(author_id=author, **(defaults | extras))
        ids["events"][name] = {
            "id": event.pk,
            "token": event.invite_token,
            "starts_at": starts_at.isoformat(),
        }
        for name_or_id, status in fields.get("participants", {}).items():
            person = user(name_or_id)
            models.EventParticipation.objects.create(
                event=event, user_id=person, status=status
            )
            if status == "JOINED":
                event.members.add(person)
        models.EventParticipation.objects.create(
            event=event, user_id=author, status="ORGANIZER"
        )

    for name, fields in data.get("groups", {}).items():
        founder = user(fields["founder"])
        group = models.UserGroups.objects.create(
            title=name,
            founder_id=founder,
            description=fields.get("description", ""),
        )
        group.members.set(
            {founder, *(user(value) for value in fields.get("members", []))}
        )
        ids["groups"][name] = {"id": group.pk, "token": group.invite_token}

    models.Friends.objects.bulk_create(
        [
            models.Friends(
                from_user_id=user(source), to_user_id=user(target), waiting=waiting
            )
            for source, target, waiting in data.get("friends", [])
        ]
    )
    for name, fields in data.get("reports", {}).items():
        event = fields.get("event")
        fields = {
            "author_id": user(fields["author"]),
            "target_type": "EVENT" if event else "USER",
            "target_event_id": ids["events"][event]["id"] if event else None,
            "target_user_id": user(fields.get("user")),
            "category": fields.get("category", "SPAM"),
            "report_text": fields.get(
                "comment", "Сообщение для приёмочного тестирования."
            ),
        }
        ids["reports"][name] = models.Report.objects.create(**fields).pk
    return ids


if __name__ == "__main__":
    print(json.dumps(seed(json.load(sys.stdin))))
