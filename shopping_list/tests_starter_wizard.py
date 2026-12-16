from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Category, Family, FamilyMembership, ListItem, Product, Shop
from .seed_lists import load_seed_lists
from .shop_seed_data import load_shop_collections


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

    def test_skip_setup_and_reopen_independent_pickers(self):
        counts = tuple(model.objects.filter(family=self.family).count()
                       for model in (Category, Product, Shop))
        self.assertContains(self.client.get(self.url("product_list")), self.url("starter_welcome"))
        welcome = self.client.get(self.url("starter_welcome"))
        self.assertContains(welcome, self.url("starter_products"))
        self.assertContains(welcome, self.url("shopping_list"))
        self.assertEqual(self.client.get(self.url("shopping_list")).status_code, 200)
        self.assertEqual(self.client.get(self.url("seed_lists")).status_code, 200)
        self.assertEqual(self.client.get(self.url("shop_seed_list")).status_code, 200)
        self.assertContains(self.client.get(self.url("shop_list")), self.url("shop_seed_list"))
        self.assertEqual(counts, tuple(model.objects.filter(family=self.family).count()
                                       for model in (Category, Product, Shop)))

    def test_product_skip_cancel_confirm_and_revisit_preserve_draft(self):
        potato, onion = self.indices["Potatoes"], self.indices["Onions"]
        page = self.client.get(self.url("starter_products"))
        self.assertContains(page, 'form="starter-products-form" name="action" value="back"')
        self.assertContains(page, 'form="starter-products-form" name="action" value="skip"')
        self.assertContains(page, 'form="starter-products-form" name="action" value="next"')
        payload = {
            "seed": self.seed, "adopted": ["0"], "products": [potato, onion],
            f"destination_{potato}": "adopted:0",
            f"destination_{onion}": "new:category", "new_category": "My category",
            "action": "skip",
        }
        counts = tuple(model.objects.filter(family=self.family).count()
                       for model in (Category, Product, Shop))
        skip_url = self.url("starter_skip", step="products")
        self.assertRedirects(self.client.post(self.url("starter_products"), payload), skip_url)
        confirmation = self.client.get(skip_url)
        self.assertContains(confirmation, "You can add products and categories manually")
        self.assertContains(confirmation, self.url("starter_products"))
        restored = self.client.get(self.url("starter_products"))
        self.assertEqual(restored.context["selected"], [potato, onion])
        self.assertEqual(restored.context["adopted"], ["0"])
        self.assertContains(restored, 'value="new:category" selected')
        self.assertContains(restored, 'value="My category"')
        self.assertRedirects(self.client.post(self.url("starter_products"), payload), skip_url)
        self.assertRedirects(self.client.post(skip_url, {"action": "confirm"}),
                             self.url("starter_shops"))
        self.assertRedirects(self.client.post(self.url("starter_shops"), {
            "collection": "central-cork", "action": "back",
        }), self.url("starter_products"))
        restored = self.client.get(self.url("starter_products"))
        self.assertEqual(restored.context["selected"], [potato, onion])
        self.assertEqual(restored.context["new_category"], "My category")
        payload["action"] = "back"
        self.assertRedirects(self.client.post(self.url("starter_products"), payload),
                             self.url("starter_welcome"))
        self.assertEqual(self.client.get(self.url("starter_products")).context["selected"],
                         [potato, onion])
        self.assertEqual(counts, tuple(model.objects.filter(family=self.family).count()
                                       for model in (Category, Product, Shop)))

    def test_shop_skip_cancel_confirm_and_navigation_preserve_draft(self):
        candidate = load_shop_collections()["central-cork"]["candidates"][0]
        page = self.client.get(self.url("starter_shops"))
        self.assertContains(page, 'form="starter-shops-form" name="action" value="back"')
        self.assertContains(page, 'form="starter-shops-form" name="action" value="skip"')
        self.assertContains(page, 'form="starter-shops-form" name="action" value="next"')
        payload = {"collection": "central-cork", "shops": [candidate.key], "action": "skip"}
        counts = tuple(model.objects.filter(family=self.family).count()
                       for model in (Category, Product, Shop))
        skip_url = self.url("starter_skip", step="shops")
        self.assertRedirects(self.client.post(self.url("starter_shops"), payload), skip_url)
        confirmation = self.client.get(skip_url)
        self.assertContains(confirmation, "You can add shops manually")
        self.assertContains(confirmation, self.url("starter_shops"))
        restored = self.client.get(self.url("starter_shops"))
        self.assertEqual(restored.context["selected"], [candidate.key])
        self.assertContains(restored, f'value="{candidate.key}" id="shop-{candidate.key}" checked')
        payload["action"] = "back"
        self.assertRedirects(self.client.post(self.url("starter_shops"), payload),
                             self.url("starter_products"))
        self.assertRedirects(self.client.post(self.url("starter_products"), {
            "seed": self.seed, "action": "next",
        }), self.url("starter_shops"))
        self.assertEqual(self.client.get(self.url("starter_shops")).context["selected"],
                         [candidate.key])
        payload["action"] = "skip"
        self.assertRedirects(self.client.post(self.url("starter_shops"), payload), skip_url)
        self.assertRedirects(self.client.post(skip_url, {"action": "confirm"}),
                             self.url("shopping_list"))
        self.assertRedirects(self.client.post(self.url("starter_products"), {
            "seed": self.seed, "action": "next",
        }), self.url("starter_shops"))
        self.assertEqual(self.client.get(self.url("starter_shops")).context["selected"],
                         [candidate.key])
        payload["action"] = "next"
        self.assertRedirects(self.client.post(self.url("starter_shops"), payload),
                             self.url("shopping_list"))
        self.assertEqual(counts, tuple(model.objects.filter(family=self.family).count()
                                       for model in (Category, Product, Shop)))

    def test_drafts_do_not_cross_families(self):
        FamilyMembership.objects.create(
            family=self.other, user=self.user, display_name="Admin", role="admin",
        )
        potato = self.indices["Potatoes"]
        self.client.post(self.url("starter_products"), {
            "seed": self.seed, "products": [potato], "action": "next",
        })
        other_products = reverse("starter_products", kwargs={"family_slug": self.other.slug})
        self.assertEqual(self.client.get(other_products).context["selected"], [])
        self.assertEqual(self.client.get(self.url("starter_products")).context["selected"], [potato])

    def test_confirmed_imports_survive_back_and_next(self):
        potato = self.indices["Potatoes"]
        self.assertRedirects(self.client.post(self.url("starter_products"), {
            "seed": self.seed, "adopted": ["0"], "products": [potato],
            f"destination_{potato}": "adopted:0",
        }), self.url("starter_review"))
        self.assertContains(self.client.get(self.url("starter_review")), self.url("starter_products"))
        candidate = load_shop_collections()["central-cork"]["candidates"][0]
        self.assertRedirects(self.client.post(self.url("starter_shops"), {
            "collection": "central-cork", "shops": [candidate.key],
        }), self.url("starter_usual_shops"))
        self.assertContains(self.client.get(self.url("starter_usual_shops")), self.url("starter_shops"))
        self.assertRedirects(self.client.post(self.url("starter_shops"), {
            "collection": "central-cork", "action": "back",
        }), self.url("starter_products"))
        self.assertRedirects(self.client.post(self.url("starter_products"), {
            "seed": self.seed, "action": "next",
        }), self.url("starter_shops"))
        self.assertTrue(Product.objects.filter(family=self.family, product_name="Potatoes").exists())
        self.assertTrue(Shop.objects.filter(family=self.family, starter_branch_key=candidate.key).exists())

    def test_products_import_edit_review_and_renamed_reimport(self):
        existing = Category.objects.create(family=self.family, category_name="Family category")
        potato, onion, apple = (self.indices[name] for name in ("Potatoes", "Onions", "Apples"))
        payload = {
            "seed": self.seed, "adopted": ["0", "2"], "products": [potato, onion, apple],
            f"destination_{potato}": "adopted:0",
            f"destination_{onion}": f"existing:{existing.pk}",
            f"destination_{apple}": "new:category", "new_category": "Fresh food",
        }
        response = self.client.post(self.url("starter_products"), payload)
        self.assertRedirects(response, self.url("starter_review"))
        self.assertTrue(Category.objects.filter(family=self.family, category_name="Bread and Bakery").exists())
        self.assertEqual(Product.objects.get(product_name="Onions").category, existing)
        self.assertEqual(Product.objects.get(product_name="Apples").category.category_name, "Fresh food")
        potato_product = Product.objects.get(product_name="Potatoes")
        edit_url = self.url("product_detail", slug=potato_product.slug) + "?starter_review=1"
        self.assertContains(self.client.get(self.url("starter_review")), edit_url.replace("&", "&amp;"))
        response = self.client.post(edit_url, {
            "product_name": "Preferred potatoes", "category": potato_product.category_id,
            "default_quantity": "1", "default_unit": "", "default_shop": "",
            "notes": "Large pack",
        })
        self.assertRedirects(response, self.url("starter_review"))
        onion_product = Product.objects.get(product_name="Onions")
        onion_product.notes = "Keep these notes"
        onion_product.save()
        self.client.post(self.url("starter_products"), payload)
        potato_product.refresh_from_db()
        onion_product.refresh_from_db()
        self.assertEqual(onion_product.notes, "Keep these notes")
        self.assertEqual((potato_product.product_name, potato_product.notes),
                         ("Preferred potatoes", "Large pack"))
        self.assertTrue(Product.objects.filter(family=self.family, product_name="Potatoes").exists())
        self.assertEqual(Product.objects.filter(family=self.family).count(), 4)
        review = self.client.get(self.url("starter_review"))
        self.assertEqual(list(review.context["products"].values_list("product_name", flat=True)),
                         ["Potatoes"])

    def test_products_reject_cross_family_destination(self):
        foreign = Category.objects.create(family=self.other, category_name="Foreign")
        potato = self.indices["Potatoes"]
        response = self.client.post(self.url("starter_products"), {
            "seed": self.seed, "products": [potato],
            f"destination_{potato}": f"existing:{foreign.pk}",
        })
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Product.objects.exists())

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

    def test_invalid_selection_preserves_checked_items_and_destinations(self):
        existing = Category.objects.create(family=self.family, category_name="Existing")
        potato, onion = self.indices["Potatoes"], self.indices["Onions"]
        response = self.client.post(self.url("starter_products"), {
            "seed": self.seed, "products": [potato, onion],
            f"destination_{potato}": f"existing:{existing.pk}",
            f"destination_{onion}": "new:category", "new_category": "x" * 51,
        })
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, f'value="existing:{existing.pk}" selected',
                            status_code=400)
        self.assertContains(response, 'value="new:category" selected', status_code=400)
        self.assertFalse(Product.objects.exists())

    def test_localised_pages_show_translated_controls(self):
        for language, text, welcome, confirm in (
            ("en", "Skip this step", "Start setup", "Confirm skip"),
            ("de", "Diesen Schritt überspringen", "Einrichtung starten", "Überspringen bestätigen"),
            ("es", "Omitir este paso", "Iniciar configuración", "Confirmar omisión"),
        ):
            with self.subTest(language=language):
                self.client.cookies["django_language"] = language
                self.assertContains(self.client.get(self.url("starter_welcome")), welcome)
                self.assertContains(self.client.get(self.url("starter_products")), text)
                self.assertContains(self.client.get(self.url("starter_shops")), text)
                self.assertContains(self.client.get(self.url("starter_skip", step="products")), confirm)
                self.assertContains(self.client.get(self.url("starter_skip", step="shops")), confirm)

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
            response = self.client.get(self.url("starter_products"), {"seed": seed_id})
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
