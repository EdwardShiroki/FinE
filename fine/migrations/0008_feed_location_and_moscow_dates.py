from zoneinfo import ZoneInfo

from django.db import migrations, models
from django.utils.timezone import localdate


def normalize_event_dates(apps, schema_editor):
    Event = apps.get_model("fine", "Event")
    events = Event.objects.using(schema_editor.connection.alias)
    moscow = ZoneInfo("Europe/Moscow")
    pending = []
    for event in events.filter(starts_at__isnull=False).only(
        "starts_at", "ends_at", "start_day", "finish_day",
    ).iterator(chunk_size=500):
        start = localdate(event.starts_at, moscow)
        finish = localdate(event.ends_at, moscow) if event.ends_at else event.finish_day
        finish = max(finish, start)
        if (start, finish) != (event.start_day, event.finish_day):
            event.start_day, event.finish_day = start, finish
            pending.append(event)
            if len(pending) == 500:
                events.bulk_update(pending, ["start_day", "finish_day"])
                pending.clear()
    if pending:
        events.bulk_update(pending, ["start_day", "finish_day"])


class Migration(migrations.Migration):
    dependencies = [("fine", "0007_report_moderation_action")]

    operations = [
        migrations.AddField(
            model_name="usersettings",
            name="search_location_label",
            field=models.CharField(blank=True, default="", max_length=200),
        ),
        migrations.RunPython(normalize_event_dates, migrations.RunPython.noop),
    ]
