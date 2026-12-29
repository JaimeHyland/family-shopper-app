from django.shortcuts import redirect
from django.urls import reverse


SIGNUP_SETUP_KEY = "signup_setup"


def start_signup_setup(request, family):
    request.session[SIGNUP_SETUP_KEY] = {
        "family_id": family.pk,
        "invited": False,
    }


def is_signup_founder(request):
    state = request.session.get(SIGNUP_SETUP_KEY)
    return (
        isinstance(state, dict)
        and state.get("family_id") == request.family.pk
        and not request.family.is_solo
        and request.family.created_by_id == request.user.pk
    )


def in_signup_setup(request):
    return request.GET.get("signup") == "1" and is_signup_founder(request)


def setup_redirect(request, destination, **kwargs):
    url = reverse(destination, kwargs={"family_slug": request.family.slug, **kwargs})
    if in_signup_setup(request):
        url += "?signup=1"
    return redirect(url)


def setup_finish_destination(request):
    return "starter_invite" if in_signup_setup(request) else "shopping_list"
