from html.parser import HTMLParser

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse

from .models import Family, FamilyMembership, Product
from .navigation import NAVIGATION_FAMILY_SESSION_KEY


class NavigationParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_navigation = False
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "nav":
            self.in_navigation = True
        elif tag == "a" and self.in_navigation:
            self.links.append(dict(attrs))

    def handle_endtag(self, tag):
        if tag == "nav":
            self.in_navigation = False


def navigation_links(response):
    parser = NavigationParser()
    parser.feed(response.content.decode())
    return parser.links


class NavigationFamilyContextTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="navigation-user", password="old-pass-12345",
        )
        self.other_user = User.objects.create_user(
            username="navigation-other", password="other-pass-12345",
        )
        self.family_a = Family.objects.create(name="Navigation A")
        self.family_b = Family.objects.create(name="Navigation B")
        self.other_family = Family.objects.create(name="Other family")
        FamilyMembership.objects.create(
            user=self.user, family=self.family_a, display_name="A",
            role=FamilyMembership.Role.ADMIN,
        )
        FamilyMembership.objects.create(
            user=self.user, family=self.family_b, display_name="B",
            role=FamilyMembership.Role.MEMBER,
        )
        FamilyMembership.objects.create(
            user=self.other_user, family=self.other_family, display_name="Other",
            role=FamilyMembership.Role.ADMIN,
        )
        self.client.force_login(self.user)

    def test_remembers_and_switches_family_for_account_pages(self):
        for family in (self.family_a, self.family_b):
            self.client.get(reverse(
                "product_list", kwargs={"family_slug": family.slug},
            ))
            response = self.client.get(reverse("account_logout"))
            self.assertEqual(response.context["navigation_family"], family)
            self.assertEqual(
                self.client.session[NAVIGATION_FAMILY_SESSION_KEY], family.pk,
            )
        self.assertFalse(response.context["navigation_can_manage_family"])

    def test_no_selection_or_inaccessible_session_family_is_not_assumed(self):
        response = self.client.get(reverse("family_chooser"))
        self.assertIsNone(response.context["navigation_family"])
        self.assertTrue(response.context["navigation_can_manage_family"])

        session = self.client.session
        session[NAVIGATION_FAMILY_SESSION_KEY] = self.other_family.pk
        session.save()
        response = self.client.get(reverse("family_chooser"))
        self.assertIsNone(response.context["navigation_family"])
        self.assertNotIn(NAVIGATION_FAMILY_SESSION_KEY, self.client.session)

    def test_chooser_accepts_only_family_destinations_and_limits_admin_choices(self):
        response = self.client.get(reverse("family_chooser"), {
            "next": "family_members",
        })
        self.assertEqual(response.context["family_destination"], "family_members")
        self.assertEqual(
            [membership.family for membership in response.context["memberships"]],
            [self.family_a],
        )
        response = self.client.get(reverse("family_chooser"), {
            "next": "https://example.com/",
        })
        self.assertEqual(response.status_code, 400)

    def test_header_marks_one_current_link_on_family_and_account_pages(self):
        def family_url(name, **kwargs):
            return reverse(name, kwargs={"family_slug": self.family_a.slug, **kwargs})

        product = Product.objects.create(
            product_name="Navigation product",
            family=self.family_a, creator=self.user,
        )
        for page, current_url in (
            (family_url("shopping_list"), family_url("shopping_list")),
            (family_url("product_list"), family_url("product_list")),
            (family_url("product_detail", slug=product.slug), family_url("product_list")),
            (family_url("category_list"), family_url("category_list")),
            (family_url("shop_list"), family_url("shop_list")),
            (family_url("family_members"), family_url("family_members")),
            (reverse("family_chooser"), reverse("family_chooser")),
            (reverse("account_logout"), reverse("account_logout")),
            (reverse("account_change_password"), reverse("account_change_password")),
            (reverse("password_change_done"), reverse("account_change_password")),
        ):
            with self.subTest(page=page):
                response = self.client.get(page)
                self.assertEqual(response.status_code, 200)
                links = navigation_links(response)
                current = [link for link in links if link.get("aria-current") == "page"]
                self.assertEqual([link["href"] for link in current], [current_url])
                self.assertIn(family_url("product_list"), [link["href"] for link in links])

    def test_no_current_family_routes_menu_destination_via_chooser(self):
        chooser = reverse("family_chooser")
        response = self.client.get(chooser)
        links = navigation_links(response)
        self.assertIn(
            chooser + "?next=product_list",
            [link["href"] for link in links],
        )
        response = self.client.get(chooser, {"next": "product_list"})
        for family in (self.family_a, self.family_b):
            self.assertContains(response, reverse(
                "product_list", kwargs={"family_slug": family.slug},
            ))
        product_url = reverse(
            "product_list", kwargs={"family_slug": self.family_b.slug},
        )
        response = self.client.get(product_url)
        current = [
            link["href"] for link in navigation_links(response)
            if link.get("aria-current") == "page"
        ]
        self.assertEqual(current, [product_url])
        self.assertEqual(
            self.client.session[NAVIGATION_FAMILY_SESSION_KEY], self.family_b.pk,
        )

    def test_selected_family_changes_links_and_identity_on_account_pages(self):
        for family, display_name in ((self.family_a, "A"), (self.family_b, "B")):
            product_url = reverse(
                "product_list", kwargs={"family_slug": family.slug},
            )
            product_page = self.client.get(product_url)
            current = [
                link["href"] for link in navigation_links(product_page)
                if link.get("aria-current") == "page"
            ]
            self.assertEqual(current, [product_url])
            response = self.client.get(reverse("account_logout"))
            self.assertContains(
                response, f"You are logged in as {display_name} ({family.name})",
            )
            self.assertIn(
                reverse("shopping_list", kwargs={"family_slug": family.slug}),
                [link["href"] for link in navigation_links(response)],
            )

    def test_header_and_account_text_use_requested_language(self):
        for language, products, password in (
            ("en", "Products", "Change password"),
            ("de", "Produkte", "Passwort ändern"),
            ("es", "Productos", "Cambiar contraseña"),
        ):
            with self.subTest(language=language):
                response = self.client.get(
                    reverse("account_change_password"),
                    HTTP_ACCEPT_LANGUAGE=language,
                )
                self.assertContains(response, products)
                self.assertContains(response, password)
                self.assertContains(response, f'lang="{language}"')

    def test_logout_confirmation_and_signed_out_header(self):
        response = self.client.get(reverse("account_logout"))
        self.assertContains(response, "Are you sure you want to log out?")
        self.assertIn("_auth_user_id", self.client.session)
        self.client.post(reverse("account_logout"))
        response = self.client.get(reverse("logged_out_homepage"))
        self.assertContains(response, "Log in")
        self.assertNotContains(response, "User account")

    def test_family_login_marks_the_signed_out_login_link_current(self):
        self.client.logout()
        response = self.client.get(reverse(
            "family_login", kwargs={"family_slug": self.family_a.slug},
        ))
        current = [
            link["href"] for link in navigation_links(response)
            if link.get("aria-current") == "page"
        ]
        self.assertEqual(current, [reverse("account_login")])


class OrdinaryPasswordChangeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="password-user", password="old-pass-12345",
        )
        self.other_user = User.objects.create_user(
            username="password-other", password="other-pass-12345",
        )
        self.client.force_login(self.user)
        self.url = reverse("account_change_password")

    def test_wrong_current_password_is_rejected(self):
        response = self.client.post(self.url, {
            "old_password": "wrong-pass-12345",
            "new_password1": "new-strong-pass-67890",
            "new_password2": "new-strong-pass-67890",
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].has_error("old_password"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("old-pass-12345"))

    def test_anonymous_user_cannot_access_password_change(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("logged_out_homepage"), response["Location"])

    def test_password_validation_and_csrf_protection_remain_enabled(self):
        response = self.client.post(self.url, {
            "old_password": "old-pass-12345",
            "new_password1": "123",
            "new_password2": "123",
        })
        self.assertTrue(response.context["form"].has_error("new_password2"))
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        response = csrf_client.post(self.url, {
            "old_password": "old-pass-12345",
            "new_password1": "new-strong-pass-67890",
            "new_password2": "new-strong-pass-67890",
        })
        self.assertEqual(response.status_code, 403)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("old-pass-12345"))

    def test_password_help_text_matches_accessibility_references(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'id="id_new_password1_helptext"')
        self.assertContains(response, 'id="id_new_password2_helptext"')

    def test_changes_only_current_user_and_preserves_session(self):
        response = self.client.post(self.url, {
            "old_password": "old-pass-12345",
            "new_password1": "new-strong-pass-67890",
            "new_password2": "new-strong-pass-67890",
        })
        self.assertRedirects(
            response, reverse("password_change_done"),
            fetch_redirect_response=False,
        )
        self.user.refresh_from_db()
        self.other_user.refresh_from_db()
        self.assertTrue(self.user.check_password("new-strong-pass-67890"))
        self.assertTrue(self.other_user.check_password("other-pass-12345"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)
        self.assertEqual(self.client.get(self.url).status_code, 200)
