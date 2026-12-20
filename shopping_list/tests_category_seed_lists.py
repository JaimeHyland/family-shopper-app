from unittest.mock import patch

from django.contrib.auth.models import User
from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse

from .models import Category, Family, FamilyMembership, Product
from .seed_lists import load_seed_lists


class CategorySeedFixture(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="category_importer")
        self.family = Family.objects.create(name="Category import family")
        self.other = Family.objects.create(name="Other category import family")
        self.membership = FamilyMembership.objects.create(
            user=self.user, family=self.family, display_name="Importer",
            role=FamilyMembership.Role.ADMIN,
        )
        self.client.force_login(self.user)
        self.url = reverse("category_seed_list", kwargs={"family_slug": self.family.slug})
        self.return_url = reverse("category_list", kwargs={"family_slug": self.family.slug})


class CategorySeedImportTests(CategorySeedFixture):
    def test_all_collections_import_only_selected_categories_and_repeat_safely(self):
        for seed_id, seed in load_seed_lists().items():
            with self.subTest(seed=seed_id):
                names = [category["name"] for category in seed["categories"]]
                existing, _ = Category.objects.get_or_create(
                    family=self.family, category_name=names[0].upper(),
                    defaults={"creator": self.user, "notes": "Keep these notes"},
                )
                other, _ = Category.objects.get_or_create(
                    family=self.other, category_name=names[1],
                    defaults={"creator": self.user, "notes": "Other family"},
                )
                before = set(Category.objects.filter(family=self.family)
                             .values_list("category_name", flat=True))
                payload = {
                    "seed": seed_id, "categories": [names[0], names[1], names[1]],
                    "products": seed["categories"][0]["products"],
                    "new_categories": ["Unrequested category"],
                    "assignments": '{"Milk": "Unrequested category"}',
                }
                for _ in range(2):
                    response = self.client.post(self.url, payload)
                    self.assertRedirects(response, self.return_url,
                                         fetch_redirect_response=False)
                expected = before | {names[1]}
                self.assertEqual(
                    set(Category.objects.filter(family=self.family)
                        .values_list("category_name", flat=True)), expected,
                )
                existing.refresh_from_db()
                other.refresh_from_db()
                self.assertEqual(existing.notes, "Keep these notes")
                self.assertEqual(other.notes, "Other family")
                self.assertEqual(Category.objects.filter(
                    family=self.other, category_name=names[1],
                ).count(), 1)
                self.assertFalse(Product.objects.exists())

    def test_unknown_collection_and_category_are_rejected_without_saving(self):
        for method in (self.client.get, self.client.post):
            for seed_id in ("missing", "../irish_student_essentials"):
                self.assertEqual(method(self.url, {"seed": seed_id}).status_code, 404)
        with patch("shopping_list.seed_views.render",
                   side_effect=lambda *args, **kwargs: HttpResponse(status=kwargs["status"])) as render:
            response = self.client.post(self.url, {
                "seed": "irish_student_essentials", "categories": ["Unknown"],
            })
        self.assertEqual(response.status_code, 400)
        self.assertTrue(render.call_args.args[2]["form"].errors)
        self.assertFalse(Category.objects.exists())
        self.assertFalse(Product.objects.exists())

    def test_permissions_are_family_scoped_and_checked_for_get_and_post(self):
        admin = User.objects.create_user(username="remaining_category_admin")
        FamilyMembership.objects.create(
            user=admin, family=self.family, display_name="Admin",
            role=FamilyMembership.Role.ADMIN,
        )
        self.membership.role = FamilyMembership.Role.MEMBER
        self.membership.can_add_catalogue = False
        self.membership.save()
        payload = {"seed": "irish_student_essentials", "categories": ["Vegetables"]}
        for method in (self.client.get, self.client.post):
            self.assertEqual(method(self.url, payload).status_code, 403)
            other_url = reverse("category_seed_list", kwargs={"family_slug": self.other.slug})
            self.assertEqual(method(other_url, payload).status_code, 404)
        self.membership.can_add_catalogue = True
        self.membership.save()
        for method in (self.client.get, self.client.post):
            self.assertEqual(method(self.url, payload).status_code, 403)
        self.assertFalse(Category.objects.filter(family=self.family).exists())
        self.assertFalse(Category.objects.filter(family=self.other).exists())
        self.assertFalse(Product.objects.exists())

    def test_empty_selection_does_not_create_any_records(self):
        response = self.client.post(self.url, {"seed": "irish_student_essentials"})
        self.assertRedirects(response, self.return_url, fetch_redirect_response=False)
        self.assertFalse(Category.objects.exists())
        self.assertFalse(Product.objects.exists())


class CategorySeedPageTests(CategorySeedFixture):
    def test_all_collections_show_only_distinct_unselected_categories(self):
        for language in ("en", "de", "es"):
            self.client.cookies["django_language"] = language
            for seed_id, seed in load_seed_lists().items():
                names = [category["name"] for category in seed["categories"]]
                Category.objects.get_or_create(
                    family=self.family, category_name=names[0].upper(),
                )
                with self.subTest(language=language, seed=seed_id):
                    response = self.client.get(self.url, {"seed": seed_id})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(
                        [category["name"] for category in response.context["categories"]],
                        names,
                    )
                    self.assertEqual(len(names), len(set(names)))
                    self.assertContains(response, 'name="categories"', count=len(names))
                    self.assertNotContains(response, " checked")
                    self.assertContains(response, 'id="seed-category-1"')
                    self.assertContains(response, 'for="seed-category-1"')
                    self.assertTrue(response.context["categories"][0]["existing"])
                    self.assertNotContains(response, seed["categories"][0]["products"][0])
                    self.assertContains(response, seed["name"])
        self.assertFalse(Product.objects.exists())

    def test_footer_dialog_and_add_form_errors_keep_all_collection_links(self):
        for language in ("en", "de", "es"):
            self.client.cookies["django_language"] = language
            for response in (
                self.client.get(self.return_url),
                self.client.post(reverse("add_category", kwargs={
                    "family_slug": self.family.slug,
                }), {"category_name": ""}),
            ):
                with self.subTest(language=language, status=response.status_code):
                    self.assertEqual(response.status_code, 200)
                    self.assertContains(response, 'id="category-list-content"')
                    self.assertContains(response, 'data-bs-target="#categorySeedModal"')
                    self.assertContains(response, "shopping_list/fixed_actions.js")
                    for seed_id, seed in load_seed_lists().items():
                        self.assertContains(response, f'{self.url}?seed={seed_id}')
                        self.assertContains(response, seed["name"])
                    self.assertNotContains(response, "category_seed.use_seed")

    def test_save_returns_to_categories_and_cancel_does_not_save(self):
        seed_id = "irish_student_essentials"
        selection = self.client.get(self.url, {"seed": seed_id})
        self.assertContains(selection, f'href="{self.return_url}"')
        self.client.get(self.return_url)
        self.assertFalse(Category.objects.exists())
        saved = self.client.post(self.url, {
            "seed": seed_id, "categories": ["Vegetables", "Fruit"],
        }, follow=True)
        self.assertEqual(saved.status_code, 200)
        self.assertContains(saved, "Vegetables")
        self.assertContains(saved, "Fruit")
        self.assertEqual(Category.objects.filter(family=self.family).count(), 2)
        self.assertFalse(Category.objects.filter(family=self.other).exists())
        self.assertFalse(Product.objects.exists())
