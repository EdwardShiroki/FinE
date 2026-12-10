from asgiref.sync import async_to_sync, iscoroutinefunction, sync_to_async
from django.shortcuts import render
from django.contrib.auth import logout
from django.http import JsonResponse
from django.http import HttpResponse
from django.core.cache import cache
import time
from fine.throttle import allow

from fine.cache_utils import (
    CACHE_HEADER,
    get_cached_response,
    is_cacheable_request,
    is_cacheable_response,
    store_cached_response,
)
from fine.services import queries
from fine.views import get_context


def rate_limit_middleware(get_response):
    """Application request limit from NF_Sec_2/NF_Sec_3 (60 per 60 seconds)."""
    def key_for(request):
        if request.user.is_authenticated:
            subject = f"user:{request.user.pk}"
        else:
            subject = f"ip:{request.META.get('REMOTE_ADDR', 'unknown')}"
        return f"rate:{subject}"

    def rejected(request):
        if request.path.startswith("/api/"):
            return JsonResponse({"error": {"code": "rate_limited", "message": "Слишком много запросов"}}, status=429)
        return HttpResponse("Слишком много запросов", status=429)

    def allowed(request):
        if request.path.startswith(("/fine/static/", "/media/")):
            return True
        return allow(key_for(request))

    if iscoroutinefunction(get_response):
        async def middleware(request):
            if not await sync_to_async(allowed, thread_sensitive=True)(request):
                return rejected(request)
            return await get_response(request)
        return middleware

    def middleware(request):
        if not allowed(request):
            return rejected(request)
        return get_response(request)
    return middleware


def blocked_user_middleware(get_response):
    """Reject blocked accounts and sessions revoked by moderation."""
    if iscoroutinefunction(get_response):
        async def middleware(request):
            user = await sync_to_async(queries.resolve_request_user, thread_sensitive=True)(request)
            if user.is_authenticated:
                stored_version = request.session.get("session_version", 1)
                if user.is_blocked or stored_version != user.session_version:
                    await sync_to_async(logout, thread_sensitive=True)(request)
                    if request.path.startswith("/api/"):
                        return JsonResponse({"error": {"code": "account_blocked", "message": "Сеанс завершён модератором"}}, status=403)
            return await get_response(request)
        return middleware

    def middleware(request):
        user = queries.resolve_request_user(request)
        if user.is_authenticated:
            stored_version = request.session.get("session_version", 1)
            if user.is_blocked or stored_version != user.session_version:
                logout(request)
                if request.path.startswith("/api/"):
                    return JsonResponse({"error": {"code": "account_blocked", "message": "Сеанс завершён модератором"}}, status=403)
        return get_response(request)
    return middleware


def endpoint_cache_middleware(get_response):
    if iscoroutinefunction(get_response):
        async def middleware(request):
            should_cache, route_name, timeout = is_cacheable_request(request)
            if not should_cache or route_name is None:
                response = await get_response(request)
                response.setdefault(CACHE_HEADER, "BYPASS")
                return response

            cached_response = await get_cached_response(request, route_name)
            if cached_response is not None:
                return cached_response

            response = await get_response(request)
            if not is_cacheable_response(response):
                response.setdefault(CACHE_HEADER, "SKIP")
                return response

            await store_cached_response(request, route_name, response, timeout)
            response[CACHE_HEADER] = "MISS"
            return response

        return middleware

    def middleware(request):
        should_cache, route_name, timeout = is_cacheable_request(request)
        if not should_cache or route_name is None:
            response = get_response(request)
            response.setdefault(CACHE_HEADER, "BYPASS")
            return response

        cached_response = async_to_sync(get_cached_response)(request, route_name)
        if cached_response is not None:
            return cached_response

        response = get_response(request)
        if not is_cacheable_response(response):
            response.setdefault(CACHE_HEADER, "SKIP")
            return response

        async_to_sync(store_cached_response)(request, route_name, response, timeout)
        response[CACHE_HEADER] = "MISS"
        return response

    return middleware


def async_not_found_page_middleware(get_response):
    if iscoroutinefunction(get_response):
        async def middleware(request):
            response = await get_response(request)
            if response.status_code != 404 or getattr(request, 'resolver_match', None) is not None:
                return response

            await sync_to_async(queries.resolve_request_user, thread_sensitive=True)(request)
            context = get_context(request, "Ошибка")
            return await sync_to_async(render, thread_sensitive=True)(
                request,
                "pages/does_not_found.html",
                context,
                status=404,
            )

        return middleware

    def middleware(request):
        response = get_response(request)
        if response.status_code != 404 or getattr(request, 'resolver_match', None) is not None:
            return response

        queries.resolve_request_user(request)
        context = get_context(request, "Ошибка")
        return render(request, "pages/does_not_found.html", context, status=404)

    return middleware
