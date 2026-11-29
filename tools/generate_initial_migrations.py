"""Generate the clean, feature-ordered migration baseline for a NEW database.

Run only when deliberately replacing the development migration baseline.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fine_project.settings')
import django
django.setup()
from django.utils.translation import deactivate_all
deactivate_all()
from django.apps import apps
from django.db.migrations.autodetector import MigrationAutodetector
from django.db.migrations.state import ProjectState
from django.db.migrations.migration import Migration
from django.db.migrations.writer import MigrationWriter

state = ProjectState.from_apps(apps)
before = state.clone()
for key in list(before.models):
    if key[0] == 'fine':
        before.remove_model(*key)
changes = MigrationAutodetector(before, state)._detect_changes()['fine']
operations = [op for migration in changes for op in migration.operations]
stages = [
    ('0001_accounts', {'user', 'usersettings'}),
    ('0002_events', {'event', 'eventparticipation'}),
    ('0003_friends', {'friends'}),
    ('0004_groups_and_invitations', {'usergroups', 'groupinvitation', 'groupeventinvite'}),
    ('0005_moderation_and_notifications', {'report', 'notification'}),
]
previous = None
for name, models in stages:
    migration = Migration(name, 'fine')
    migration.initial = previous is None
    migration.dependencies = [('fine', previous)] if previous else [('auth', '0012_alter_user_first_name_max_length')]
    migration.operations = [op for op in operations if getattr(op, 'model_name', getattr(op, 'name', '')).lower() in models and op.__class__.__name__ != 'AddConstraint']
    target = Path('fine/migrations') / (name + '.py')
    target.write_text(MigrationWriter(migration).as_string(), encoding='utf-8')
    previous = name
migration = Migration('0006_integrity_constraints', 'fine')
migration.dependencies = [('fine', previous)]
migration.operations = [op for op in operations if op.__class__.__name__ == 'AddConstraint']
Path('fine/migrations/0006_integrity_constraints.py').write_text(MigrationWriter(migration).as_string(), encoding='utf-8')
