from django.urls import path

from . import auth, views

urlpatterns = [
    path("auth/session/", auth.session_status, name="api-auth-session"),
    path("auth/login/", auth.session_login, name="api-auth-login"),
    path("auth/logout/", auth.session_logout, name="api-auth-logout"),
    path(
        "families/<slug:family_slug>/shopping-list/",
        views.family_shopping_list,
        name="api-family-shopping-list",
    ),
]