"""Tests for public Family-admin self-registration (request -> email -> completion)."""
import re
from datetime import timedelta
from smtplib import SMTPException
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.test import Client, TestCase
from django.urls import resolve, reverse
from urllib.parse import urlsplit
from django.utils import timezone
from django.utils.html import escape

from allauth.account.models import EmailAddress
from allauth.account.adapter import get_adapter

from .models import Family, FamilyMembership, PendingFamilyAdminRegistration
from .registration import (
    InvalidRegistrationTokenError,
    PasswordPolicyError,
    RegistrationConflictError,
    complete_family_admin_registration_for_existing_user,
    complete_family_admin_registration_for_new_user,
    generate_registration_token,
    get_valid_pending_registration,
    hash_token,
    request_family_admin_registration,
)
from .templatetags.i18n_json import t


class LoginTemplateTests(TestCase):
    def test_login_page_renders_and_links_to_registration_homepage(self):
        response = self.client.get(reverse("account_login"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "account/login.html")
        registration_url = reverse("registration_start")
        self.assertContains(
            response,
            f'<a class="link" href="{registration_url}">'
            "register</a>",
            html=True,
        )

    def test_login_post_redirects_without_raising_noreversematch(self):
        # LOGIN_REDIRECT_URL must not be the now-parameterised 'shopping_list' # noqa
        # URL name; allauth's post-login redirect goes through the
        # homepage's membership-aware routing instead.
        family = Family.objects.create(name="Login Redirect Family")
        user = User.objects.create_user(
            username="login_redirect_user",
            email="login.redirect@example.com",
        password="pass1234") # noqa
        FamilyMembership.objects.create(
            family=family, user=user, display_name="LoginRedirect",
        )

        response = self.client.post(reverse("account_login"), {
            "login": "login.redirect@example.com",
            "password": "pass1234",
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("logged_out_homepage")) # noqa

        follow_up = self.client.get(response["Location"])
        self.assertRedirects(
            follow_up,
            reverse("shopping_list", kwargs={"family_slug": family.slug}), # noqa
        )

    def test_password_reset_still_works_by_email_for_a_generated_username(self): # noqa
        # Confirms password recovery is unaffected by the move to
        # opaque, auto-generated usernames (ACCOUNT_LOGIN_METHODS =
        # {"email"}): allauth's reset request form is itself always
        # email-based, regardless of login method, and the email it's
        # sent to resolves correctly even though the account's Django
        # username is now a meaningless internal identifier.
        family = Family.objects.create(name="Reset Family")
        user = User.objects.create_user(
            username="member_abc123",
            email="reset.target@example.com",
            password="a-very-strong-password-99",
        )
        FamilyMembership.objects.create(
            family=family, user=user, display_name="ResetTarget",
        )
        EmailAddress.objects.create(
            user=user, email="reset.target@example.com",
            verified=True, primary=True,
        )

        response = self.client.post(reverse("account_reset_password"), {
            "email": "reset.target@example.com",
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["reset.target@example.com"])
        self.assertIn("Hi ResetTarget,", mail.outbox[0].body)


class HomepageRoutingTests(TestCase):
    def test_anonymous_get_root_shows_welcome_page_with_two_choices(self):
        response = self.client.get(reverse("logged_out_homepage"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "I'm new here")
        self.assertContains(response, "I already have an account")
        # The welcome page must not contain the registration form itself.
        self.assertNotContains(response, "Family name")
        self.assertNotContains(response, "<form")

    def test_welcome_page_forwards_next_to_the_login_link(self):
        next_url = "/register/verify/some-token/"

        response = self.client.get(
            reverse("logged_out_homepage"), {"next": next_url},
        )

        self.assertEqual(response.status_code, 200)
        login_url = reverse("account_login")
        self.assertContains(
            response, f'href="{login_url}?next={next_url}"',
        )

    def test_welcome_page_login_link_has_no_next_when_none_was_supplied(self): # noqa
        response = self.client.get(reverse("logged_out_homepage"))

        self.assertEqual(response.status_code, 200)
        login_url = reverse("account_login")
        self.assertContains(response, f'href="{login_url}"')
        self.assertNotContains(response, f'href="{login_url}?next=')

    def test_authenticated_user_with_one_membership_is_redirected(self):
        family = Family.objects.create(name="Redirect Family")
        user = User.objects.create_user(username="redir_member", password="pass1234") # noqa
        FamilyMembership.objects.create(
            family=family, user=user, display_name="Redir",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("logged_out_homepage"))

        self.assertRedirects(
            response,
            reverse("shopping_list", kwargs={"family_slug": family.slug}), # noqa
        )

    def test_authenticated_user_without_family_gets_403(self):
        user = User.objects.create_user(username="no_family", password="pass1234") # noqa
        self.client.force_login(user)

        response = self.client.get(reverse("logged_out_homepage"))

        self.assertEqual(response.status_code, 403)
        # A friendly explanation and a way out -- not Django's bare
        # default Forbidden page -- and no suggestion that the user can
        # join a family themselves from here.
        self.assertContains(
            response, "does not currently belong to any family", status_code=403, # noqa
        )
        self.assertContains(response, "Log out", status_code=403)

    def test_superuser_without_family_is_redirected_to_admin(self):
        # A superuser with no family is the normal, by-design state --
        # not the same anomaly as an ordinary orphaned user, so this
        # must NOT show the 403 "no family" page.
        superuser = User.objects.create_superuser(
            username="admin_no_family",
        )
        self.client.force_login(superuser)

        response = self.client.get(reverse("logged_out_homepage"))

        self.assertRedirects(
            response, reverse("admin:index"), fetch_redirect_response=False,
        )

    def test_superuser_with_a_family_is_unaffected(self):
        # A superuser who ALSO happens to hold a membership (e.g. a dev
        # account) must still go through the ordinary membership-count
        # logic, unchanged.
        superuser = User.objects.create_superuser(
            username="admin_with_family",
        )
        family = Family.objects.create(name="Admin Family")
        FamilyMembership.objects.create(
            family=family, user=superuser, display_name="Admin",
        )
        self.client.force_login(superuser)

        response = self.client.get(reverse("logged_out_homepage"))

        self.assertRedirects(
            response,
            reverse("shopping_list", kwargs={"family_slug": family.slug}), # noqa
        )

    def test_authenticated_user_with_multiple_memberships_sees_chooser(self):
        user = User.objects.create_user(username="multi_home", password="pass1234") # noqa
        family_one = Family.objects.create(name="Family One")
        family_two = Family.objects.create(name="Family Two")
        FamilyMembership.objects.create(
            family=family_one, user=user, display_name="One",
        )
        FamilyMembership.objects.create(
            family=family_two, user=user, display_name="Two",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("logged_out_homepage"))

        self.assertRedirects(response, reverse("family_chooser"))

    def test_family_chooser_lists_only_current_users_memberships(self):
        user = User.objects.create_user(username="chooser_user", password="pass1234") # noqa
        other_user = User.objects.create_user(username="other_chooser", password="pass1234") # noqa
        family_mine = Family.objects.create(name="Mine")
        family_other = Family.objects.create(name="NotMine")
        FamilyMembership.objects.create(
            family=family_mine, user=user, display_name="Mine display",
        )
        FamilyMembership.objects.create(
            family=family_other, user=other_user, display_name="Other display", # noqa
        )
        self.client.force_login(user)

        response = self.client.get(reverse("family_chooser"))

        self.assertContains(response, "Mine")
        self.assertNotContains(response, "NotMine")
        self.assertNotContains(response, "does not currently belong")

    def test_welcome_page_redirects_to_homepage(self):
        response = self.client.get("/welcome_page/")
        self.assertRedirects(response, reverse("logged_out_homepage"))

    def test_signup_route_cannot_bypass_the_dedicated_flow(self):
        response = self.client.get(reverse("account_signup"))
        # allauth's is_open_for_signup() override closes this route; it
        # renders the "closed" page rather than the real signup form, and
        # must not create an account outside the token-verified flow.
        self.assertTemplateUsed(response, "account/signup_closed.html")
        self.assertTemplateNotUsed(response, "account/signup.html")
        self.assertEqual(User.objects.count(), 0)


class RegistrationRequestViewTests(TestCase):
    def test_get_shows_a_family_name_field(self):
        response = self.client.get(reverse("family_registration_request"))

        self.assertEqual(response.status_code, 200)
        self.assertIn("family_name", response.context["form"].fields)
        self.assertContains(response, "Family name")

    def test_blank_family_name_creates_no_pending_registration(self):
        self.client.post(reverse("family_registration_request"), {
            "admin_name": "Someone",
            "family_name": "",
            "email": "someone@example.com",
        })
        self.assertEqual(PendingFamilyAdminRegistration.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_invalid_email_creates_no_pending_registration(self):
        self.client.post(reverse("family_registration_request"), {
            "admin_name": "Someone",
            "family_name": "Some Family",
            "email": "not-an-email",
        })
        self.assertEqual(PendingFamilyAdminRegistration.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_blank_admin_name_creates_no_pending_registration(self):
        # The registering person's own name is required at request time
        # so it is never lost by the time completion happens.
        self.client.post(reverse("family_registration_request"), {
            "admin_name": "",
            "family_name": "Some Family",
            "email": "noname@example.com",
        })
        self.assertEqual(PendingFamilyAdminRegistration.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_valid_request_sends_one_email_and_creates_no_account_yet(self):
        response = self.client.post(reverse("family_registration_request"), {
            "admin_name": "New Admin",
            "family_name": "New Family",
            "email": "New.Admin@Example.com",
        })

        self.assertRedirects(
            response,
            reverse("registration_check_email") + "?mode=family",
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("New.Admin@Example.com".lower(), mail.outbox[0].to[0].lower()) # noqa
        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(Family.objects.count(), 0)
        self.assertEqual(FamilyMembership.objects.count(), 0)

    def test_pending_registration_stores_only_the_token_digest(self):
        self.client.post(reverse("family_registration_request"), {
            "admin_name": "Digest Admin",
            "family_name": "Digest Family",
            "email": "digest@example.com",
        })
        pending = PendingFamilyAdminRegistration.objects.get(
            email="digest@example.com",
        )
        raw_token = mail.outbox[0].body.split("verify/")[1].split("/")[0]

        self.assertNotEqual(pending.token_digest, raw_token)
        self.assertEqual(pending.token_digest, hash_token(raw_token))
        self.assertEqual(len(pending.token_digest), 64)

    def test_existing_email_is_rejected_with_login_help_without_sending(self):
        user = User.objects.create_user(
            username="existing", email="existing@example.com", password="pass1234", # noqa
        )
        family = Family.objects.create(name="Existing Family")
        FamilyMembership.objects.create(
            family=family, user=user, display_name="Existing",
        )

        EmailAddress.objects.create(
            user=user, email="alias@example.com", verified=True,
        )
        User.objects.create_user(username="other", email="other@example.com")
        for kind, details in (
            ("family", {"admin_name": "Existing Admin", "family_name": "Whatever"}),
            ("solo", {"name": "Existing Solo"}),
        ):
            for email in ("EXISTING@example.com", "ALIAS@example.com", "other@example.com"):
                with self.subTest(kind=kind, email=email):
                    response = self.client.post(
                        reverse(f"{kind}_registration_request"),
                        {**details, "email": email},
                    )
                    self.assertContains(response, escape(t("registration.email_registered")))
                    self.assertContains(response, f'href="{reverse("account_login")}"')
                    self.assertContains(response, f'href="{reverse("account_reset_password")}"')
                    self.assertContains(response, 'data-use-different-email')
                    self.assertContains(response, '<div data-registration-submit hidden>')
                    self.assertIn("email", response.context["form"].errors)
                    self.assertEqual(response.context["form"]["email"].value(), email)
                    for field, value in details.items():
                        self.assertEqual(response.context["form"][field].value(), value)
                    self.assertEqual(len(mail.outbox), 0)
                    self.assertFalse(PendingFamilyAdminRegistration.objects.exists())

    def test_duplicate_email_controls_are_localized_on_both_forms(self):
        User.objects.create_user(username="existing", email="existing@example.com")
        for language, message, action in (
            ("en", "An account already uses this email address.", "Use a different email address"),
            ("de", "Diese E-Mail-Adresse wird bereits für ein Konto verwendet.",
             "Andere E-Mail-Adresse verwenden"),
            ("es", "Ya existe una cuenta con esta dirección de correo electrónico.",
             "Usar otra dirección de correo electrónico"),
        ):
            self.client.cookies["django_language"] = language
            for kind, details in (
                ("family", {"admin_name": "A Person", "family_name": "A Family"}),
                ("solo", {"name": "A Person"}),
            ):
                with self.subTest(language=language, kind=kind):
                    response = self.client.post(reverse(f"{kind}_registration_request"), {
                        **details, "email": "existing@example.com",
                    })
                    self.assertContains(response, message)
                    self.assertContains(response, action)
                    self.assertContains(response, 'data-duplicate-email-error role="alert"')
                    self.assertContains(response, 'registration_duplicate_email.js')
                    self.assertContains(response, '<div data-registration-submit hidden>')

    def test_initial_and_invalid_email_forms_show_registration_action(self):
        for kind, details, label in (
            ("family", {"admin_name": "A Person", "family_name": "A Family"}, "Register my family"),
            ("solo", {"name": "A Person"}, "Register my account"),
        ):
            url = reverse(f"{kind}_registration_request")
            for response in (self.client.get(url), self.client.post(url, {
                **details, "email": "not-an-email",
            })):
                with self.subTest(kind=kind, method=response.request["REQUEST_METHOD"]):
                    self.assertContains(response, '<div data-registration-submit >')
                    self.assertContains(response, label)
                    self.assertNotContains(response, 'registration_duplicate_email.js')

    def test_resend_cooldown_prevents_immediate_duplicate_token(self):
        request_family_admin_registration(
            family_name="Cooldown Family", email="cooldown@example.com",
        )
        second = request_family_admin_registration(
            family_name="Cooldown Family", email="cooldown@example.com",
        )
        self.assertIsNone(second)
        self.assertEqual(
            PendingFamilyAdminRegistration.objects.filter(
                email="cooldown@example.com", consumed_at__isnull=True,
            ).count(),
            1,
        )


class RegistrationVerificationEmailTests(TestCase):
    def test_family_and_solo_receive_matching_text_and_html_links(self):
        for kind, data in (
            ("family", {
                "admin_name": "Family O'Applicant & co",
                "family_name": "Email <Family>",
                "email": "family.verification@example.com",
            }),
            ("solo", {
                "name": "Solo Applicant",
                "email": "solo.verification@example.com",
            }),
        ):
            with self.subTest(kind=kind):
                previous_count = len(mail.outbox)
                response = self.client.post(
                    reverse(f"{kind}_registration_request"), data,
                )
                self.assertEqual(response.status_code, 302)
                self.assertEqual(len(mail.outbox), previous_count + 1)
                message = mail.outbox[-1]
                raw_token = message.body.split("verify/")[1].split("/")[0]
                self.assertRegex(raw_token, r"\A[A-Za-z0-9_-]{32}\Z")
                completion_url = "http://testserver" + reverse(
                    "registration_complete", kwargs={"token": raw_token},
                )
                self.assertEqual(message.content_subtype, "plain")
                self.assertIn(completion_url, message.body)
                self.assertEqual(len(message.alternatives), 1)
                html_body, mimetype = message.alternatives[0]
                self.assertEqual(mimetype, "text/html")
                self.assertIn(
                    f'<a href="{completion_url}">Verify your email</a>',
                    html_body,
                )
                name = data.get("admin_name", data.get("name"))
                if kind == "family":
                    intro = (
                        f"Hi {name}, thanks for setting up {data['family_name']} "
                        "on Family Shopper. Verify your email to finish "
                        "setting up your family account."
                    )
                else:
                    intro = (
                        f"Hi {name}, thanks for signing up for Family Shopper. "
                        "Verify your email to finish setting up your account."
                    )
                self.assertIn(intro, message.body)
                self.assertIn(escape(intro), html_body)
                ignore = (
                    "If you didn't request this, you can safely ignore "
                    "this email."
                )
                self.assertTrue(message.body.rstrip().endswith(ignore))
                self.assertIn(f"<p>{ignore}</p>\n</body>", html_body)
                self.assertNotIn("admin account", message.body)
                inbox = self.client.get(response["Location"])
                self.assertContains(
                    inbox,
                    f"Thanks, {escape(name)}. We sent a verification email "
                    f"to {data['email']}.",
                )
                self.assertContains(inbox, "spam or junk folder")
                self.assertNotIn(data["email"], response["Location"])

    def test_account_email_greeting_uses_available_name(self):
        family = Family.objects.create(name="Account Email Family")
        known = User.objects.create_user(
            username="member_known", email="known@example.com",
        )
        FamilyMembership.objects.create(
            family=family, user=known, display_name="Known Recipient",
        )
        unnamed = User.objects.create_user(
            username="member_unnamed", email="unnamed@example.com",
        )
        for user, greeting in (
            (known, "Hi Known Recipient,"),
            (unnamed, "Hello,"),
        ):
            with self.subTest(user=user):
                message = get_adapter().render_mail(
                    "account/email/email_confirmation", user.email,
                    {"user": user, "activate_url": "http://testserver/confirm/"},
                )
                self.assertTrue(message.body.lstrip().startswith(greeting))
                self.assertNotIn(user.username, message.body)


class RegistrationEmailFailureTests(TestCase):
    def test_failure_is_visible_once_retains_values_and_allows_retry(self):
        for kind, data in (
            ("family", {
                "admin_name": "Family Applicant",
                "family_name": "Submitted Family",
                "email": "family.failure@example.com",
            }),
            ("solo", {
                "name": "Solo Applicant",
                "email": "solo.failure@example.com",
            }),
        ):
            with self.subTest(kind=kind):
                url = reverse(f"{kind}_registration_request")
                with patch(
                    "shopping_list.registration_views."
                    "send_registration_verification_email",
                    side_effect=SMTPException("Simulated SMTP diagnostic"),
                ) as send_email, self.assertLogs(
                    "shopping_list.registration_views", level="ERROR",
                ) as logs:
                    response = self.client.post(url, data)

                send_email.assert_called_once()
                self.assertContains(
                    response,
                    escape(t("registration.verification_email_failed")),
                    count=1, status_code=200,
                )
                self.assertContains(response, 'id="notificationModal"')
                self.assertContains(response, 'role="alert"')
                self.assertNotContains(response, "Simulated SMTP diagnostic")
                self.assertNotIn("registration_contact", self.client.session)
                self.assertIn("Simulated SMTP diagnostic", logs.output[0])
                for field, value in data.items():
                    self.assertEqual(
                        response.context["form"][field].value(), value,
                    )
                    self.assertContains(response, f'value="{value}"')
                pending = PendingFamilyAdminRegistration.objects.get(
                    email=data["email"],
                )
                self.assertIsNotNone(pending.consumed_at)
                self.assertEqual(User.objects.count(), 0)
                self.assertEqual(Family.objects.count(), 0)

                next_page = self.client.get(url)
                self.assertNotContains(
                    next_page,
                    escape(t("registration.verification_email_failed")),
                )
                with patch(
                    "shopping_list.registration_views."
                    "send_registration_verification_email",
                ) as retry_email:
                    retried = self.client.post(url, data)
                retry_email.assert_called_once()
                self.assertRedirects(
                    retried,
                    reverse("registration_check_email") + f"?mode={kind}",
                )
                self.assertEqual(
                    PendingFamilyAdminRegistration.objects.filter(
                        email=data["email"], consumed_at__isnull=True,
                    ).count(),
                    1,
                )


class RegistrationStartViewTests(TestCase):
    def test_anonymous_get_shows_solo_and_family_choices(self):
        response = self.client.get(reverse("registration_start"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "I'll be using the app alone")
        self.assertContains(response, "I'll be using the app with my family") # noqa
        self.assertContains(
            response, f'href="{reverse("solo_registration_request")}"',
        )
        self.assertContains(
            response, f'href="{reverse("family_registration_request")}"',
        )

    def test_authenticated_user_is_redirected_away(self):
        family = Family.objects.create(name="Redirect Family")
        user = User.objects.create_user(
            username="start_member", password="pass1234",
        )
        FamilyMembership.objects.create(
            family=family, user=user, display_name="Member",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("registration_start"))

        self.assertRedirects(
            response,
            reverse("shopping_list", kwargs={"family_slug": family.slug}), # noqa
        )


class SoloRegistrationRequestViewTests(TestCase):
    def test_get_shows_name_and_email_form(self):
        response = self.client.get(reverse("solo_registration_request"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your name")

    def test_get_does_not_show_a_family_name_field(self):
        # Solo registration never asks for a family name -- it defaults
        # to whatever username the person picks at completion instead.
        response = self.client.get(reverse("solo_registration_request"))

        self.assertNotIn("family_name", response.context["form"].fields)
        self.assertNotContains(response, "Family name")

    def test_blank_name_creates_no_pending_registration(self):
        self.client.post(reverse("solo_registration_request"), {
            "name": "",
            "email": "soloblank@example.com",
        })
        self.assertEqual(PendingFamilyAdminRegistration.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_valid_request_sends_one_email_and_creates_no_account_yet(self):
        response = self.client.post(reverse("solo_registration_request"), {
            "name": "Jaime Hyland",
            "email": "solo.new@example.com",
        })

        self.assertRedirects(
            response,
            reverse("registration_check_email") + "?mode=solo",
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(Family.objects.count(), 0)

        pending = PendingFamilyAdminRegistration.objects.get(
            email="solo.new@example.com",
        )
        # No family name is collected at request time for solo
        # registration; it's left blank and only resolved once a
        # username is chosen at completion.
        self.assertEqual(pending.family_name, "")

    def test_solo_check_email_page_refers_to_account_not_family(self):
        response = self.client.get(
            reverse("registration_check_email") + "?mode=solo",
        )

        self.assertContains(response, "create your account")
        self.assertNotContains(response, "register a family")

    def test_family_check_email_page_still_mentions_family(self):
        response = self.client.get(
            reverse("registration_check_email") + "?mode=family",
        )

        self.assertContains(response, "register a family")

    def test_completion_defaults_the_family_name_to_the_display_name(self): # noqa
        result = request_family_admin_registration(
            family_name="", email="solo.complete@example.com",
            display_name="Solo Applicant",
        )

        response = self.client.post(
            reverse(
                "registration_complete",
                kwargs={"token": result.raw_token},
            ),
            {
                "password1": "a-very-strong-password-99",
                "password2": "a-very-strong-password-99",
                "display_name": "",
            },
        )

        family = Family.objects.get(name="Solo Applicant")
        self.assertRedirects(
            response,
            reverse("shopping_list", kwargs={"family_slug": family.slug}),
        )
        self.assertEqual(family.memberships.count(), 1)
        self.assertTrue(family.is_solo)
        membership = family.memberships.get()
        self.assertTrue(membership.user.username.startswith("member_"))
        self.assertEqual(membership.role, FamilyMembership.Role.ADMIN)

    def test_full_solo_signup_journey_names_the_family_after_the_display_name(self): # noqa
        self.client.post(reverse("solo_registration_request"), {
            "name": "Jaime Hyland",
            "email": "solo.fulljourney@example.com",
        })
        raw_token = mail.outbox[-1].body.split("verify/")[1].split("/")[0]

        response = self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token}),
            {
                "password1": "a-very-strong-password-99",
                "password2": "a-very-strong-password-99",
                "display_name": "",
            },
        )

        self.assertEqual(response.status_code, 302)
        family = Family.objects.get(name="Jaime Hyland")
        membership = family.memberships.get()
        # The person's own name is still kept as their display name --
        # the family name defaults to that same name too, since there
        # is no username for either to default to any more.
        self.assertEqual(membership.display_name, "Jaime Hyland")
        self.assertTrue(membership.user.username.startswith("member_"))


class ApplicantNameCarriedThroughTests(TestCase):
    """
    The applicant's own name, entered at request time (solo or family),
    must survive to completion -- it must not be silently dropped in
    favour of the username just because the account didn't exist yet
    when the name was typed.
    """

    def _raw_token_from_outbox(self):
        return mail.outbox[-1].body.split("verify/")[1].split("/")[0]

    def test_family_request_stores_the_admins_name_on_the_pending_registration(self): # noqa
        self.client.post(reverse("family_registration_request"), {
            "admin_name": "Jamie Doe",
            "family_name": "Doe Family",
            "email": "jamie@example.com",
        })

        pending = PendingFamilyAdminRegistration.objects.get(
            email="jamie@example.com",
        )
        self.assertEqual(pending.display_name, "Jamie Doe")

    def test_solo_request_stores_the_persons_name_on_the_pending_registration(self): # noqa
        self.client.post(reverse("solo_registration_request"), {
            "name": "Solo Person",
            "email": "solo.carry@example.com",
        })

        pending = PendingFamilyAdminRegistration.objects.get(
            email="solo.carry@example.com",
        )
        self.assertEqual(pending.display_name, "Solo Person")

    def test_completion_form_is_prefilled_with_the_stored_name(self):
        result = request_family_admin_registration(
            family_name="Doe Family", email="jamie2@example.com",
            display_name="Jamie Doe",
        )

        response = self.client.get(
            reverse(
                "registration_complete", kwargs={"token": result.raw_token},
            ),
        )

        self.assertContains(response, 'value="Jamie Doe"')

    def test_leaving_display_name_blank_at_completion_keeps_the_original_name(self): # noqa
        result = request_family_admin_registration(
            family_name="Doe Family", email="jamie3@example.com",
            display_name="Jamie Doe",
        )

        response = self.client.post(
            reverse(
                "registration_complete", kwargs={"token": result.raw_token},
            ),
            {
                "password1": "a-very-strong-password-99",
                "password2": "a-very-strong-password-99",
                "display_name": "",
            },
        )

        self.assertEqual(response.status_code, 302)
        membership = FamilyMembership.objects.get(
            user__email="jamie3@example.com",
        )
        self.assertEqual(membership.display_name, "Jamie Doe")

    def test_full_solo_journey_keeps_the_name_without_retyping_it(self):
        self.client.post(reverse("solo_registration_request"), {
            "name": "Solo Person",
            "email": "solo.journey@example.com",
        })
        raw_token = self._raw_token_from_outbox()

        response = self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token}),
            {
                "password1": "a-very-strong-password-99",
                "password2": "a-very-strong-password-99",
                "display_name": "",
            },
        )

        self.assertEqual(response.status_code, 302)
        membership = FamilyMembership.objects.get(
            user__email="solo.journey@example.com",
        )
        self.assertEqual(membership.display_name, "Solo Person")

    def test_solo_completion_shows_account_created_not_family_created(self): # noqa
        self.client.post(reverse("solo_registration_request"), {
            "name": "Solo Welcome", "email": "solo.welcome@example.com",
        })
        raw_token = self._raw_token_from_outbox()

        response = self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token}),
            {
                "password1": "a-very-strong-password-99",
                "password2": "a-very-strong-password-99",
                "display_name": "",
            },
            follow=True,
        )

        self.assertContains(response, "Your account has been created.")
        self.assertNotContains(response, "Your family has been created.")

    def test_family_completion_still_shows_family_created_message(self):
        result = request_family_admin_registration(
            family_name="Welcome Family", email="family.welcome@example.com",
        )

        response = self.client.post(
            reverse(
                "registration_complete", kwargs={"token": result.raw_token},
            ),
            {
                "password1": "a-very-strong-password-99",
                "password2": "a-very-strong-password-99",
                "display_name": "",
            },
            follow=True,
        )

        self.assertContains(response, "Your family has been created.")

    def test_solo_completion_page_hides_the_family_display_name_field(self):
        self.client.post(reverse("solo_registration_request"), {
            "name": "Solo NoFamily", "email": "solo.nofamily@example.com",
        })
        raw_token = self._raw_token_from_outbox()

        response = self.client.get(
            reverse("registration_complete", kwargs={"token": raw_token}),
        )

        self.assertNotContains(response, "display name in this family")
        self.assertContains(response, "Create my account")
        self.assertNotContains(response, "Create my family")

    def test_family_completion_page_still_shows_the_display_name_field(self):
        result = request_family_admin_registration(
            family_name="Still Shown Family", email="stillshown@example.com",
        )

        response = self.client.get(
            reverse(
                "registration_complete", kwargs={"token": result.raw_token},
            ),
        )

        self.assertContains(response, "display name in this family")
        self.assertContains(response, "Create my family")


class NavigationAuthStateTests(TestCase):
    """
    The nav bar and the "logged in as .../not logged in" message must
    never contradict each other -- in particular, an anonymous visitor
    must never be offered "Log out".
    """

    def test_anonymous_visitor_sees_consistent_logged_out_state(self):
        response = self.client.get(reverse("registration_start"))

        self.assertContains(response, "You are not logged in")
        self.assertNotContains(response, ">Log out<")
        self.assertContains(response, ">Log in<")

    def test_anonymous_visitor_on_family_request_page_sees_consistent_state(self): # noqa
        response = self.client.get(reverse("family_registration_request"))

        self.assertContains(response, "You are not logged in")
        self.assertNotContains(response, ">Log out<")

    def test_anonymous_visitor_on_solo_request_page_sees_consistent_state(self): # noqa
        response = self.client.get(reverse("solo_registration_request"))

        self.assertContains(response, "You are not logged in")
        self.assertNotContains(response, ">Log out<")

    def test_authenticated_ordinary_member_sees_consistent_logged_in_state(self): # noqa
        family = Family.objects.create(name="Nav Family")
        user = User.objects.create_user(
            username="nav_child", password="pass1234",
        )
        FamilyMembership.objects.create(
            family=family, user=user, display_name="Child",
            role=FamilyMembership.Role.MEMBER,
        )
        self.client.force_login(user)

        response = self.client.get(
            reverse("shopping_list", kwargs={"family_slug": family.slug}),
        )

        self.assertContains(
            response, "You are logged in as Child (Nav Family)",
        )
        self.assertContains(response, "Logout")


class FamilyChooserAccessTests(TestCase):
    def test_anonymous_visitor_is_redirected_to_login_instead_of_shown_the_page(self): # noqa
        response = self.client.get(reverse("family_chooser"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("logged_out_homepage"), response["Location"])
        self.assertIn("next=", response["Location"])

    def test_no_memberships_keeps_no_family_flow(self):
        user = User.objects.create_user(username="chooser_no_family")
        self.client.force_login(user)

        response = self.client.get(reverse("family_chooser"))

        self.assertContains(response, "No family membership")
        self.assertContains(response, "does not currently belong to any family")
        self.assertContains(response, "Log out")
        self.assertNotContains(response, "You belong to more than one family.")

    def test_one_membership_shows_its_family_in_each_language(self):
        user = User.objects.create_user(username="chooser_one_family")
        other_user = User.objects.create_user(username="chooser_other_user")
        family = Family.objects.create(name="A & B")
        other_family = Family.objects.create(name="Other family")
        FamilyMembership.objects.create(
            family=family, user=user, display_name="Member",
        )
        FamilyMembership.objects.create(
            family=other_family, user=other_user, display_name="Other",
        )
        self.client.force_login(user)

        for language, message in (
            ("en", "Your family is A &amp; B."),
            ("de", "Deine Familie ist A &amp; B."),
            ("es", "Tu familia es A &amp; B."),
        ):
            with self.subTest(language=language):
                response = self.client.get(
                    reverse("family_chooser"), HTTP_ACCEPT_LANGUAGE=language,
                )
                self.assertContains(response, message)
                self.assertNotContains(response, "Other family")

    def test_multiple_memberships_show_plural_message_in_each_language(self):
        user = User.objects.create_user(username="chooser_two_families")
        for name in ("Family One", "Family Two"):
            family = Family.objects.create(name=name)
            FamilyMembership.objects.create(
                family=family, user=user, display_name="Member",
            )
        self.client.force_login(user)

        for language, message in (
            ("en", "You belong to more than one family."),
            ("de", "Du gehörst zu mehr als einer Familie."),
            ("es", "Perteneces a más de una familia."),
        ):
            with self.subTest(language=language):
                response = self.client.get(
                    reverse("family_chooser"), HTTP_ACCEPT_LANGUAGE=language,
                )
                self.assertContains(response, message)
                self.assertContains(response, "Family One")
                self.assertContains(response, "Family Two")


class RegistrationCompletionViewTests(TestCase):
    def test_signed_out_email_link_displays_password_form_and_completes_signup(self):
        for kind, data in (
            ("solo", {"name": "Fresh Solo", "email": "fresh.solo@example.com"}),
            ("family", {
                "admin_name": "Fresh Admin", "family_name": "Fresh Family",
                "email": "fresh.family@example.com",
            }),
        ):
            with self.subTest(kind=kind):
                applicant = Client(enforce_csrf_checks=True)
                request_url = reverse(f"{kind}_registration_request")
                applicant.get(request_url)
                response = applicant.post(request_url, data, HTTP_X_CSRFTOKEN=(
                    applicant.cookies["csrftoken"].value
                ))
                self.assertEqual(response.status_code, 302)
                email_url = re.search(
                    r"https?://[^\s]+/register/verify/[^\s]+/", mail.outbox[-1].body,
                ).group()
                path = urlsplit(email_url).path
                self.assertEqual(resolve(path).url_name, "registration_complete")
                visitor = Client(enforce_csrf_checks=True)
                response = visitor.get(email_url)
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, "registration/complete.html")
                self.assertContains(response, 'name="password1"')
                self.assertContains(response, 'name="password2"')
                self.assertFalse(response.wsgi_request.user.is_authenticated)
                self.assertEqual(
                    visitor.post(email_url, self._new_user_payload()).status_code, 403,
                )
                response = visitor.post(
                    email_url, self._new_user_payload(),
                    HTTP_X_CSRFTOKEN=visitor.cookies["csrftoken"].value,
                )
                user = User.objects.get(email=data["email"])
                membership = FamilyMembership.objects.get(user=user)
                shopping_list_url = reverse("shopping_list", kwargs={
                    "family_slug": membership.family.slug,
                })
                destination = (
                    shopping_list_url if kind == "solo" else
                    reverse("starter_welcome", kwargs={
                        "family_slug": membership.family.slug,
                    }) + "?signup=1"
                )
                self.assertRedirects(response, destination)
                if kind == "family":
                    self.assertContains(visitor.get(response["Location"]), reverse(
                        "starter_finish_signup",
                        kwargs={"family_slug": membership.family.slug},
                    ))
                self.assertEqual(visitor.get(shopping_list_url).status_code, 200)

    def _request_registration(self, email="complete@example.com", family_name="Complete Family"): # noqa
        result = request_family_admin_registration(
            family_name=family_name, email=email,
        )
        return result.raw_token, result.pending_registration

    def _new_user_payload(self):
        return {
            "password1": "a-very-strong-password-99",
            "password2": "a-very-strong-password-99",
            "display_name": "",
        }

    def test_get_with_valid_token_shows_form_without_consuming(self):
        now = timezone.now()
        with patch("shopping_list.registration.timezone.now", return_value=now):
            raw_token, pending = self._request_registration()
        self.assertEqual(pending.expires_at, now + timedelta(minutes=30))

        response = self.client.get(
            reverse("registration_complete", kwargs={"token": raw_token}),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Complete Family")
        pending.refresh_from_db()
        self.assertIsNone(pending.consumed_at)

    def test_legacy_token_can_be_opened_and_completed(self):
        raw_token = "L" * 64
        pending = PendingFamilyAdminRegistration.objects.create(
            email="legacy@example.com", family_name="Legacy Family",
            token_digest=hash_token(raw_token),
            expires_at=timezone.now() + timedelta(minutes=30),
        )
        url = reverse("registration_complete", kwargs={"token": raw_token})

        self.assertContains(self.client.get(url), "Legacy Family")
        pending.refresh_from_db()
        self.assertIsNone(pending.consumed_at)

        response = self.client.post(url, self._new_user_payload())

        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.filter(email="legacy@example.com").exists())
        self.assertFalse(
            PendingFamilyAdminRegistration.objects.filter(pk=pending.pk).exists(),
        )

    def test_get_with_invalid_token_shows_invalid_token_page(self):
        response = self.client.get(
            reverse("registration_complete", kwargs={"token": "not-a-real-token"}), # noqa
        )
        self.assertEqual(response.status_code, 400)

    def test_completion_page_does_not_offer_a_family_name_field_to_re_enter(self): # noqa
        # The family name is shown (as a heading, from the pending
        # registration) but must never be a re-enterable form field --
        # it was already supplied at the initial request stage.
        raw_token, _pending = self._request_registration()

        response = self.client.get(
            reverse("registration_complete", kwargs={"token": raw_token}),
        )

        self.assertNotIn("family_name", response.context["form"].fields)

    def test_family_journey_carries_the_family_name_through_without_retyping_it(self): # noqa
        self.client.post(reverse("family_registration_request"), {
            "admin_name": "Jordan Doe",
            "family_name": "The Does",
            "email": "family.journey@example.com",
        })
        raw_token = mail.outbox[-1].body.split("verify/")[1].split("/")[0]

        get_response = self.client.get(
            reverse("registration_complete", kwargs={"token": raw_token}),
        )
        self.assertContains(get_response, "The Does")

        post_response = self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token}),
            self._new_user_payload(),
        )

        self.assertEqual(post_response.status_code, 302)
        family = Family.objects.get(name="The Does")
        self.assertTrue(
            family.memberships.get().user.username.startswith("member_"),
        )

    def test_successful_completion_creates_user_family_and_admin_membership(self): # noqa
        raw_token, _pending = self._request_registration(
            email="admin2@example.com", family_name="Successful Family",
        )

        response = self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token}),
            self._new_user_payload(),
        )

        family = Family.objects.get(name="Successful Family")
        self.assertRedirects(
            response,
            reverse("starter_welcome", kwargs={"family_slug": family.slug}) + "?signup=1",
        )
        self.assertEqual(User.objects.filter(email="admin2@example.com").count(), 1) # noqa

        user = User.objects.get(email="admin2@example.com")
        self.assertTrue(user.username.startswith("member_"))
        membership = FamilyMembership.objects.get(user=user)
        self.assertEqual(membership.role, FamilyMembership.Role.ADMIN)
        self.assertEqual(membership.family.name, "Successful Family")
        self.assertFalse(membership.family.is_solo)
        # The pending registration is deleted, not merely marked
        # consumed, once it has been successfully fulfilled.
        self.assertFalse(
            PendingFamilyAdminRegistration.objects.filter(
                email="admin2@example.com",
            ).exists(),
        )

    def test_completion_creates_primary_verified_email_address(self):
        raw_token, _pending = self._request_registration(
            email="verified@example.com", family_name="Verified Family",
        )
        self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token}),
            self._new_user_payload(),
        )

        user = User.objects.get(email="verified@example.com")
        email_address = EmailAddress.objects.get(user=user)
        self.assertTrue(email_address.verified)
        self.assertTrue(email_address.primary)
        self.assertEqual(email_address.email, "verified@example.com")

    def test_duplicate_family_names_are_allowed_with_different_public_ids(self): # noqa
        raw_token_a, _ = self._request_registration(
            email="dup-a@example.com", family_name="Same Name",
        )
        raw_token_b, _ = self._request_registration(
            email="dup-b@example.com", family_name="Same Name",
        )

        self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token_a}),
            self._new_user_payload(),
        )
        self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token_b}),
            self._new_user_payload(),
        )

        families = Family.objects.filter(name="Same Name")
        self.assertEqual(families.count(), 2)
        public_ids = {family.public_id for family in families}
        self.assertEqual(len(public_ids), 2)

    def test_expired_token_cannot_create_account(self):
        raw_token, pending = self._request_registration(
            email="expired@example.com", family_name="Expired Family",
        )
        pending.expires_at = timezone.now() - timedelta(minutes=1)
        pending.save(update_fields=["expires_at"])
        self.assertEqual(
            self.client.get(
                reverse("registration_complete", kwargs={"token": raw_token}),
            ).status_code,
            400,
        )

        response = self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token}),
            self._new_user_payload(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(User.objects.count(), 0)

    def test_invalid_token_post_cannot_create_account(self):
        response = self.client.post(
            reverse("registration_complete", kwargs={"token": "bogus-token"}),
            self._new_user_payload(),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(User.objects.count(), 0)

    def test_already_consumed_token_cannot_be_reused(self):
        raw_token, _pending = self._request_registration(
            email="reused@example.com", family_name="Reused Family",
        )
        self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token}),
            self._new_user_payload(),
        )

        response = self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token}),
            self._new_user_payload(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            self.client.get(
                reverse("registration_complete", kwargs={"token": raw_token}),
            ).status_code,
            400,
        )
        self.assertEqual(User.objects.count(), 1)

    def test_email_collision_at_completion_time_rolls_back_everything(self):
        raw_token, pending = self._request_registration(
            email="race@example.com", family_name="Race Family",
        )
        # Simulate someone else claiming this email after the request but
        # before completion.
        User.objects.create_user(
            username="already_here", email="race@example.com", password="x", # noqa
        )

        with self.assertRaises(RegistrationConflictError):
            complete_family_admin_registration_for_new_user(
                raw_token=raw_token,
                password="strong-password-99",
            )

        self.assertEqual(User.objects.count(), 1)
        self.assertFalse(Family.objects.filter(name="Race Family").exists())
        pending.refresh_from_db()
        self.assertIsNone(pending.consumed_at)

    def test_weak_password_is_rejected_by_the_service_itself(self):
        raw_token, _pending = self._request_registration(
            email="weak@example.com", family_name="Weak Family",
        )

        with self.assertRaises(PasswordPolicyError):
            complete_family_admin_registration_for_new_user(
                raw_token=raw_token, password="12345",
            )

        self.assertEqual(User.objects.count(), 0)
        self.assertFalse(Family.objects.filter(name="Weak Family").exists())


class ExistingEmailRegistrationTests(TestCase):
    def setUp(self):
        self.existing_user = User.objects.create_user(
            username="existing_owner", email="owner@example.com",
            password="pass1234",
        )
        self.first_family = Family.objects.create(name="First Family")
        FamilyMembership.objects.create(
            family=self.first_family, user=self.existing_user,
            display_name="Owner",
        )

    def _request(self, family_name="Second Family"):
        result = request_family_admin_registration(
            family_name=family_name, email="owner@example.com",
        )
        return result.raw_token

    def test_anonymous_get_redirects_to_login_preserving_next(self):
        raw_token = self._request()

        response = self.client.get(
            reverse("registration_complete", kwargs={"token": raw_token}),
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("next=", response["Location"])
        self.assertIn(raw_token, response["Location"])

    def test_full_redirect_chain_returns_to_verification_after_login(self):
        # Reproduces the originally reported bug: an unauthenticated user
        # clicking an email-verification link must be able to get all
        # the way back to that same link after logging in, via the
        # welcome page -- not get stranded there.
        self.existing_user.set_password("a-known-test-password-99")
        self.existing_user.save()
        raw_token = self._request()
        verify_url = reverse(
            "registration_complete", kwargs={"token": raw_token},
        )

        redirect_to_homepage = self.client.get(verify_url)
        self.assertEqual(redirect_to_homepage.status_code, 302)
        homepage_url = redirect_to_homepage["Location"]

        homepage_response = self.client.get(homepage_url)
        self.assertEqual(homepage_response.status_code, 200)

        login_path = reverse("account_login")
        # base.html's persistent nav bar also has a plain "Log in" link
        # (which never forwards `next`); the one we actually want is the
        # "I already have an account" call-to-action in the page body.
        candidates = re.findall(
            rf'href="({re.escape(login_path)}[^"]*)"',
            homepage_response.content.decode(),
        )
        login_link = next(
            (c for c in candidates if "next=" in c), None,
        )
        self.assertIsNotNone(
            login_link,
            "No login link forwarding 'next' was found on the welcome page", # noqa
        )
        login_link = login_link.replace("&amp;", "&")

        login_response = self.client.post(login_link, {
            "login": "owner@example.com",
            "password": "a-known-test-password-99",
        })

        self.assertRedirects(
            login_response, verify_url, fetch_redirect_response=False,
        )

    def test_completion_requires_login_to_the_matching_account(self):
        raw_token = self._request()
        self.client.login(username="existing_owner", password="pass1234")

        response = self.client.get(
            reverse("registration_complete", kwargs={"token": raw_token}),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Second Family")

    def test_different_logged_in_account_cannot_consume_the_token(self):
        raw_token = self._request()
        User.objects.create_user(username="someone_else", password="pass1234") # noqa
        self.client.login(username="someone_else", password="pass1234")

        response = self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token}),
            {"display_name": ""},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Family.objects.filter(name="Second Family").exists()) # noqa

    def test_existing_email_completion_creates_second_admin_membership_without_new_user(self): # noqa
        raw_token = self._request()
        self.client.login(username="existing_owner", password="pass1234")

        response = self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token}),
            {"display_name": "Owner Two"},
        )

        self.assertEqual(User.objects.count(), 1)
        new_family = Family.objects.get(name="Second Family")
        self.assertRedirects(
            response,
            reverse("shopping_list", kwargs={"family_slug": new_family.slug}), # noqa
        )
        memberships = FamilyMembership.objects.filter(user=self.existing_user) # noqa
        self.assertEqual(memberships.count(), 2)
        new_membership = memberships.get(family=new_family)
        self.assertEqual(new_membership.role, FamilyMembership.Role.ADMIN)
        self.assertEqual(new_membership.display_name, "Owner Two")

        # Still only one EmailAddress row for this address; not duplicated.
        self.assertEqual(
            EmailAddress.objects.filter(
                user=self.existing_user, email__iexact="owner@example.com",
            ).count(),
            1,
        )
        # The pending registration is deleted, not merely marked
        # consumed, once it has been successfully fulfilled.
        self.assertFalse(
            PendingFamilyAdminRegistration.objects.filter(
                email="owner@example.com",
            ).exists(),
        )

    def test_solo_request_for_existing_account_shows_account_created_message(self): # noqa
        raw_token = self._request(family_name="")
        self.client.force_login(self.existing_user)

        response = self.client.post(
            reverse("registration_complete", kwargs={"token": raw_token}),
            {"display_name": ""}, follow=True,
        )

        self.assertContains(response, "Your new account has been created.")
        self.assertNotContains(response, "Your new family has been created.") # noqa
        self.assertTrue(
            Family.objects.get(name="Owner").is_solo,
        )

    def test_solo_request_for_existing_account_hides_family_display_name_field(self): # noqa
        raw_token = self._request(family_name="")
        self.client.force_login(self.existing_user)

        response = self.client.get(
            reverse("registration_complete", kwargs={"token": raw_token}),
        )

        self.assertNotContains(response, "display name in this family")
        self.assertContains(response, "Confirm my account")
        self.assertNotContains(response, "Create this family")

    def test_service_function_directly_for_existing_user(self):
        raw_token = self._request(family_name="Direct Service Family")

        result = complete_family_admin_registration_for_existing_user(
            raw_token=raw_token, user=self.existing_user,
            display_name="Direct",
        )

        self.assertEqual(result.family.name, "Direct Service Family")
        self.assertFalse(result.family.is_solo)
        self.assertEqual(result.membership.display_name, "Direct")
        self.assertEqual(User.objects.count(), 1)
        self.assertFalse(
            PendingFamilyAdminRegistration.objects.filter(
                email="owner@example.com",
            ).exists(),
        )


class RegistrationServiceUnitTests(TestCase):
    """Exercise the framework-neutral service layer directly."""

    def test_generate_registration_token_returns_matching_digest(self):
        raw_token, digest = generate_registration_token()
        self.assertEqual(digest, hash_token(raw_token))
        self.assertEqual(len(digest), 64)

    def test_request_registration_supersedes_previous_active_token(self):
        first = request_family_admin_registration(
            family_name="First", email="super@example.com",
        )
        # Move past the cooldown so the second request is not suppressed.
        PendingFamilyAdminRegistration.objects.filter(
            email="super@example.com",
        ).update(created_at=timezone.now() - timedelta(minutes=5))
        second = request_family_admin_registration(
            family_name="Second", email="super@example.com",
        )

        with self.assertRaises(InvalidRegistrationTokenError):
            get_valid_pending_registration(first.raw_token)

        # The newer token is still valid.
        pending = get_valid_pending_registration(second.raw_token)
        self.assertEqual(pending.family_name, "Second")

    def test_complete_registration_end_to_end(self):
        result = request_family_admin_registration(
            family_name="Service Family", email="service@example.com",
            display_name="Service Admin",
        )

        completion = complete_family_admin_registration_for_new_user(
            raw_token=result.raw_token,
            password="a-strong-password-99",
        )

        self.assertTrue(completion.user.username.startswith("member_"))
        self.assertEqual(completion.family.name, "Service Family")
        self.assertEqual(completion.membership.role, FamilyMembership.Role.ADMIN) # noqa
        self.assertEqual(completion.membership.display_name, "Service Admin") # noqa
        self.assertFalse(
            PendingFamilyAdminRegistration.objects.filter(
                email="service@example.com",
            ).exists(),
        )


class ExistingMemberWithoutEmailTests(TestCase):
    def test_member_without_email_can_still_log_in(self):
        family = Family.objects.create(name="No Email Family")
        user = User.objects.create_user(
            username="no_email_member", password="pass1234",
        )
        FamilyMembership.objects.create(
            family=family, user=user, display_name="NoEmail",
        )
        self.assertEqual(user.email, "")

        logged_in = self.client.login(
            username="no_email_member", password="pass1234",
        )

        self.assertTrue(logged_in)


class FamilyPublicIdTests(TestCase):
    def test_families_get_distinct_public_ids(self):
        family_a = Family.objects.create(name="A")
        family_b = Family.objects.create(name="B")
        self.assertNotEqual(family_a.public_id, family_b.public_id)
        self.assertIsNotNone(family_a.public_id)
