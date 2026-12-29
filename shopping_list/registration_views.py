"""
HTTP/form handling for public Family-admin registration. All business
logic lives in registration.py; these views only translate between
HTTP requests and that service layer, so the same services can later be
reused by a JSON/Flutter-facing API.
"""
import logging

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View

from .emails import send_registration_verification_email
from .models import FamilyMembership
from .navigation import FAMILY_NAVIGATION_DESTINATIONS
from .signup_setup import start_signup_setup
from .templatetags.i18n_json import t
from .registration import (
    AmbiguousEmailOwnershipError,
    InvalidRegistrationTokenError,
    PasswordPolicyError,
    RegistrationAuthorizationError,
    RegistrationConflictError,
    complete_family_admin_registration_for_existing_user,
    complete_family_admin_registration_for_new_user,
    find_existing_user_for_email,
    get_valid_pending_registration,
    invalidate_pending_registration,
    request_family_admin_registration,
)
from .registration_forms import (
    ExistingUserFamilyConfirmationForm,
    FamilyAdminRegistrationCompletionForm,
    FamilyAdminRegistrationRequestForm,
    SoloRegistrationRequestForm,
)
from .views import get_user_memberships

logger = logging.getLogger(__name__)


class AuthenticatedRedirectMixin:
    """
    Routes an already-authenticated visitor away from the anonymous-only
    welcome/registration pages, by membership count: straight into their
    one family, to a chooser if they have several, or -- if they somehow
    have none -- straight to Django admin for a superuser (for whom
    having no family is the normal, by-design state, not an error), or
    a friendly "no family" page (still a controlled 403, reusing
    family_chooser.html with an empty membership list) for anyone else.
    """

    def _redirect_authenticated(self, request):
        memberships = list(get_user_memberships(request.user))
        if not memberships:
            if request.user.is_superuser:
                # is_superuser is already loaded on request.user by
                # Django's auth middleware for every request -- no extra
                # query, and this branch only runs in the already-rare
                # zero-membership case, so it costs nothing elsewhere.
                return redirect("admin:index")
            # Rendered directly (rather than redirecting to
            # `family_chooser`) so this can return 403, not 200 --
            # preserves the existing controlled-403 contract while
            # giving the user an explanation and a way out instead of
            # Django's bare default Forbidden page.
            return render(
                request, "family_chooser.html", {"memberships": []},
                status=403,
            )
        if len(memberships) == 1:
            return redirect(
                "shopping_list",
                family_slug=memberships[0].family.slug,
            )
        return redirect("family_chooser")


class HomeView(AuthenticatedRedirectMixin, View):
    """
    The public welcome page at '/'.

    Anonymous: presents exactly two choices -- start a new registration,
    or log in to an existing account. No registration form lives here.
    Authenticated: routed by membership count (see
    `_redirect_authenticated`).
    """

    def get(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return self._redirect_authenticated(request)
        return render(request, "logged_out_homepage.html")


class RegistrationStartView(AuthenticatedRedirectMixin, View):
    """Reached via "I'm new here": choose solo vs. family registration."""

    def get(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return self._redirect_authenticated(request)
        return render(request, "registration/start.html")


class _RegistrationRequestView(AuthenticatedRedirectMixin, View):
    """
    Shared stage-1 logic for both solo and family registration: validate
    the form, create a pending registration, and email a verification
    link. Subclasses only supply the form, the template, how to read the
    family/account name out of the validated form, and which kind of
    registration this is (registration_mode, carried through to
    check-email so that page can refer to "your account" rather than "a
    family" for solo registration); everything else -- including the
    email-verification safeguards -- is identical.
    """

    form_class = None
    template_name = None
    registration_mode = None

    def get_family_name(self, form):
        raise NotImplementedError

    def get_display_name(self, form):
        """The applicant's own name, carried through to completion."""
        raise NotImplementedError

    def get(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return self._redirect_authenticated(request)
        return render(request, self.template_name, {
            "form": self.form_class(),
        })

    def post(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return self._redirect_authenticated(request)

        form = self.form_class(request.POST)
        if form.is_valid():
            request.session.pop("registration_contact", None)
            try:
                existing_user = find_existing_user_for_email(form.cleaned_data["email"])
                email_registered = existing_user is not None
            except AmbiguousEmailOwnershipError:
                email_registered = True
            if email_registered:
                form.add_error("email", t("registration.email_registered"))
                return render(request, self.template_name, {
                    "form": form,
                    "email_registered": True,
                })
            result = request_family_admin_registration(
                family_name=self.get_family_name(form),
                email=form.cleaned_data["email"],
                display_name=self.get_display_name(form),
            )
            if result is not None:
                try:
                    send_registration_verification_email(
                        request,
                        result.pending_registration,
                        result.raw_token,
                    )
                except Exception:
                    logger.exception(
                        "Failed to send registration verification email",
                    )
                    invalidate_pending_registration(
                        result.pending_registration,
                    )
                    messages.error(
                        request,
                        t("registration.verification_email_failed"),
                    )
                    return render(request, self.template_name, {
                        "form": form,
                    })
            # Keep the same outcome during the resend cooldown.
            request.session["registration_contact"] = {
                "name": self.get_display_name(form),
                "email": form.cleaned_data["email"],
                "mode": self.registration_mode,
            }
            # The mode query param only indicates which FORM was
            # submitted (a public, non-sensitive choice the visitor
            # already made), never whether that email exists.
            check_email_url = reverse("registration_check_email")
            return redirect(f"{check_email_url}?mode={self.registration_mode}") # noqa

        return render(request, self.template_name, {"form": form})


class FamilyRegistrationRequestView(_RegistrationRequestView):
    """Stage 1 of family registration: family name + email."""

    form_class = FamilyAdminRegistrationRequestForm
    template_name = "registration/family_request.html"
    registration_mode = "family"

    def get_family_name(self, form):
        return form.cleaned_data["family_name"]

    def get_display_name(self, form):
        return form.cleaned_data["admin_name"]


class SoloRegistrationRequestView(_RegistrationRequestView):
    """
    Stage 1 of solo registration: the person's own name + email. Reuses
    the family-admin registration service unchanged -- the resulting
    Family simply isn't named yet at this stage; it defaults to whatever
    username the person picks at completion (see
    `complete_family_admin_registration_for_new_user`/`..._for_existing_
    user`), so it ends up containing just that one user without ever
    asking for a "family name" at all.
    """

    form_class = SoloRegistrationRequestForm
    template_name = "registration/solo_request.html"
    registration_mode = "solo"

    def get_family_name(self, form):
        return ""

    def get_display_name(self, form):
        return form.cleaned_data["name"]


def registration_check_email(request):
    mode = request.GET.get("mode")
    contact = request.session.get("registration_contact", {})
    if contact.get("mode") != mode:
        contact = {}
    return render(request, "registration/check_email.html", {
        "registration_mode": mode,
        "registration_contact": contact,
    })


@method_decorator(login_required, name='dispatch')
class FamilyChooserView(View):
    """Lists only the current user's own memberships."""

    def get(self, request, *args, **kwargs):
        destination = request.GET.get("next", "shopping_list")
        if destination not in FAMILY_NAVIGATION_DESTINATIONS:
            return HttpResponseBadRequest("Invalid family destination.")
        memberships = get_user_memberships(request.user)
        if destination == "family_members":
            memberships = memberships.filter(role=FamilyMembership.Role.ADMIN)
        return render(request, "family_chooser.html", {
            "memberships": list(memberships),
            "family_destination": destination,
        })


class RegistrationCompletionView(View):
    """
    GET validates the token and shows the appropriate completion form;
    POST consumes it and creates the family (+ user, for a new email).
    """

    def get(self, request, token, *args, **kwargs):
        try:
            pending = get_valid_pending_registration(token)
        except InvalidRegistrationTokenError:
            return render(
                request, "registration/invalid_token.html", status=400,
            )

        try:
            existing_user = find_existing_user_for_email(pending.email)
        except AmbiguousEmailOwnershipError:
            return self._ambiguous_response(request)

        if existing_user is None:
            return render(request, "registration/complete.html", {
                "form": FamilyAdminRegistrationCompletionForm(
                    initial={"display_name": pending.display_name},
                ),
                "family_name": pending.family_name,
            })

        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())

        if request.user.pk != existing_user.pk:
            return self._wrong_account_response(request)

        return render(request, "registration/confirm_existing.html", {
            "form": ExistingUserFamilyConfirmationForm(
                initial={"display_name": pending.display_name},
            ),
            "family_name": pending.family_name,
        })

    def post(self, request, token, *args, **kwargs):
        try:
            pending = get_valid_pending_registration(token)
        except InvalidRegistrationTokenError:
            return render(
                request, "registration/invalid_token.html", status=400,
            )

        try:
            existing_user = find_existing_user_for_email(pending.email)
        except AmbiguousEmailOwnershipError:
            return self._ambiguous_response(request)

        if existing_user is None:
            return self._post_new_user(request, token, pending)

        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())

        if request.user.pk != existing_user.pk:
            return self._wrong_account_response(request)

        return self._post_existing_user(request, token, pending)

    def _post_new_user(self, request, token, pending):
        form = FamilyAdminRegistrationCompletionForm(request.POST)
        if not form.is_valid():
            return render(request, "registration/complete.html", {
                "form": form,
                "family_name": pending.family_name,
            })

        try:
            result = complete_family_admin_registration_for_new_user(
                raw_token=token,
                password=form.cleaned_data["password1"],
                display_name=form.cleaned_data["display_name"],
            )
        except InvalidRegistrationTokenError:
            return render(
                request, "registration/invalid_token.html", status=400,
            )
        except PasswordPolicyError as exc:
            for message in exc.messages:
                form.add_error("password1", message)
            return render(request, "registration/complete.html", {
                "form": form,
                "family_name": pending.family_name,
            })
        except RegistrationConflictError as exc:
            form.add_error(None, str(exc))
            return render(request, "registration/complete.html", {
                "form": form,
                "family_name": pending.family_name,
            })

        login(
            request, result.user,
            backend="django.contrib.auth.backends.ModelBackend",
        )
        if pending.family_name:
            messages.success(
                request, "Welcome! Your family has been created.",
            )
        else:
            messages.success(
                request, "Welcome! Your account has been created.",
            )
        request.session.pop("registration_contact", None)
        if result.family.is_solo:
            return redirect("shopping_list", family_slug=result.family.slug)
        start_signup_setup(request, result.family)
        return redirect(
            reverse("starter_welcome", kwargs={"family_slug": result.family.slug})
            + "?signup=1",
        )

    def _post_existing_user(self, request, token, pending):
        form = ExistingUserFamilyConfirmationForm(request.POST)
        if not form.is_valid():
            return render(request, "registration/confirm_existing.html", {
                "form": form,
                "family_name": pending.family_name,
            })

        try:
            result = complete_family_admin_registration_for_existing_user(
                raw_token=token,
                user=request.user,
                display_name=form.cleaned_data["display_name"],
            )
        except InvalidRegistrationTokenError:
            return render(
                request, "registration/invalid_token.html", status=400,
            )
        except RegistrationAuthorizationError:
            return self._wrong_account_response(request)

        if pending.family_name:
            messages.success(
                request, "Your new family has been created.",
            )
        else:
            messages.success(
                request, "Your new account has been created.",
            )
        request.session.pop("registration_contact", None)
        return redirect(
            "shopping_list", family_slug=result.family.slug,
        )

    def _ambiguous_response(self, request):
        return render(
            request, "registration/cannot_complete.html",
            {
                "message": (
                    "This registration can't be completed automatically. "
                    "Please contact support."
                ),
            },
            status=409,
        )

    def _wrong_account_response(self, request):
        return render(
            request, "registration/cannot_complete.html",
            {
                "message": (
                    "This registration link is for a different account. "
                    "Please log out and try again with the correct account."
                ),
            },
            status=403,
        )
