Development
===========

Run the complete environment with ``docker compose up --build``. Compose waits for PostgreSQL/PostGIS, Redis and the deterministic geocoder stub, applies migrations and starts the ASGI application.

Demo state is created by ``python manage.py seed_demo_data --count 100 --seed 123``. Tests and load scenarios are not included in the first-stage submission.

Changes follow GitHub Flow. Every pull request identifies the FS requirements and HLD sections it implements and requires a review before merge.
