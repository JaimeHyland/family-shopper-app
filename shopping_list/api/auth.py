from allauth.account.forms import LoginForm
from django.contrib.auth import login, logout
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
    renderer_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from shopping_list.family_login_forms import FamilyLoginForm
from shopping_list.family_login_views import (
    FAMILY_LOGIN_SESSION_KEY,
    FamilyLoginRateLimited,
    authenticate_family_member,
)


class CSRFSessionAuthentication(SessionAuthentication):
    def authenticate(self, request):
        # DRF normally skips CSRF for anonymous users, including sign-in.
        if not request._request.user.is_authenticated:
            self.enforce_csrf(request)
        return super().authenticate(request)


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(required=False)
    family_slug = serializers.SlugField(required=False)
    display_name = serializers.CharField(max_length=100, required=False)
    password = serializers.CharField(trim_whitespace=False, write_only=True)

    def validate(self, attrs):
        email = "email" in attrs
        family = "family_slug" in attrs or "display_name" in attrs
        if email == family or (
            family and not {"family_slug", "display_name"} <= attrs.keys()
        ):
            raise serializers.ValidationError(
                "Provide either email or both family_slug and display_name.",
            )
        return attrs


def session_data(request):
    user = request.user
    return {
        "authenticated": user.is_authenticated,
        "password_change_required": (
            user.is_authenticated and hasattr(user, "pending_password_change")
        ),
        "csrf_token": get_token(request),
    }


@never_cache
@api_view(["GET"])
@authentication_classes([SessionAuthentication])
@permission_classes([AllowAny])
@renderer_classes([JSONRenderer])
def session_status(request):
    return Response(session_data(request))


@never_cache
@api_view(["POST"])
@authentication_classes([CSRFSessionAuthentication])
@permission_classes([AllowAny])
@renderer_classes([JSONRenderer])
def session_login(request):
    serializer = LoginSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    credentials = serializer.validated_data
    family_slug = credentials.get("family_slug")
    if "email" in credentials:
        form = LoginForm(
            data={
                "login": credentials["email"],
                "password": credentials["password"],
            },
            request=request._request,
        )
        if not form.is_valid() or not form.user.is_active:
            return Response(
                {"code": "invalid_credentials", "detail": "Invalid credentials."},
                status=400,
            )
        user = form.user
    else:
        form = FamilyLoginForm(credentials)
        if not form.is_valid():
            return Response(form.errors, status=400)
        try:
            # Unknown slugs follow the same hashing and rate-limit path.
            user = authenticate_family_member(
                request._request,
                family_slug,
                **form.cleaned_data,
            )
        except FamilyLoginRateLimited:
            return Response(
                {"code": "rate_limited", "detail": "Too many login attempts."},
                status=429,
            )
        if user is None:
            return Response(
                {"code": "invalid_credentials", "detail": "Invalid credentials."},
                status=400,
            )

    login(request._request, user)
    request.user = user
    if family_slug is not None:
        request.session[FAMILY_LOGIN_SESSION_KEY] = family_slug
    else:
        request.session.pop(FAMILY_LOGIN_SESSION_KEY, None)
    return Response(session_data(request))


@never_cache
@api_view(["POST"])
@authentication_classes([CSRFSessionAuthentication])
@permission_classes([AllowAny])
@renderer_classes([JSONRenderer])
def session_logout(request):
    logout(request._request)
    request.user = request._request.user
    return Response(session_data(request))
