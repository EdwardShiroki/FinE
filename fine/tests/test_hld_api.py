import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from fine.models import Event, EventParticipation, Notification


class HldApiTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        users = get_user_model()
        self.owner = users.objects.create_user(username="owner", email="owner@example.test", password="password-123", first_name="Owner")
        self.member = users.objects.create_user(username="member", email="member@example.test", password="password-123", first_name="Member")
        start = timezone.now() + timedelta(days=2)
        self.event = Event.objects.create(
            name="Nearby event", description="A test event", entertainment_type=1,
            type=Event.Type.OPEN, address="Test address", latitude=59.9343, longitude=30.3351,
            starts_at=start, ends_at=start + timedelta(hours=2), start_day=start.date(),
            finish_day=start.date(), author=self.owner,
        )
        EventParticipation.objects.create(event=self.event, user=self.owner, status=EventParticipation.Status.ORGANIZER)

    def post_json(self, path, body):
        return self.client.post(path, json.dumps(body), content_type="application/json")

    def test_feed_is_geographic_and_not_personalized(self):
        response = self.client.get("/api/feed", {"lat": 59.9343, "lon": 30.3351, "radius_km": 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["items"][0]["id"], self.event.id)
        self.assertIn("distance_km", response.json()["items"][0])

    def test_closed_event_requires_invitation(self):
        self.event.type = Event.Type.CLOSE
        self.event.save(update_fields=["type"])
        self.client.force_login(self.member)
        denied = self.post_json(f"/api/events/{self.event.id}/join", {})
        self.assertEqual(denied.status_code, 403)
        self.client.get(f"/api/invites/events/{self.event.invite_token}")
        joined = self.post_json(f"/api/events/{self.event.id}/join", {})
        self.assertEqual(joined.status_code, 200)

    def test_event_delete_creates_notification_and_soft_deletes(self):
        EventParticipation.objects.create(event=self.event, user=self.member, status=EventParticipation.Status.JOINED)
        self.client.force_login(self.owner)
        response = self.client.delete(
            f"/api/events/{self.event.id}", json.dumps({"confirmed": True}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 204)
        self.event.refresh_from_db()
        self.assertIsNotNone(self.event.deleted_at)
        self.assertTrue(Notification.objects.filter(recipient=self.member, event_title="Nearby event").exists())

    def test_registration_is_case_insensitively_unique(self):
        response = self.post_json("/api/auth/register", {
            "username": "OWNER", "display_name": "Duplicate", "email": "other@example.test",
            "password": "password-123", "password_repeat": "password-123",
        })
        self.assertEqual(response.status_code, 400)
