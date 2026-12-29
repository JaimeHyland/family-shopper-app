import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from .models import (
    Category, Family, FamilyMembership, ListItem, PendingFamilyMemberInvitation,
    Product, Shop,
)
from .registration import request_family_admin_registration
from .seed_lists import load_seed_lists
from .shop_seed_data import load_shop_collections
from .templatetags.i18n_json import t
from .starter_views import draft_key


class InitialSignupWizardTests(TestCase):
    def setUp(self):
        registration = request_family_admin_registration(
            family_name="New shared family", email="founder.wizard@example.com",
            display_name="Founder",
        )
        self.client.post(reverse("registration_complete", kwargs={
            "token": registration.raw_token,
        }), {
            "password1": "A-green-teapot-934!",
            "password2": "A-green-teapot-934!",
            "display_name": "Founder",
        })
        self.family = Family.objects.get(name="New shared family")

    def url(self, name, **kwargs):
        return reverse(name, kwargs={"family_slug": self.family.slug, **kwargs})

    def test_initial_completion_and_individual_skip_routes(self):
        categories = self.url("starter_categories") + "?signup=1"
        products = self.url("starter_products") + "?signup=1"
        shops = self.url("starter_shops") + "?signup=1"
        skip_shops = self.url("starter_skip", step="shops") + "?signup=1"
        invite = self.url("starter_invite") + "?signup=1"
        self.assertRedirects(self.client.post(categories, {"action": "next"}), products)
        self.assertRedirects(self.client.post(products, {
            "action": "skip_products", "confirm_choices": "1",
        }), shops)
        self.assertRedirects(self.client.post(products, {
            "action": "finish", "confirm_choices": "1",
        }), shops)
        self.assertRedirects(self.client.post(shops, {
            "action": "skip", "collection": "central-cork",
        }), skip_shops)
        self.assertRedirects(self.client.post(skip_shops, {"action": "confirm"}), invite)
        self.assertRedirects(self.client.post(shops, {
            "action": "next", "collection": "central-cork",
        }), invite)

        candidate = load_shop_collections()["central-cork"]["candidates"][0]
        usual = self.url("starter_usual_shops") + "?signup=1"
        self.assertRedirects(self.client.post(shops, {
            "action": "next", "collection": "central-cork",
            "shops": [candidate.key], "confirm_choices": "1",
        }), usual)
        self.assertRedirects(self.client.post(usual, {"action": "next"}), invite)
        shop = Shop.objects.get(family=self.family)
        category = Category.objects.create(family=self.family, category_name="Fruit")
        self.assertRedirects(self.client.post(usual, {
            "action": "next", "shop": shop.pk, "categories": [category.pk],
            "confirm_choices": "1",
        }), invite)
        category.refresh_from_db()
        self.assertEqual(category.usual_shop, shop)

    def test_signup_controls_keep_context_and_are_localised(self):
        welcome = self.client.get(self.url("starter_welcome") + "?signup=1")
        self.assertContains(welcome, self.url("starter_categories") + "?signup=1")
        self.assertContains(welcome, self.url("starter_finish_signup"))
        skip = self.client.get(self.url("starter_skip", step="shops") + "?signup=1")
        self.assertContains(skip, self.url("starter_shops") + "?signup=1")
        for route in ("starter_shops", "starter_usual_shops"):
            page = self.client.get(self.url(route) + "?signup=1")
            self.assertContains(page, 'name="signup" value="1"')
        usual = self.client.get(self.url("starter_usual_shops") + "?signup=1")
        self.assertContains(usual, 'class="btn btn-secondary">Invite family members</button>')
        standalone = self.client.get(self.url("starter_usual_shops"))
        self.assertContains(standalone, 'class="btn btn-secondary">Go to shopping list</button>')
        for language, title, later in (
            ("en", "Invite family members", "Do this later"),
            ("de", "Familienmitglieder einladen", "Später erledigen"),
            ("es", "Invitar a familiares", "Hacerlo más tarde"),
        ):
            with self.subTest(language=language):
                self.client.cookies["django_language"] = language
                page = self.client.get(self.url("starter_invite"))
                self.assertContains(page, title)
                self.assertContains(page, later)
                self.assertContains(page, self.url("starter_finish_signup"))
        self.client.cookies["django_language"] = "en"
        invalid = self.client.post(self.url("starter_invite"), {
            "method": "email", "email": "not-an-email",
        })
        self.assertContains(invalid, "Do this later")
        self.assertTrue(invalid.context["email_form"].errors)

    def test_signup_context_does_not_change_standalone_flows(self):
        self.assertRedirects(self.client.post(self.url("starter_shops"), {
            "action": "next", "collection": "central-cork",
        }), self.url("shopping_list"))
        self.assertRedirects(self.client.post(self.url("invite_member"), {
            "method": "email", "email": "standalone.wizard@example.com",
        }), self.url("family_members"))

    def test_wizard_invites_preserve_permissions_feedback_and_finish(self):
        invite = self.url("starter_invite")
        response = self.client.post(invite, {
            "method": "email", "email": "member.wizard@example.com",
            "can_add_catalogue": "on", "make_family_admin": "on",
        }, follow=True)
        self.assertRedirects(response, invite)
        self.assertContains(response, "Invitation sent to member.wizard@example.com.")
        self.assertContains(response, "You can invite another person")
        self.assertContains(response, "Continue to Shopping List")
        pending = PendingFamilyMemberInvitation.objects.get(email="member.wizard@example.com")
        self.assertTrue(pending.can_add_catalogue)
        self.assertTrue(pending.make_family_admin)
        self.assertEqual(len(mail.outbox), 1)

        response = self.client.post(invite, {
            "method": "no_email", "display_name": "No email member",
            "initial_password": "A-purple-teapot-934!",
            "initial_password2": "A-purple-teapot-934!",
            "can_add_shops": "on",
        }, follow=True)
        self.assertRedirects(response, invite)
        self.assertContains(response, "Share this family")
        self.assertContains(response, self.url("family_login"))
        self.assertTrue(self.family.memberships.get(
            display_name="No email member",
        ).can_add_shops)
        self.assertTrue(response.context["signup_invited"])
        self.assertRedirects(self.client.post(self.url("starter_finish_signup")),
                             self.url("shopping_list"))
        self.assertRedirects(self.client.get(invite), self.url("shopping_list"))
        self.assertTrue(PendingFamilyMemberInvitation.objects.filter(pk=pending.pk).exists())

    def test_wizard_is_scoped_to_founder_and_can_be_skipped(self):
        other = Family.objects.create(name="Another family", created_by=self.family.created_by)
        FamilyMembership.objects.create(
            family=other, user=self.family.created_by, display_name="Founder", role="admin",
        )
        other_invite = reverse("starter_invite", kwargs={"family_slug": other.slug})
        other_list = reverse("shopping_list", kwargs={"family_slug": other.slug})
        self.assertRedirects(self.client.get(other_invite), other_list)
        self.assertRedirects(self.client.post(self.url("starter_finish_signup")),
                             self.url("shopping_list"))
        self.assertRedirects(self.client.get(self.url("starter_invite")),
                             self.url("shopping_list"))


class CatalogueDraftTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="catalogue_founder")
        self.family = Family.objects.create(name="Draft family")
        FamilyMembership.objects.create(
            family=self.family, user=self.user, display_name="Founder", role="admin",
        )
        self.client.force_login(self.user)
        self.seed = "irish_student_essentials"
        self.source = load_seed_lists()[self.seed]["categories"]
        self.ids = {
            name: str(index) for index, name in enumerate(
                name for category in self.source for name in category["products"]
            )
        }

    def url(self, name):
        return reverse(name, kwargs={"family_slug": self.family.slug})

    def categories(self, **changes):
        return self.client.post(self.url("starter_categories"), {
            "seed": self.seed, "adopted": ["0"], "custom_categories": "Fruit & Vegetables",
            "action": "next", **changes,
        })

    def products(self, **changes):
        potato = self.ids["Potatoes"]
        return self.client.post(self.url("starter_products"), {
            "products": [potato], f"destination_{potato}": "adopted:0",
            "action": "back", **changes,
        })

    def draft(self):
        return self.client.session[draft_key(self.family, "catalogue")]

    def test_categories_and_back_only_save_a_draft(self):
        self.assertEqual(self.categories().status_code, 302)
        self.assertEqual(self.products().status_code, 302)
        self.assertEqual(self.draft()["products"], [self.ids["Potatoes"]])
        self.assertEqual(self.draft()["custom_categories"], ["Fruit & Vegetables"])
        self.assertFalse(Category.objects.filter(family=self.family).exists())
        self.assertFalse(Product.objects.filter(family=self.family).exists())

    def test_removed_destinations_preserve_ticks_and_clear_assignment(self):
        self.categories()
        self.products()
        self.categories(adopted=[], custom_categories="")
        self.assertEqual(self.draft()["products"], [self.ids["Potatoes"]])
        self.assertEqual(self.draft()[f'destination_{self.ids["Potatoes"]}'], [""])

    def test_confirmed_completion_imports_categories_and_ticked_products(self):
        self.categories()
        potato, apple = self.ids["Potatoes"], self.ids["Apples"]
        response = self.products(
            action="finish", confirm_choices="1", products=[potato, apple],
            **{f"destination_{apple}": "new:Fruit & Vegetables"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Product.objects.get(family=self.family, product_name="Potatoes")
                         .category.category_name, self.source[0]["name"])
        self.assertEqual(Product.objects.get(family=self.family, product_name="Apples")
                         .category.category_name, "Fruit & Vegetables")
        self.assertNotIn(draft_key(self.family, "catalogue"), self.client.session)

    def test_skip_products_requires_confirmation_and_ignores_ticks(self):
        self.categories()
        response = self.products(action="skip_products")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Category.objects.filter(family=self.family).exists())
        response = self.products(action="skip_products", confirm_choices="1")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Category.objects.filter(family=self.family).count(), 2)
        self.assertFalse(Product.objects.filter(family=self.family).exists())

    def test_zero_categories_and_unticked_assignments_are_supported(self):
        self.categories(adopted=[], custom_categories="")
        response = self.products(
            action="finish", confirm_choices="1",
            **{f'destination_{self.ids["Potatoes"]}': ""},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(Product.objects.get(family=self.family, product_name="Potatoes").category)

    def test_forged_destination_and_non_admin_category_creation_are_refused(self):
        self.categories()
        foreign = Family.objects.create(name="Foreign draft")
        category = Category.objects.create(family=foreign, category_name="Foreign")
        response = self.products(
            action="finish", confirm_choices="1",
            **{f'destination_{self.ids["Potatoes"]}': f"existing:{category.pk}"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Product.objects.filter(family=self.family).exists())
        member = User.objects.create_user(username="delegated_draft_member")
        FamilyMembership.objects.create(
            family=self.family, user=member, display_name="Member", can_add_catalogue=True,
        )
        self.client.force_login(member)
        # A session draft cannot turn delegated catalogue rights into category rights.
        session = self.client.session
        session[draft_key(self.family, "catalogue")] = {
            "seed": [self.seed], "adopted": ["0"], "custom_categories": ["Fruit & Vegetables"],
        }
        session.save()
        self.assertEqual(self.categories().status_code, 403)
        self.assertEqual(self.products(action="finish", confirm_choices="1").status_code, 400)
        self.assertFalse(Category.objects.filter(family=self.family).exists())

    def test_discard_is_family_scoped_and_reopening_starts_fresh(self):
        self.categories()
        self.products()
        other = Family.objects.create(name="Other draft family")
        FamilyMembership.objects.create(
            family=other, user=self.user, display_name="Other founder", role="admin",
        )
        response = self.client.get(reverse("starter_products", kwargs={"family_slug": other.slug}))
        self.assertFalse(any(product["selected"] for group in response.context["groups"]
                             for product in group["products"]))
        response = self.client.post(self.url("starter_categories"), {"action": "discard"})
        self.assertEqual(response.status_code, 204)
        self.assertNotIn(draft_key(self.family, "catalogue"), self.client.session)
        self.assertFalse(Category.objects.filter(family=self.family).exists())

    def test_fruit_and_vegetables_are_not_automatically_merged(self):
        self.categories(adopted=[])
        response = self.client.get(self.url("starter_products"))
        groups = response.context["groups"]
        self.assertEqual(groups[0]["name"], "Fruit & Vegetables")
        self.assertEqual(groups[0]["products"], [])
        self.assertIn("Potatoes", [product["name"] for product in groups[-1]["products"]])
        self.assertIn("Apples", [product["name"] for product in groups[-1]["products"]])
        fruit_id = next(str(index) for index, category in enumerate(self.source)
                        if category["name"] == "Fruit")
        self.categories(adopted=[fruit_id])
        groups = self.client.get(self.url("starter_products")).context["groups"]
        self.assertIn("Apples", [product["name"] for product in groups[0]["products"]])
        self.assertIn("Potatoes", [product["name"] for product in groups[-1]["products"]])

    def test_unticked_assignments_and_localised_pages_survive_navigation(self):
        self.categories()
        self.products(products=[], **{f'destination_{self.ids["Potatoes"]}': "new:Fruit & Vegetables"})
        for language in ("en", "de", "es"):
            self.client.cookies["django_language"] = language
            categories = self.client.get(self.url("starter_categories"))
            self.assertContains(categories, t("starter.categories_title"))
            self.assertNotContains(categories, 'name="products"')
            products = self.client.get(self.url("starter_products"))
            self.assertContains(products, t("starter.skip_products"))
            self.assertContains(products, t("starter.skip_products_confirm"))
            self.assertNotContains(products, 'name="adopted"')
            self.assertNotContains(products, 'value="existing:')
            group = next(group for group in products.context["groups"]
                         if group["key"] == "new:Fruit & Vegetables")
            self.assertEqual(group["products"][0]["id"], self.ids["Potatoes"])
            self.assertFalse(group["products"][0]["selected"])

    def test_delegated_member_can_still_import_uncategorised_products(self):
        member = User.objects.create_user(username="delegated_uncategorised")
        FamilyMembership.objects.create(
            family=self.family, user=member, display_name="Member", can_add_catalogue=True,
        )
        self.client.force_login(member)
        self.categories(adopted=[], custom_categories="")
        response = self.products(action="finish", confirm_choices="1",
                                 **{f'destination_{self.ids["Potatoes"]}': ""})
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(Product.objects.get(family=self.family, product_name="Potatoes").category)

    def test_default_destinations_apply_only_to_selected_starter_categories(self):
        self.categories()
        response = self.client.post(self.url("starter_products"), {
            "action": "finish", "confirm_choices": "1",
            "products": [self.ids["Potatoes"], self.ids["Apples"]],
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Product.objects.get(family=self.family, product_name="Potatoes")
                         .category.category_name, self.source[0]["name"])
        self.assertIsNone(Product.objects.get(family=self.family, product_name="Apples").category)

    def test_custom_categories_validate_without_partial_saving(self):
        self.categories()
        for invalid in ("x" * 51, self.source[0]["name"].swapcase(), "Household\nHousehold"):
            with self.subTest(custom=invalid):
                response = self.categories(custom_categories=invalid)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.context["custom_categories"], invalid)
                self.assertFalse(Category.objects.filter(family=self.family).exists())
        self.categories(custom_categories="Household\nCleaning")
        self.assertEqual(self.products(action="skip_products", confirm_choices="1").status_code, 302)
        self.assertEqual(set(Category.objects.filter(family=self.family)
                             .values_list("category_name", flat=True)),
                         {self.source[0]["name"], "Household", "Cleaning"})
        self.assertFalse(Product.objects.filter(family=self.family).exists())

    def test_unchecked_custom_categories_remain_drafts_but_are_not_imported(self):
        response = self.categories(
            adopted=[], custom_category_names="Household\nCleaning", custom_categories="Cleaning",
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.draft()["custom_category_names"], ["Household\nCleaning"])
        self.assertEqual(self.draft()["custom_categories"], ["Cleaning"])
        groups = self.client.get(self.url("starter_products")).context["groups"]
        self.assertEqual([group["name"] for group in groups[:-1]], ["Cleaning"])
        response = self.client.post(self.url("starter_products"), {
            "action": "skip_products", "confirm_choices": "1",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(Category.objects.filter(family=self.family)
                              .values_list("category_name", flat=True)), ["Cleaning"])
        self.assertFalse(Product.objects.filter(family=self.family).exists())

    def test_custom_category_selection_must_use_created_names(self):
        response = self.categories(
            custom_category_names="Household", custom_categories="Injected",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Category.objects.filter(family=self.family).exists())

    def _dom_case(self, pattern):
        self.categories()
        fixtures = {
            "categories": self.client.get(self.url("starter_categories")).content.decode(),
            "products": self.client.get(self.url("starter_products")).content.decode(),
        }
        self.categories(adopted=[], custom_categories="")
        fixtures["categories_empty"] = self.client.get(self.url("starter_categories")).content.decode()
        self.categories(adopted=[], custom_categories="Fruit & Vegetables")
        fixtures["removed"] = self.client.get(self.url("starter_products")).content.decode()
        self.client.post(self.url("starter_categories"), {"action": "discard"})
        fixtures["welcome"] = self.client.get(self.url("starter_welcome")).content.decode()
        with TemporaryDirectory() as directory:
            fixture_path = Path(directory) / "catalogue.json"
            fixture_path.write_text(json.dumps(fixtures), encoding="utf-8")
            result = subprocess.run(
                ["node", "--test", "--test-name-pattern", pattern,
                 str(Path(__file__).with_name("tests_starter_catalogue.js"))],
                env={**os.environ, "STARTER_CATALOGUE_FIXTURE": str(fixture_path)},
                text=True, capture_output=True, timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_dom_category_selection(self):
        self._dom_case("^category bulk")

    def test_dom_custom_category_creation(self):
        self._dom_case("^custom category creation")

    def test_custom_category_creation_controls_are_localised(self):
        self.categories(adopted=[], custom_categories="")
        for language in ("en", "de", "es"):
            self.client.cookies["django_language"] = language
            response = self.client.get(self.url("starter_categories"))
            self.assertContains(response, t("starter.custom_categories"))
            self.assertContains(response, t("starter.create_category"))
            self.assertContains(response, 'id="custom-category-name"')
            self.assertNotContains(response, "<textarea")
            self.assertEqual(response.context["catalogue_config"]["labels"]["another_custom_category"],
                             t("starter.another_custom_category"))

    def test_dom_chooser(self):
        self._dom_case("^chooser enables")

    def test_dom_regrouping(self):
        self._dom_case("^applying a destination")

    def test_dom_group_selection(self):
        self._dom_case("^group buttons")

    def test_product_group_controls_are_localised(self):
        self.categories()
        for language in ("en", "de", "es"):
            self.client.cookies["django_language"] = language
            response = self.client.get(self.url("starter_products"))
            self.assertContains(response, t("starter.select_products_category"))
            self.assertContains(response, t("starter.select_products_no_category"))
            self.assertContains(response, t("starter.clear_selection"))
            self.assertEqual(
                response.context["catalogue_config"]["labels"]["deselect_products_category"],
                t("starter.deselect_products_category"),
            )
            for key in ("select_products_no_category", "deselect_products_no_category"):
                self.assertEqual(response.context["catalogue_config"]["labels"][key],
                                 t(f"starter.{key}"))

    def test_dom_untick_and_refresh(self):
        self._dom_case("^untick, retick")

    def test_dom_footer_selection(self):
        self._dom_case("^page toggles")

    def test_dom_skip_confirmation(self):
        self._dom_case("^skip products cancellation")

    def test_dom_unsaved_exit(self):
        self._dom_case("^in-app exit")

    def test_dom_native_navigation(self):
        self._dom_case("^native exit warning")

    def test_dom_back_and_dataset(self):
        self._dom_case("^Back submits")


class StarterWizardTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="wizard_admin")
        self.family = Family.objects.create(name="Wizard")
        FamilyMembership.objects.create(
            family=self.family, user=self.user, display_name="Admin", role="admin",
        )
        self.other = Family.objects.create(name="Other")
        self.client.force_login(self.user)
        self.seed = "irish_student_essentials"
        self.categories = load_seed_lists()[self.seed]["categories"]
        self.indices = {}
        index = 0
        for category in self.categories:
            for name in category["products"]:
                self.indices[name] = str(index)
                index += 1

    def url(self, name, **kwargs):
        return reverse(name, kwargs={"family_slug": self.family.slug, **kwargs})

    def test_product_picker_changes_script_url_when_script_content_changes(self):
        with TemporaryDirectory() as directory:
            asset = Path(directory) / "starter_catalogue.js"
            with patch("shopping_list.starter_views.finders.find", return_value=str(asset)):
                asset.write_text("first script", encoding="utf-8")
                first = self.client.get(self.url("starter_products"))
                first_version = first.context["starter_choices_version"]
                asset.write_text("updated script", encoding="utf-8")
                second = self.client.get(self.url("starter_products"))
                second_version = second.context["starter_choices_version"]
        self.assertNotEqual(first_version, second_version)
        for response, version in ((first, first_version), (second, second_version)):
            self.assertContains(
                response, f'shopping_list/starter_catalogue.js?v={version}"',
            )

    def test_shop_navigation_requires_confirmation_before_saving_choices(self):
        candidates = load_shop_collections()["central-cork"]["candidates"][:2]
        url = self.url("starter_shops")
        for (action, destination), candidate in zip(
            (("back", "starter_products"), ("next", "starter_usual_shops")), candidates,
        ):
            with self.subTest(action=action):
                data = {"collection": "central-cork", "shops": [candidate.key], "action": action}
                response = self.client.post(url, data)
                self.assertContains(response, "Confirm your selections", status_code=400)
                self.assertFalse(Shop.objects.filter(
                    family=self.family, starter_branch_key=candidate.key,
                ).exists())
                data["confirm_choices"] = "1"
                self.assertRedirects(self.client.post(url, data), self.url(destination))
                self.assertTrue(Shop.objects.filter(
                    family=self.family, starter_branch_key=candidate.key,
                ).exists())
        self.assertRedirects(self.client.post(url, {
            "collection": "central-cork", "action": "next",
        }), self.url("shopping_list"))

    def test_usual_shop_navigation_requires_confirmation_before_saving_choices(self):
        shop = Shop.objects.create(family=self.family, shop_name="Local", type_of_shop=1)
        category = Category.objects.create(family=self.family, category_name="Fruit")
        url = self.url("starter_usual_shops")
        for action, destination in (("back", "starter_shops"), ("next", "shopping_list")):
            with self.subTest(action=action):
                category.usual_shop = None
                category.save()
                data = {"shop": shop.pk, "categories": [category.pk], "action": action}
                response = self.client.post(url, data)
                self.assertContains(response, "Confirm your selections", status_code=400)
                category.refresh_from_db()
                self.assertIsNone(category.usual_shop)
                data["confirm_choices"] = "1"
                self.assertRedirects(self.client.post(url, data), self.url(destination))
                category.refresh_from_db()
                self.assertEqual(category.usual_shop, shop)
        self.assertRedirects(self.client.post(url, {"action": "back"}), self.url("starter_shops"))

    def test_confirmed_navigation_rejects_foreign_choices(self):
        foreign = Category.objects.create(family=self.other, category_name="Foreign")
        shop = Shop.objects.create(family=self.family, shop_name="Local", type_of_shop=1)
        response = self.client.post(self.url("starter_usual_shops"), {
            "shop": shop.pk, "categories": [foreign.pk],
            "action": "next", "confirm_choices": "1",
        })
        self.assertEqual(response.status_code, 400)
        foreign.refresh_from_db()
        self.assertIsNone(foreign.usual_shop)

    def test_skip_setup_and_reopen_independent_pickers(self):
        counts = tuple(model.objects.filter(family=self.family).count()
                       for model in (Category, Product, Shop))
        self.assertContains(self.client.get(self.url("product_list")), self.url("starter_welcome"))
        welcome = self.client.get(self.url("starter_welcome"))
        self.assertContains(welcome, self.url("starter_categories"))
        self.assertContains(welcome, self.url("shopping_list"))
        self.assertEqual(self.client.get(self.url("shopping_list")).status_code, 200)
        self.assertEqual(self.client.get(self.url("seed_lists")).status_code, 200)
        self.assertEqual(self.client.get(self.url("shop_seed_list")).status_code, 200)
        self.assertContains(self.client.get(self.url("shop_list")), self.url("shop_seed_list"))
        self.assertEqual(counts, tuple(model.objects.filter(family=self.family).count()
                                       for model in (Category, Product, Shop)))

    def test_shop_skip_cancel_confirm_and_navigation_preserve_draft(self):
        page = self.client.get(self.url("starter_shops"))
        self.assertContains(page, 'form="starter-shops-form" name="action" value="back"')
        self.assertContains(page, 'form="starter-shops-form" name="action" value="skip"')
        self.assertContains(page, 'form="starter-shops-form" name="action" value="next"')
        payload = {"collection": "central-cork", "action": "skip"}
        counts = tuple(model.objects.filter(family=self.family).count()
                       for model in (Category, Product, Shop))
        skip_url = self.url("starter_skip", step="shops")
        self.assertRedirects(self.client.post(self.url("starter_shops"), payload), skip_url)
        confirmation = self.client.get(skip_url)
        self.assertContains(confirmation, "You can add shops manually")
        self.assertContains(confirmation, self.url("starter_shops"))
        restored = self.client.get(self.url("starter_shops"))
        self.assertEqual(restored.context["selected"], [])
        payload["action"] = "back"
        self.assertRedirects(self.client.post(self.url("starter_shops"), payload),
                             self.url("starter_products"))
        self.assertRedirects(self.client.post(self.url("starter_products"), {
            "action": "finish", "confirm_choices": "1",
        }), self.url("starter_shops"))
        self.assertEqual(self.client.get(self.url("starter_shops")).context["selected"], [])
        payload["action"] = "skip"
        self.assertRedirects(self.client.post(self.url("starter_shops"), payload), skip_url)
        self.assertRedirects(self.client.post(skip_url, {"action": "confirm"}),
                             self.url("shopping_list"))
        self.assertRedirects(self.client.post(self.url("starter_products"), {
            "action": "finish", "confirm_choices": "1",
        }), self.url("starter_shops"))
        self.assertEqual(self.client.get(self.url("starter_shops")).context["selected"], [])
        payload["action"] = "next"
        self.assertRedirects(self.client.post(self.url("starter_shops"), payload),
                             self.url("shopping_list"))
        self.assertEqual(counts, tuple(model.objects.filter(family=self.family).count()
                                       for model in (Category, Product, Shop)))

    def test_shop_selection_permissions_and_category_preferences(self):
        collection = load_shop_collections()["central-cork"]
        chosen = collection["candidates"][0]
        response = self.client.post(self.url("starter_shops"), {
            "collection": "central-cork", "shops": [chosen.key],
        })
        self.assertRedirects(response, self.url("starter_usual_shops"))
        shop = Shop.objects.get(family=self.family)
        category = Category.objects.create(family=self.family, category_name="Groceries")
        foreign = Shop.objects.create(family=self.other, shop_name="Foreign", type_of_shop=1)
        url = self.url("starter_usual_shops")
        self.assertEqual(self.client.post(url, {
            "shop": foreign.pk, "categories": [category.pk],
        }).status_code, 400)
        self.assertRedirects(self.client.post(url, {
            "shop": shop.pk, "categories": [category.pk],
        }), url)
        category.refresh_from_db()
        self.assertEqual(category.usual_shop, shop)
        replacement = Shop.objects.create(
            family=self.family, shop_name="Manual shop", type_of_shop=1,
        )
        self.assertRedirects(self.client.post(url, {
            "shop": replacement.pk, "categories": [category.pk],
        }), url)
        category.refresh_from_db()
        self.assertEqual(category.usual_shop, replacement)
        category_url = self.url("category_detail", slug=category.slug)
        response = self.client.post(category_url, {
            "category_name": category.category_name, "notes": "", "usual_shop": "",
        })
        self.assertRedirects(response, self.url("category_list"))
        category.refresh_from_db()
        self.assertIsNone(category.usual_shop)
        self.assertEqual(Shop.objects.filter(family=self.family).count(), 2)

    def test_retiring_shop_clears_category_but_preserves_list_item(self):
        shop = Shop.objects.create(family=self.family, shop_name="Retired", type_of_shop=1)
        category = Category.objects.create(
            family=self.family, category_name="Fruit", usual_shop=shop,
        )
        product = Product.objects.create(family=self.family, product_name="Pear", category=category)
        item = ListItem.objects.create(family=self.family, product=product, creator=self.user)
        response = self.client.post(self.url("shop_delete", slug=shop.slug))
        self.assertRedirects(response, self.url("shop_list"))
        category.refresh_from_db()
        item.refresh_from_db()
        self.assertIsNone(category.usual_shop)
        self.assertEqual(item.preferred_shop, shop)
        self.assertIsNone(ListItem.objects.create(
            family=self.family, product=product, creator=self.user,
        ).preferred_shop)

    def test_normal_add_to_list_applies_usual_shop_to_future_products(self):
        shop = Shop.objects.create(family=self.family, shop_name="Usual", type_of_shop=1)
        category = Category.objects.create(
            family=self.family, category_name="Fruit", usual_shop=shop,
        )
        product = Product.objects.create(family=self.family, product_name="Pear", category=category)
        response = self.client.post(self.url("add_to_shopping_list"), {
            "selected-products": [product.pk],
        })
        self.assertEqual(response.status_code, 302)
        item = ListItem.objects.get(family=self.family, product=product)
        self.assertEqual(item.preferred_shop, shop)
        category.usual_shop = None
        category.save()
        item.refresh_from_db()
        self.assertEqual(item.preferred_shop, shop)

    def test_localised_pages_show_translated_controls(self):
        for language, text, welcome, confirm, choices in (
            ("en", "Skip this step", "Start setup", "Confirm skip", "Confirm your choices"),
            ("de", "Diesen Schritt überspringen", "Einrichtung starten", "Überspringen bestätigen",
             "Bestätige deine Auswahl"),
            ("es", "Omitir este paso", "Iniciar configuración", "Confirmar omisión",
             "Confirma tus elecciones"),
        ):
            with self.subTest(language=language):
                self.client.cookies["django_language"] = language
                self.assertContains(self.client.get(self.url("starter_welcome")), welcome)
                self.assertContains(self.client.get(self.url("starter_products")), t("starter.skip_products"))
                self.assertContains(self.client.get(self.url("starter_shops")), text)
                self.assertRedirects(self.client.get(self.url("starter_skip", step="products")),
                                     self.url("starter_products"))
                self.assertContains(self.client.get(self.url("starter_skip", step="shops")), confirm)
                for route in ("starter_products", "starter_shops", "starter_usual_shops"):
                    self.assertContains(self.client.get(self.url(route)), choices)

    def test_shop_import_requires_admin_even_with_manual_add_permission(self):
        member = User.objects.create_user(username="wizard_member")
        FamilyMembership.objects.create(
            family=self.family, user=member, display_name="Member", can_add_shops=True,
        )
        self.client.force_login(member)
        for route in ("starter_shops", "shop_seed_list"):
            self.assertEqual(self.client.get(self.url(route)).status_code, 403)
            self.assertEqual(self.client.post(self.url(route), {
                "collection": "central-cork",
            }).status_code, 403)
        self.assertEqual(self.client.get(self.url("starter_welcome")).status_code, 403)
        self.assertEqual(self.client.get(self.url("starter_skip", step="shops")).status_code, 403)
        self.assertEqual(self.client.post(self.url("starter_skip", step="shops"), {
            "action": "confirm",
        }).status_code, 403)

    def test_invalid_shop_keys_and_foreign_categories_are_rejected(self):
        response = self.client.post(self.url("starter_shops"), {
            "collection": "central-cork", "shops": ["not-a-branch"],
        })
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "Choose shops from this collection.", status_code=400)
        self.assertFalse(Shop.objects.filter(family=self.family).exists())
        local_shop = Shop.objects.create(family=self.family, shop_name="Local", type_of_shop=1)
        foreign = Category.objects.create(family=self.other, category_name="Foreign")
        response = self.client.post(self.url("starter_usual_shops"), {
            "shop": local_shop.pk, "categories": [foreign.pk],
        })
        self.assertEqual(response.status_code, 400)
        foreign.refresh_from_db()
        self.assertIsNone(foreign.usual_shop)

    def test_suggestions_use_only_selected_family_curated_supermarket(self):
        candidate = load_shop_collections()["central-cork"]["candidates"][0]
        self.client.post(self.url("starter_shops"), {
            "collection": "central-cork", "shops": [candidate.key],
        })
        shop = Shop.objects.get(family=self.family)
        grocery = Category.objects.create(family=self.family, category_name="Fruit")
        specialist = Category.objects.create(family=self.family, category_name="Medical supplies")
        response = self.client.get(self.url("starter_usual_shops"), {"shop": shop.pk})
        self.assertEqual(response.status_code, 200)
        self.assertIn(str(grocery.pk), response.context["suggested_ids"])
        self.assertNotIn(str(specialist.pk), response.context["suggested_ids"])
        self.assertContains(response, "(Suggested)")
        manual = Shop.objects.create(family=self.family, shop_name="Manual", type_of_shop=1)
        response = self.client.get(self.url("starter_usual_shops"), {"shop": manual.pk})
        self.assertEqual(response.context["suggested_ids"], [])
        foreign = Shop.objects.create(family=self.other, shop_name="Foreign", type_of_shop=1)
        self.assertEqual(self.client.get(self.url("starter_usual_shops"), {
            "shop": foreign.pk,
        }).status_code, 404)

    def test_category_detail_sets_and_rejects_foreign_shop(self):
        category = Category.objects.create(family=self.family, category_name="Fruit")
        shop = Shop.objects.create(family=self.family, shop_name="Local", type_of_shop=1)
        foreign = Shop.objects.create(family=self.other, shop_name="Foreign", type_of_shop=1)
        url = self.url("category_detail", slug=category.slug)
        response = self.client.post(url, {
            "category_name": "Fruit", "notes": "", "usual_shop": foreign.pk,
        })
        self.assertEqual(response.status_code, 200)
        category.refresh_from_db()
        self.assertIsNone(category.usual_shop)
        self.assertRedirects(self.client.post(url, {
            "category_name": "Fruit", "notes": "", "usual_shop": shop.pk,
        }), self.url("category_list"))
        category.refresh_from_db()
        self.assertEqual(category.usual_shop, shop)

    def test_all_collections_are_available_and_manual_matching_is_grouped(self):
        for seed_id in load_seed_lists():
            self.client.post(self.url("starter_categories"), {"seed": seed_id, "action": "dataset"})
            response = self.client.get(self.url("starter_products"))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["seed_id"], seed_id)
        for collection_id in load_shop_collections():
            response = self.client.get(self.url("shop_seed_list"), {"collection": collection_id})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["collection_id"], collection_id)
        candidate = load_shop_collections()["central-cork"]["candidates"][0]
        Shop.objects.create(
            family=self.family, shop_name=candidate.name, address=candidate.address,
            type_of_shop=candidate.shop_type,
        )
        response = self.client.get(self.url("starter_usual_shops"))
        self.assertContains(response, f"{candidate.category} — {candidate.chain}")
