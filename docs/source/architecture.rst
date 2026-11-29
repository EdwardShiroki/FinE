Architecture
============

The browser and JSON controllers call application/query services. Django ORM repositories isolate PostgreSQL, the cache backend isolates Redis, and the geocoder is represented by a replaceable HTTP boundary. Business state is stored in ``EventParticipation``, ``Friends``, ``UserGroups``, ``GroupInvitation``, ``Notification`` and ``Report``.

The JSON contracts are listed in ``docs/openapi.yaml``. Mutating limit-sensitive operations use database transactions and row locks. Time-dependent rules use ``django.utils.timezone`` and can be patched in tests.
