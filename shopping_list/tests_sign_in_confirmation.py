from django.contrib import messages
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils.html import escape

from .models import Family, FamilyMembership


class SignInConfirmationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="member_hidden_identifier", email="signin@example.com",
            password="signin-test-pass-39",
        )
        self.family = Family.objects.create(name="Sign-in family")
        FamilyMembership.objects.create(
            family=self.family, user=self.user, display_name="Friendly Name",
        )

    def sign_in(self, password="signin-test-pass-39", language="en"):
        return self.client.post(reverse("account_login"), {
            "login": self.user.email, "password": password,
        }, follow=True, HTTP_ACCEPT_LANGUAGE=language)

    def test_success_modal_is_translated_identifier_free_and_shown_once(self):
        for language, text, membership_text in (
            ("en", "You're signed in.", "You're logged in as a member of the Sign-in family family, where you are known as Friendly Name."),
            ("de", "Du bist angemeldet.", "Du bist als Mitglied der Familie Sign-in family angemeldet, wo du als Friendly Name bekannt bist."),
            ("es", "Has iniciado sesión.", "Has iniciado sesión como miembro de la familia Sign-in family, donde te conocen como Friendly Name."),
        ):
            with self.subTest(language=language):
                self.client.logout()
                response = self.sign_in(language=language)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.request["PATH_INFO"],
                    reverse("shopping_list", kwargs={"family_slug": self.family.slug}),
                )
                self.assertContains(response, 'id="notificationModal"', count=1)
                self.assertContains(response, escape(text))
                self.assertContains(response, escape(membership_text))
                self.assertNotContains(response, self.user.username)
                self.assertNotContains(response, "Successfully signed in as")
                self.assertEqual(list(response.context["messages"]), [])
                refreshed = self.client.get(response.request["PATH_INFO"])
                self.assertNotContains(refreshed, 'id="notificationModal"')

    def test_multiple_families_show_confirmation_on_unchanged_chooser_destination(self):
        other = Family.objects.create(name="Other sign-in family")
        FamilyMembership.objects.create(
            family=other, user=self.user, display_name="Other Name",
        )
        response = self.sign_in()
        self.assertEqual(response.request["PATH_INFO"], reverse("family_chooser"))
        self.assertContains(response, 'id="notificationModal"', count=1)
        self.assertContains(response, escape(
            "You're logged in as a member of the Sign-in family family, where you are known as Friendly Name.",
        ))
        self.assertContains(response, escape(
            "You're logged in as a member of the Other sign-in family family, where you are known as Other Name.",
        ))
        self.assertNotContains(response, self.user.username)

    def test_family_destination_uses_its_own_name_and_escapes_entered_names(self):
        other = Family.objects.create(name="Other <family>")
        FamilyMembership.objects.create(
            family=other, user=self.user, display_name="Other <name>",
        )
        response = self.client.post(reverse("account_login"), {
            "login": self.user.email, "password": "signin-test-pass-39",
            "next": reverse("shopping_list", kwargs={"family_slug": other.slug}),
        }, follow=True)
        self.assertEqual(response.request["PATH_INFO"], reverse(
            "shopping_list", kwargs={"family_slug": other.slug},
        ))
        modal = response.content.decode().split('id="notificationModal"', 1)[1]
        self.assertIn(escape(
            "You're logged in as a member of the Other <family> family, where you are known as Other <name>.",
        ), modal)
        self.assertNotIn("where you are known as Friendly Name.", modal)
        self.assertNotIn("<family>", modal)
        self.assertNotIn("<name>", modal)
        self.assertNotIn(self.user.username, modal)

    def test_failed_login_keeps_validation_feedback_without_confirmation(self):
        response = self.sign_in(password="incorrect")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertNotContains(response, 'id="notificationModal"')
        self.assertNotIn("show_sign_in_confirmation", self.client.session)

    def test_other_adapter_messages_are_preserved(self):
        from allauth.account.adapter import get_adapter
        from django.contrib.messages import get_messages
        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.test import RequestFactory

        request = RequestFactory().get("/")
        request.session = {}
        request._messages = FallbackStorage(request)
        get_adapter().add_message(request, messages.ERROR, message="Keep this error.")
        self.assertEqual(
            [str(message) for message in get_messages(request)], ["Keep this error."],
        )

    def test_all_notification_levels_render_only_in_one_modal_and_are_consumed(self):
        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.http import HttpResponse
        from django.test import RequestFactory

        self.client.force_login(self.user)
        for route, kwargs in (
            ("shopping_list", {"family_slug": self.family.slug}),
            ("account_email", {}),
        ):
            with self.subTest(route=route):
                texts = ["Saved successfully.", "A warning.", "An error.", "Information."]
                request = RequestFactory().get("/")
                request.session = self.client.session
                storage = FallbackStorage(request)
                for level, text in zip(
                    (messages.SUCCESS, messages.WARNING, messages.ERROR, messages.INFO),
                    texts,
                ):
                    storage.add(level, text)
                queued = HttpResponse()
                storage.update(queued)
                request.session.save()
                self.client.cookies.update(queued.cookies)
                response = self.client.get(reverse(route, kwargs=kwargs))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'id="notificationModal"', count=1)
                content = response.content.decode()
                before, modal = content.split('id="notificationModal"', 1)
                body = modal.split('<div class="modal-footer">', 1)[0]
                for text in texts:
                    self.assertNotIn(text, before)
                    self.assertIn(text, body)
                    self.assertContains(response, text, count=1)
                self.assertNotContains(response, self.user.username)
                refreshed = self.client.get(reverse(route, kwargs=kwargs))
                self.assertNotContains(refreshed, 'id="notificationModal"')

    def test_member_name_fallback_never_uses_internal_identifier(self):
        from .templatetags.custom_filters import member_display_name

        other = Family.objects.create(name="No membership")
        self.assertEqual(member_display_name(self.user, self.family), "Friendly Name")
        self.assertEqual(member_display_name(self.user, other), "Member")

    def test_account_notices_and_confirmation_do_not_expose_member_identifier(self):
        from types import SimpleNamespace
        from django.template.loader import render_to_string
        from django.test import RequestFactory
        from django.utils.translation import override

        self.client.force_login(self.user)
        for language, notice, confirmation_text in (
            ("en", "You're already signed in.", "Please confirm your email address:"),
            ("de", "Du bist bereits angemeldet.", "Bitte bestätige deine E-Mail-Adresse:"),
            ("es", "Ya has iniciado sesión.", "Confirma tu dirección de correo electrónico:"),
        ):
            with self.subTest(language=language):
                response = self.client.get(
                    reverse("account_reset_password"), HTTP_ACCEPT_LANGUAGE=language,
                )
                self.assertContains(response, 'id="notificationModal"')
                self.assertContains(response, escape(notice))
                self.assertNotContains(response, self.user.username)
                request = RequestFactory().get("/")
                request.session = {}
                request.user = self.user
                with override(language):
                    content = render_to_string("account/email_confirm.html", {
                        "can_confirm": True,
                        "confirmation": SimpleNamespace(
                            key="test-key",
                            email_address=SimpleNamespace(user=self.user, email=self.user.email),
                        ),
                    }, request=request)
                self.assertIn(confirmation_text, content)
                self.assertIn('mailto:signin@example.com', content)
                self.assertNotIn(self.user.username, content)
