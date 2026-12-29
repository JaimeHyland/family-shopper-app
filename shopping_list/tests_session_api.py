from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .family_login_views import FAMILY_LOGIN_SESSION_KEY
from .invitations import invite_member_without_email
from .models import Family, FamilyMembership, ListItem, PendingPasswordChange, Product


class SessionAPITests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.family = Family.objects.create(name="Mobile Family")
        cls.email_user = User.objects.create_user(
            username="internal_mobile_account",
            email="mobile@example.com",
            password="mobile-session-test-99",
        )
        FamilyMembership.objects.create(
            family=cls.family, user=cls.email_user, display_name="Email Member",
        )
        cls.inviter = User.objects.create_user(
            username="mobile_family_admin",
            password="mobile-session-test-99",
        )
        FamilyMembership.objects.create(
            family=cls.family, user=cls.inviter,
            role=FamilyMembership.Role.ADMIN, display_name="Family Admin",
        )
        membership = invite_member_without_email(
            family=cls.family, invited_by=cls.inviter,
            display_name="Mobile Member",
            initial_password="mobile-session-test-99",
        )
        cls.member = membership.user
        PendingPasswordChange.objects.filter(user=cls.member).delete()
        product = Product.objects.create(
            family=cls.family, creator=cls.email_user, product_name="Mobile apples",
        )
        cls.item = ListItem.objects.create(
            family=cls.family, product=product, creator=cls.email_user,
        )

    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)
        self.status_url = reverse("api-auth-session")
        self.login_url = reverse("api-auth-login")
        self.logout_url = reverse("api-auth-logout")
        self.list_url = reverse(
            "api-family-shopping-list", kwargs={"family_slug": self.family.slug},
        )
        self.email_credentials = {
            "email": "MOBILE@example.com", "password": "mobile-session-test-99",
        }
        self.family_credentials = {
            "family_slug": self.family.slug,
            "display_name": "  MOBILE MEMBER  ",
            "password": "mobile-session-test-99",
        }

    def bootstrap(self, client=None):
        client = client or self.client
        response = client.get(self.status_url)
        self.assertEqual(response.status_code, 200)
        self.assertIn(settings.CSRF_COOKIE_NAME, response.cookies)
        return response.json()["csrf_token"]

    def post_json(self, url, data, token, client=None):
        return (client or self.client).post(
            url, data, content_type="application/json", HTTP_X_CSRFTOKEN=token,
        )

    def login(self, credentials=None):
        token = self.bootstrap()
        response = self.post_json(
            self.login_url,
            credentials if credentials is not None else self.email_credentials,
            token,
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response

    def assert_status(self, response, authenticated, password_change_required=False):
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(
            set(data), {"authenticated", "password_change_required", "csrf_token"},
        )
        self.assertIs(data["authenticated"], authenticated)
        self.assertIs(data["password_change_required"], password_change_required)
        self.assertTrue(data["csrf_token"])
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_anonymous_status_bootstraps_csrf_without_creating_session(self):
        response = self.client.get(self.status_url)

        self.assert_status(response, False)
        self.assertIn(settings.CSRF_COOKIE_NAME, response.cookies)
        self.assertNotIn(settings.SESSION_COOKIE_NAME, self.client.cookies)
        self.assertFalse(Session.objects.exists())

    def test_both_login_methods_survive_cookie_only_handoff_and_logout_revokes_cookie(self):
        for credentials, user, family_hint in (
            (self.email_credentials, self.email_user, None),
            (self.family_credentials, self.member, self.family.slug),
        ):
            with self.subTest(method="email" if family_hint is None else "family"):
                self.client = Client(enforce_csrf_checks=True)
                response = self.login(credentials)
                self.assert_status(response, True)
                self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
                self.assertEqual(
                    self.client.session.get(FAMILY_LOGIN_SESSION_KEY), family_hint,
                )
                old_cookie = self.client.cookies[settings.SESSION_COOKIE_NAME].value
                fresh = Client(enforce_csrf_checks=True)
                fresh.cookies[settings.SESSION_COOKIE_NAME] = old_cookie
                self.assertEqual(len(fresh.cookies), 1)

                status = fresh.get(self.status_url)
                self.assert_status(status, True)
                shopping_list = fresh.get(self.list_url)
                self.assertEqual(shopping_list.status_code, 200)
                self.assertEqual(shopping_list.json(), {"items": [{
                    "id": self.item.pk,
                    "product_name": "Mobile apples",
                    "quantity_required": 1,
                    "quantity_bought": 0,
                    "state": "ordinary",
                }]})

                signed_out = self.post_json(
                    self.logout_url, {}, status.json()["csrf_token"], fresh,
                )
                self.assert_status(signed_out, False)
                replay = Client(enforce_csrf_checks=True)
                replay.cookies[settings.SESSION_COOKIE_NAME] = old_cookie
                self.assert_status(replay.get(self.status_url), False)
                self.assertEqual(replay.get(self.list_url).status_code, 403)
                self.assertFalse(Session.objects.filter(session_key=old_cookie).exists())

    def test_status_does_not_refresh_session_expiry_or_cookie(self):
        self.login()
        key = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        expiry = timezone.now() + timedelta(minutes=15)
        Session.objects.filter(session_key=key).update(expire_date=expiry)

        for _ in range(2):
            response = self.client.get(self.status_url)
            self.assert_status(response, True)
            self.assertNotIn(settings.SESSION_COOKIE_NAME, response.cookies)
            self.assertEqual(Session.objects.get(session_key=key).expire_date, expiry)

    def test_login_rotates_csrf_and_new_token_allows_logout(self):
        token = self.bootstrap()
        old_cookie = self.client.cookies[settings.CSRF_COOKIE_NAME].value
        response = self.post_json(self.login_url, self.email_credentials, token)
        self.assert_status(response, True)
        self.assertNotEqual(
            self.client.cookies[settings.CSRF_COOKIE_NAME].value, old_cookie,
        )
        rejected = self.post_json(self.logout_url, {}, token)
        self.assertEqual(rejected.status_code, 403)
        self.assertIn("detail", rejected.json())
        self.assert_status(self.client.get(self.status_url), True)
        self.assert_status(
            self.post_json(self.logout_url, {}, response.json()["csrf_token"]), False,
        )

    def test_both_posts_require_csrf_before_login_and_when_signed_in(self):
        for signed_in in (False, True):
            for url in (self.login_url, self.logout_url):
                for csrf in ("no_cookie", "missing_header", "invalid_header"):
                    with self.subTest(signed_in=signed_in, url=url, csrf=csrf):
                        self.client = Client(enforce_csrf_checks=True)
                        if signed_in:
                            self.login()
                        else:
                            self.bootstrap()
                        if csrf == "no_cookie":
                            del self.client.cookies[settings.CSRF_COOKIE_NAME]
                        headers = {}
                        if csrf != "missing_header":
                            headers["HTTP_X_CSRFTOKEN"] = "x" * 64
                        response = self.client.post(
                            url, self.email_credentials,
                            content_type="application/json", **headers,
                        )
                        self.assertEqual(response.status_code, 403)
                        self.assertIn("CSRF Failed", response.json()["detail"])
                        self.assert_status(
                            self.client.get(self.status_url), signed_in,
                        )

    def test_invalid_credentials_are_generic_and_do_not_create_session(self):
        cases = [
            {**self.email_credentials, "password": "wrong"},
            {**self.email_credentials, "email": "unknown@example.com"},
            {**self.family_credentials, "password": "wrong"},
            {**self.family_credentials, "display_name": "Unknown Member"},
            {**self.family_credentials, "family_slug": "unknown-family"},
        ]
        token = self.bootstrap()
        for credentials in cases:
            with self.subTest(credentials=sorted(credentials)):
                response = self.post_json(self.login_url, credentials, token)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {
                    "code": "invalid_credentials", "detail": "Invalid credentials.",
                })
                self.assertNotIn(settings.SESSION_COOKIE_NAME, self.client.cookies)

    def test_family_login_is_scoped_to_the_supplied_family(self):
        other_family = Family.objects.create(name="Other Mobile Family")
        token = self.bootstrap()
        response = self.post_json(self.login_url, {
            **self.family_credentials, "family_slug": other_family.slug,
        }, token)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "invalid_credentials")
        self.assert_status(self.client.get(self.status_url), False)

    def test_inactive_accounts_cannot_login_by_either_method(self):
        User.objects.filter(pk__in=[self.email_user.pk, self.member.pk]).update(
            is_active=False,
        )
        token = self.bootstrap()
        for credentials in (self.email_credentials, self.family_credentials):
            response = self.post_json(self.login_url, credentials, token)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["code"], "invalid_credentials")
            self.assert_status(self.client.get(self.status_url), False)

    def test_malformed_or_ambiguous_credentials_return_json_400(self):
        token = self.bootstrap()
        for payload in (
            {}, [], {"email": 12, "password": "test"},
            {**self.email_credentials, **self.family_credentials},
            {"family_slug": self.family.slug, "password": "test"},
            {"display_name": "Mobile Member", "password": "test"},
        ):
            response = self.post_json(self.login_url, payload, token)
            self.assertEqual(response.status_code, 400)
            self.assertIsInstance(response.json(), dict)
        response = self.client.post(
            self.login_url, "{", content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("detail", response.json())

    @override_settings(ACCOUNT_RATE_LIMITS={"family_login_failed": "2/m/key"})
    def test_family_login_rate_limit_is_shared_with_browser_login(self):
        token = self.bootstrap()
        wrong = {**self.family_credentials, "password": "wrong"}
        for _ in range(2):
            self.assertEqual(
                self.post_json(self.login_url, wrong, token).status_code, 400,
            )
        blocked = self.post_json(self.login_url, self.family_credentials, token)
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()["code"], "rate_limited")
        browser = self.client.post(
            reverse("family_login", kwargs={"family_slug": self.family.slug}),
            self.family_credentials, HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(browser.status_code, 429)

    @override_settings(ACCOUNT_RATE_LIMITS={"login_failed": "2/m/key"})
    def test_email_login_preserves_existing_rate_limit(self):
        token = self.bootstrap()
        for _ in range(2):
            self.post_json(
                self.login_url, {**self.email_credentials, "password": "wrong"}, token,
            )
        response = self.post_json(self.login_url, self.email_credentials, token)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "invalid_credentials")
        self.assert_status(self.client.get(self.status_url), False)

    def test_pending_password_change_allows_status_and_logout_but_not_shopping(self):
        for credentials, user in (
            (self.email_credentials, self.email_user),
            (self.family_credentials, self.member),
        ):
            with self.subTest(user=user.pk):
                PendingPasswordChange.objects.create(user=user)
                self.client = Client(enforce_csrf_checks=True)
                response = self.login(credentials)
                self.assert_status(response, True, True)
                status = self.client.get(self.status_url)
                self.assert_status(status, True, True)
                blocked = self.client.get(self.list_url)
                self.assertEqual(blocked.status_code, 403)
                self.assertEqual(blocked.json()["code"], "password_change_required")
                self.assertNotIn("Location", blocked.headers)
                browser = self.client.get(reverse(
                    "shopping_list", kwargs={"family_slug": self.family.slug},
                ))
                self.assertRedirects(
                    browser, reverse("force_password_change"),
                    fetch_redirect_response=False,
                )
                missing_csrf = self.client.post(self.logout_url)
                self.assertEqual(missing_csrf.status_code, 403)
                self.assertIn("detail", missing_csrf.json())
                self.assert_status(self.post_json(
                    self.logout_url, {}, status.json()["csrf_token"],
                ), False)
                self.assertTrue(PendingPasswordChange.objects.filter(user=user).exists())

    def test_anonymous_logout_with_csrf_is_idempotent(self):
        token = self.bootstrap()
        self.assert_status(self.post_json(self.logout_url, {}, token), False)

    def test_pending_password_change_login_retry_returns_json_not_redirect(self):
        PendingPasswordChange.objects.create(user=self.member)
        signed_in = self.login(self.family_credentials)

        response = self.post_json(
            self.login_url, self.email_credentials, signed_in.json()["csrf_token"],
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "password_change_required")
        self.assertNotIn("Location", response.headers)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.member.pk)

    def test_only_documented_http_methods_are_allowed(self):
        token = self.bootstrap()
        for url in (self.login_url, self.logout_url):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 405)
            self.assertIn("detail", response.json())
        response = self.post_json(self.status_url, {}, token)
        self.assertEqual(response.status_code, 405)
        self.assertIn("detail", response.json())
