"""djangoProject URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.urls import path, re_path

from fine_project import settings
from fine import api, views, moderation_views, invitation_views, event_views, group_views

urlpatterns = [
    path('invites/events/<str:token>/', invitation_views.event_link, name='event_invitation'),
    path('invites/continue/', invitation_views.continue_invitation, name='continue_invitation'),
    path('invites/groups/<str:token>/', invitation_views.group_link, name='group_invitation'),
    path('moderation/', moderation_views.reports, name='moderation_reports'),
    path('moderation/reports/<int:report_id>/', moderation_views.report_detail, name='moderation_report'),
    path('moderation/users/', moderation_views.users, name='moderation_users'),
    path('api/moderation/users/<int:user_id>/unblock', api.unblock_user_api, name='api_unblock_user'),
    path('', views.index_page, name='index'),
    path('error/', views.error_page, name="error"),
    path('profile/<int:code>', views.profile_view_page, name='profile'),
    path('login/', views.login_page, name='login'),
    path('logout/', views.logout_page, name='logout'),
    path('menu/', views.menu_page, name='menu'),
    path('feed/', views.feed_page, name='feed'),
    path('notifications/', views.notifications_page, name='notifications'),
    path('menu/event/create/', views.event_create_page, name='event_create'),
    path('menu/event/edit/<int:event_id>', views.event_edit_page, name='event_edit'),
    path('menu/event/commit/<int:event_id>', views.commit_event_page, name='event_commit'),
    path('menu/event/commit/group/<int:event_id>/<int:group_id>',
         views.commit_event_group_page, name='event_group_commit'),
    path('registration/', views.registration_page, name='register'),
    path('profile/edit/about', views.edit_page, name='edition_about'),
    path('menu/event/<int:event_id>', event_views.detail, name='event'),
    path('friends/', views.friends_page, name='friends'),
    path('search_friends/', views.search_friends, name='search_friends'),
    path('groups/create_group/', views.create_group_page, name='create_group'),
    path('groups/', group_views.listing, name='groups'),
    path('groups/group/<int:group_id>/', group_views.detail, name='group'),
    path('groups/group/add_to_group/<int:group_id>', views.add_to_group_page, name='add_to_group'),
    path('groups/group/remove_from_the_group/<int:group_id>',
         views.remove_from_the_group_page, name='remove_from_the_group'),
    path('theme/change/', views.theme_change, name='theme_change'),
    path('reports/my_reports/', views.my_reports_page, name='my_reports'),
    path('reports/my_reports/create/report', views.create_report_page, name='create_report'),
    path('reports/my_reports/report/<int:report_id>', views.report_page, name='report'),
    path('reports/verify/report/<int:report_id>', moderation_views.report_detail, name='verify_report'),
    path('reports/unverifed_reports', moderation_views.reports, name='unverifed_reports'),
]

urlpatterns += [
    re_path(r"^media/(?P<path>.*)$", views.media_file, name='media_file'),
    re_path(r"^fine/static/(?P<path>.*)$", views.static_file, name='static_file'),
]

# JSON API described in HLD section 6. HTML pages above remain the browser client.
urlpatterns += [
    path('api/auth/register', api.register_api, name='api_register'),
    path('api/auth/login', api.login_api, name='api_login'),
    path('api/auth/logout', api.logout_api, name='api_logout'),
    path('api/profile/me', api.profile_me_api, name='api_profile_me'),
    path('api/feed', api.feed_api, name='api_feed'),
    path('api/feed/geocode', api.feed_geocode_api, name='api_feed_geocode'),
    path('api/events', api.events_api, name='api_events'),
    path('api/events/<int:event_id>', api.event_api, name='api_event'),
    path('api/events/<int:event_id>/join', api.join_event_api, name='api_event_join'),
    path('api/events/<int:event_id>/leave', api.leave_event_api, name='api_event_leave'),
    path('api/invites/events/redeem', api.redeem_event_invitation_api, name='api_event_invite_redeem'),
    path('api/invites/events/<str:token>', api.event_invite_api, name='api_event_invite'),
    path('api/users/search', api.users_search_api, name='api_users_search'),
    path('api/friend-requests', api.friend_requests_api, name='api_friend_requests'),
    path('api/friend-requests/<int:request_id>/accept', api.accept_friend_request, name='api_friend_accept'),
    path('api/groups', api.groups_api, name='api_groups'),
    path('api/groups/<int:group_id>/invitations', api.group_invitations_api, name='api_group_invitations'),
    path('api/group-invitations/<int:invitation_id>/accept', api.accept_group_invitation_api, name='api_group_invitation_accept'),
    path('api/notifications', api.notifications_api, name='api_notifications'),
    path('api/notifications/<int:notification_id>/read', api.notification_read_api, name='api_notification_read'),
    path('api/reports', api.reports_api, name='api_reports'),
    path('api/moderation/reports', api.moderation_reports_api, name='api_moderation_reports'),
    path('api/moderation/reports/<int:report_id>', api.moderation_report_api, name='api_moderation_report'),
    path('api/moderation/users', api.moderation_users_api, name='api_moderation_users'),
    path('api/moderation/reports/<int:report_id>/action', api.moderate_report_api, name='api_moderate_report'),
]
