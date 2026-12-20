from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from .models import Category, Family, FamilyMembership, Product, Shop
from .registration import (
    complete_family_admin_registration_for_new_user,
    request_family_admin_registration,
)
from .seed_lists import load_seed_lists
from .shop_seed_data import load_shop_collections
from .starter_imports import (
    CategoryDestination, can_import_products, can_import_shops,
    import_products, import_shops, product_candidates, shop_candidate_groups,
    shop_candidates,
)


class StarterImportBackendTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="starter_user")
        self.family = Family.objects.create(name="Starter Family")
        self.other = Family.objects.create(name="Other Starter Family")
        self.membership = FamilyMembership.objects.create(
            family=self.family, user=self.user, display_name="Starter",
            role=FamilyMembership.Role.ADMIN,
        )
        self.other_membership = FamilyMembership.objects.create(
            family=self.other, user=self.user, display_name="Starter Other",
        )
        self.shop_id = "central-cork"
        self.product_id = "irish_student_essentials"

    def test_collection_loading_and_browsing_do_not_create_records(self):
        shops = load_shop_collections()
        self.assertEqual(set(shops), {"central-cork", "berlin-kuckhoffstrasse"})
        self.assertEqual(
            {shop.category for shop in shops[self.shop_id]["candidates"]},
            {"Supermarket", "DIY/Hardware store"},
        )
        self.assertTrue(all(
            shop.chain and shop.address and shop.key
            for collection in shops.values() for shop in collection["candidates"]
        ))
        self.assertEqual(set(load_seed_lists()), {
            "irish_student_essentials", "irish_family_small_children",
            "older_irish_couple",
        })
        for collection_id in shops:
            groups = shop_candidate_groups(self.user, self.family, collection_id)
            self.assertEqual(set(groups), {"Supermarket", "DIY/Hardware store"})
            self.assertTrue(all(
                candidate.category == category and candidate.chain == chain
                and existing is None
                for category, chains in groups.items()
                for chain, branches in chains.items()
                for candidate, existing in branches
            ))
        for collection_id in load_seed_lists():
            groups = product_candidates(self.user, self.family, collection_id)
            self.assertEqual(len(groups), 10)
            self.assertTrue(all(group["existing"] is None for group in groups))
        self.assertFalse(Shop.objects.exists())
        self.assertFalse(Category.objects.exists())
        self.assertFalse(Product.objects.exists())

    def test_only_selected_branches_are_added_and_repeat_is_idempotent(self):
        candidates = [
            item for item, _ in shop_candidates(self.user, self.family, self.shop_id)
            if item.chain == "ALDI"
        ]
        self.assertEqual(len(candidates), 2)
        first = import_shops(self.user, self.family, self.shop_id, [candidates[0].key])
        self.assertEqual(len(first.created), 1)
        self.assertEqual(first.created[0].address, candidates[0].address)
        first.created[0].shop_name = "Renamed branch"
        first.created[0].save()
        second = import_shops(
            self.user, self.family, self.shop_id, [candidate.key for candidate in candidates],
        )
        self.assertEqual(len(second.created), 1)
        self.assertEqual(len(second.reused), 1)
        self.assertEqual(Shop.objects.filter(family=self.family).count(), 2)
        matched = dict((item.key, existing) for item, existing in
                       shop_candidates(self.user, self.family, self.shop_id))
        self.assertTrue(all(matched[item.key] for item in candidates))

    def test_categories_and_multiple_destination_types_are_explicit_and_idempotent(self):
        existing = Category.objects.create(
            family=self.family, category_name="Family category", creator=self.user,
        )
        assignments = {
            "Potatoes": CategoryDestination("adopted", "Vegetables"),
            "Onions": CategoryDestination("adopted", "Vegetables"),
            "Milk": CategoryDestination("existing", existing.pk),
            "Apples": CategoryDestination("new", "New category"),
        }
        result = import_products(
            self.user, self.family, self.product_id,
            ["Vegetables", "Bread and Bakery"], ["New category"], assignments,
        )
        self.assertEqual(len(result.created), 4)
        self.assertEqual(len(result.categories_created), 3)
        products = {p.product_name: p for p in Product.objects.filter(family=self.family)}
        self.assertEqual(products["Potatoes"].category.category_name, "Vegetables")
        self.assertEqual(products["Onions"].category, products["Potatoes"].category)
        self.assertEqual(products["Milk"].category, existing)
        self.assertEqual(products["Apples"].category.category_name, "New category")
        self.assertTrue(Category.objects.filter(
            family=self.family, category_name="Bread and Bakery",
        ).exists())
        repeated = import_products(
            self.user, self.family, self.product_id,
            ["Vegetables", "Bread and Bakery"], ["New category"], assignments,
        )
        self.assertEqual(len(repeated.created), 0)
        self.assertEqual(len(repeated.reused), 4)
        self.assertEqual(len(repeated.categories_created), 0)
        groups = product_candidates(self.user, self.family, self.product_id)
        vegetables = next(group for group in groups if group["name"] == "Vegetables")
        self.assertIsNotNone(vegetables["existing"])
        self.assertIsNotNone(dict(vegetables["products"])["Potatoes"])

    def test_invalid_selection_and_cross_family_category_rollback(self):
        foreign = Category.objects.create(family=self.other, category_name="Foreign")
        for destination in (
            CategoryDestination("existing", foreign.pk),
            CategoryDestination("existing", "not-a-number"),
            CategoryDestination("adopted", "Not a source category"),
            CategoryDestination("none", "unexpected"),
        ):
            with self.subTest(destination=destination):
                with self.assertRaises(ValidationError):
                    import_products(
                        self.user, self.family, self.product_id,
                        ["Vegetables"], ["Fresh"], {"Potatoes": destination},
                    )
                self.assertFalse(Category.objects.filter(family=self.family).exists())
                self.assertFalse(Product.objects.filter(family=self.family).exists())
        with self.assertRaises(ValidationError):
            import_products(
                self.user, self.family, self.product_id,
                ["Vegetables"], ["z" * 51], {},
            )
        self.assertFalse(Category.objects.filter(family=self.family).exists())
        with self.assertRaises(ValidationError):
            import_products(self.user, self.family, "invalid", [], [], {})
        with self.assertRaises(ValidationError):
            import_products(self.user, self.family, self.product_id, [], [], {
                "Not a product": CategoryDestination("existing", foreign.pk),
            })
        with self.assertRaises(ValidationError):
            import_shops(self.user, self.family, self.shop_id, ["invalid"])
        with self.assertRaises(ValidationError):
            import_shops(self.user, self.family, "invalid", [])
        self.assertFalse(Shop.objects.exists())

    def test_unselected_starter_categories_import_products_uncategorised(self):
        existing = Category.objects.create(family=self.family, category_name="Vegetables")
        result = import_products(
            self.user, self.family, self.product_id, ["Fruit"], [], {
                "Potatoes": CategoryDestination("adopted", "Vegetables"),
                "Milk": CategoryDestination("none", ""),
                "Apples": CategoryDestination("adopted", "Fruit"),
            },
        )
        products = {product.product_name: product for product in result.created}
        self.assertIsNone(products["Potatoes"].category)
        self.assertIsNone(products["Milk"].category)
        self.assertEqual(products["Apples"].category.category_name, "Fruit")
        self.assertEqual(len(result.categories_created), 1)
        existing.refresh_from_db()
        self.assertTrue(existing.current)

    def test_delegated_import_supports_uncategorised_products_without_categories(self):
        self.other_membership.can_add_catalogue = True
        self.other_membership.save()
        result = import_products(
            self.user, self.other, self.product_id, [], [], {
                "Potatoes": CategoryDestination("adopted", "Vegetables"),
                "Milk": CategoryDestination("none", ""),
            },
        )
        self.assertEqual(len(result.created), 2)
        self.assertTrue(all(product.category_id is None for product in result.created))
        self.assertFalse(Category.objects.filter(family=self.other).exists())

    def test_existing_names_are_reused_without_case_duplicates(self):
        category = Category.objects.create(family=self.family, category_name="vegetables")
        existing = Product.objects.create(
            family=self.family, category=category, product_name="potatoes",
        )
        candidate = shop_candidates(self.user, self.family, self.shop_id)[0][0]
        shop = Shop.objects.create(
            family=self.family, shop_name=candidate.name.lower(),
            type_of_shop=candidate.shop_type,
        )
        result = import_products(
            self.user, self.family, self.product_id, ["Vegetables"], [],
            {"Potatoes": CategoryDestination("adopted", "Vegetables")},
        )
        self.assertEqual([item.pk for item in result.reused], [existing.pk])
        self.assertEqual(result.categories_created, [])
        self.assertEqual(import_shops(
            self.user, self.family, self.shop_id, [candidate.key],
        ).reused[0].pk, shop.pk)
        self.assertEqual(Category.objects.filter(family=self.family).count(), 1)
        self.assertEqual(Product.objects.filter(family=self.family).count(), 1)
        self.assertEqual(Shop.objects.filter(family=self.family).count(), 1)

    def test_permissions_are_independent_and_scoped_to_target_family(self):
        self.assertTrue(can_import_shops(self.user, self.family))
        self.assertTrue(can_import_products(self.user, self.family))
        self.assertFalse(can_import_shops(self.user, self.other))
        self.assertFalse(can_import_products(self.user, self.other))
        self.other_membership.can_add_catalogue = True
        self.other_membership.save()
        self.assertTrue(can_import_products(self.user, self.other))
        self.assertFalse(can_import_shops(self.user, self.other))
        with self.assertRaises(PermissionDenied):
            shop_candidates(self.user, self.other, self.shop_id)
        with self.assertRaises(PermissionDenied):
            import_shops(self.user, self.other, self.shop_id, [])
        with self.assertRaisesMessage(ValidationError, "Only family admins"):
            import_products(self.user, self.other, self.product_id, ["Fruit"], [], {})
        self.assertFalse(Category.objects.filter(family=self.other).exists())
        self.assertFalse(Category.objects.filter(family=self.family).exists())
        outsider = User.objects.create_user(username="starter_outsider")
        with self.assertRaises(PermissionDenied):
            product_candidates(outsider, self.family, self.product_id)
        with self.assertRaises(PermissionDenied):
            import_products(outsider, self.family, self.product_id, [], [], {})
        with self.assertRaises(PermissionDenied):
            import_shops(outsider, self.family, self.shop_id, [])

    def test_delegated_import_reuses_categories_but_cannot_create_them(self):
        self.other_membership.can_add_catalogue = True
        self.other_membership.save()
        existing = Category.objects.create(family=self.other, category_name="vegetables")
        for adopted, new_categories, assignments in (
            (["Vegetables", "Fruit"], [], {
                "Potatoes": CategoryDestination("existing", existing.pk),
            }),
            ([], ["New category"], {
                "Potatoes": CategoryDestination("existing", existing.pk),
                "Milk": CategoryDestination("new", "New category"),
            }),
        ):
            with self.subTest(adopted=adopted, new_categories=new_categories):
                with self.assertRaises(ValidationError) as raised:
                    import_products(
                        self.user, self.other, self.product_id,
                        adopted, new_categories, assignments,
                    )
                self.assertEqual(raised.exception.code, "category_admin_required")
                self.assertEqual(Category.objects.filter(family=self.other).count(), 1)
                self.assertFalse(Product.objects.filter(family=self.other).exists())
        result = import_products(
            self.user, self.other, self.product_id, ["Vegetables"], [], {
                "Potatoes": CategoryDestination("adopted", "Vegetables"),
                "Milk": CategoryDestination("existing", existing.pk),
            },
        )
        self.assertEqual(len(result.created), 2)
        self.assertEqual(result.categories_created, [])
        self.assertTrue(all(product.category_id == existing.pk for product in result.created))

    def test_registration_founder_can_import_both_types(self):
        registration = request_family_admin_registration(
            family_name="New Family", email="founder@example.com",
            display_name="Founder",
        )
        result = complete_family_admin_registration_for_new_user(
            raw_token=registration.raw_token, password="secure-new-pass-379!",
        )
        self.assertTrue(can_import_shops(result.user, result.family))
        self.assertTrue(can_import_products(result.user, result.family))
