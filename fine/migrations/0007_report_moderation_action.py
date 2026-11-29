from django.db import migrations, models


def normalize_closed_reports(apps, schema_editor):
    apps.get_model('fine', 'Report').objects.using(schema_editor.connection.alias).filter(type=2, moderation_status='NEW').update(moderation_status='RESOLVED')


class Migration(migrations.Migration):
    dependencies = [('fine', '0006_integrity_constraints')]
    operations = [migrations.AddField(
        model_name='report', name='moderation_action',
        field=models.CharField(blank=True, default='', max_length=16, choices=[
            ('reject', 'Отклонить'), ('delete_event', 'Удалить мероприятие'),
            ('block_user', 'Заблокировать пользователя'),
        ]),
    ), migrations.RunPython(normalize_closed_reports, migrations.RunPython.noop)]
