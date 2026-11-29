-- One-time upgrade from the intermediate HLD database (fine.0001_initial).
-- Back up the database first. Execute with psql -v ON_ERROR_STOP=1.
-- This is not an upgrade from the original pre-HLD database.
BEGIN;
LOCK TABLE django_migrations IN EXCLUSIVE MODE;
DO $$
BEGIN
    IF (SELECT array_agg(name ORDER BY name) FROM django_migrations WHERE app = 'fine')
       IS DISTINCT FROM ARRAY['0001_initial']::varchar[] THEN
        RAISE EXCEPTION 'Expected only fine.0001_initial; inspect this database separately';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_name = 'fine_user' AND column_name = 'session_version')
       OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'unique_group_event_invite') THEN
        RAISE EXCEPTION 'This is not the supported intermediate HLD schema';
    END IF;
END $$;

-- Narrowing varchar without USING intentionally rejects oversized data.
ALTER TABLE fine_user ALTER COLUMN username TYPE varchar(30), ALTER COLUMN first_name TYPE varchar(50);
ALTER TABLE fine_event ALTER COLUMN name TYPE varchar(100), ALTER COLUMN address TYPE varchar(200),
    ALTER COLUMN latitude SET NOT NULL, ALTER COLUMN longitude SET NOT NULL;
ALTER TABLE fine_usergroups ALTER COLUMN title TYPE varchar(60), ALTER COLUMN description TYPE varchar(500);
ALTER TABLE fine_notification ADD COLUMN reason varchar(500) NOT NULL DEFAULT '';
ALTER TABLE fine_notification ALTER COLUMN reason DROP DEFAULT;

CREATE UNIQUE INDEX unique_username_casefold ON fine_user (lower(username));
CREATE UNIQUE INDEX unique_email_casefold ON fine_user (lower(email)) WHERE NOT (email = '');
ALTER TABLE fine_event ADD CONSTRAINT event_latitude_range CHECK (latitude >= -90 AND latitude <= 90),
    ADD CONSTRAINT event_longitude_range CHECK (longitude >= -180 AND longitude <= 180),
    ADD CONSTRAINT event_format_valid CHECK (type IN (0, 1)),
    ADD CONSTRAINT event_category_valid CHECK (entertainment_type IN (0, 1, 2, 3, 4, 5, 6)),
    ADD CONSTRAINT event_dates_order CHECK (finish_day >= start_day);
ALTER TABLE fine_usersettings ADD CONSTRAINT search_radius_range CHECK (search_radius_km >= 1 AND search_radius_km <= 100);

-- The existing tables plus the changes above now implement all six stages.
-- Preserve the old record as evidence of the source database history.
INSERT INTO django_migrations (app, name, applied) VALUES
    ('fine', '0001_accounts', NOW()),
    ('fine', '0002_events', NOW()),
    ('fine', '0003_friends', NOW()),
    ('fine', '0004_groups_and_invitations', NOW()),
    ('fine', '0005_moderation_and_notifications', NOW()),
    ('fine', '0006_integrity_constraints', NOW());
COMMIT;
