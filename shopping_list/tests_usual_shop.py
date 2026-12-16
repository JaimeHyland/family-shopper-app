from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from .models import Category, Family, FamilyMembership, ListItem, Product, Shop


class UsualShopFallbackTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="usual_shop_user")
        self.family = Family.objects.create(name="Usual shops")
        self.other = Family.objects.create(name="Other shops")
        self.category_shop = Shop.objects.create(
            family=self.family, shop_name="Category shop", type_of_shop=1,
        )
        self.product_shop = Shop.objects.create(
            family=self.family, shop_name="Product shop", type_of_shop=1,
        )
        self.explicit_shop = Shop.objects.create(
            family=self.family, shop_name="Explicit shop", type_of_shop=1,
        )
        self.category = Category.objects.create(
            family=self.family, category_name="Fruit", usual_shop=self.category_shop,
        )
        self.product = Product.objects.create(
            family=self.family, product_name="Apple", category=self.category,
        )

    def item(self, **kwargs):
        return ListItem.objects.create(
            family=self.family, product=self.product, creator=self.user, **kwargs,
        )

    def test_explicit_product_and_category_precedence_and_future_products(self):
        self.assertEqual(self.item().preferred_shop, self.category_shop)
        self.product.default_shop = self.product_shop
        self.product.save()
        self.assertEqual(self.item().preferred_shop, self.product_shop)
        self.assertEqual(self.item(preferred_shop=self.explicit_shop).preferred_shop,
                         self.explicit_shop)
        future = Product.objects.create(
            family=self.family, product_name="Pear", category=self.category,
        )
        self.assertEqual(ListItem.objects.create(
            family=self.family, product=future, creator=self.user,
        ).preferred_shop, self.category_shop)

    def test_changing_clearing_and_retiring_preserves_existing_items(self):
        old = self.item()
        self.category.usual_shop = self.explicit_shop
        self.category.save()
        self.assertEqual(self.item().preferred_shop, self.explicit_shop)
        self.category.usual_shop = None
        self.category.save()
        self.assertIsNone(self.item().preferred_shop)
        old.refresh_from_db()
        self.assertEqual(old.preferred_shop, self.category_shop)
        self.category.usual_shop = self.category_shop
        self.category.save()
        self.category_shop.current = False
        self.category_shop.save()
        self.assertIsNone(self.item().preferred_shop)
        old.refresh_from_db()
        self.assertEqual(old.preferred_shop_id, self.category_shop.pk)
        self.category_shop.delete()
        self.category.refresh_from_db()
        self.assertIsNone(self.category.usual_shop)

    def test_category_rejects_foreign_or_retired_shop(self):
        foreign = Shop.objects.create(
            family=self.other, shop_name="Foreign", type_of_shop=1,
        )
        self.category.usual_shop = foreign
        with self.assertRaises(ValidationError):
            self.category.full_clean()
        self.category_shop.current = False
        self.category_shop.save()
        self.category.usual_shop = self.category_shop
        with self.assertRaises(ValidationError):
            self.category.full_clean()


class UsualShopCatalogueTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username="usual_admin")
        self.member = User.objects.create_user(username="usual_member")
        self.family = Family.objects.create(name="Usual catalogue")
        self.other = Family.objects.create(name="Other catalogue")
        FamilyMembership.objects.create(
            family=self.family, user=self.admin, display_name="Admin", role="admin",
        )
        FamilyMembership.objects.create(
            family=self.family, user=self.member, display_name="Member",
        )
        self.shop = Shop.objects.create(
            family=self.family, shop_name="Local", type_of_shop=1,
        )
        self.category = Category.objects.create(
            family=self.family, category_name="Fruit",
        )

    def url(self, name, **kwargs):
        return reverse(name, kwargs={"family_slug": self.family.slug, **kwargs})

    def test_category_edit_accepts_local_shop_and_rejects_foreign_shop(self):
        self.client.force_login(self.admin)
        foreign = Shop.objects.create(
            family=self.other, shop_name="Foreign", type_of_shop=1,
        )
        url = self.url("category_detail", slug=self.category.slug)
        response = self.client.post(url, {
            "category_name": "Fruit", "notes": "", "usual_shop": foreign.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.category.refresh_from_db()
        self.assertIsNone(self.category.usual_shop)
        self.assertRedirects(self.client.post(url, {
            "category_name": "Fruit", "notes": "", "usual_shop": self.shop.pk,
        }), self.url("category_list"))
        self.category.refresh_from_db()
        self.assertEqual(self.category.usual_shop, self.shop)

    def test_non_admin_cannot_edit_or_see_usual_shop_field(self):
        self.client.force_login(self.member)
        url = self.url("category_detail", slug=self.category.slug)
        response = self.client.get(url)
        self.assertNotContains(response, 'name="usual_shop"')
        self.assertEqual(self.client.post(url, {
            "category_name": "Fruit", "notes": "", "usual_shop": self.shop.pk,
        }).status_code, 403)
        self.category.refresh_from_db()
        self.assertIsNone(self.category.usual_shop)

    def test_retiring_shop_clears_preference_but_preserves_existing_item(self):
        self.client.force_login(self.admin)
        self.category.usual_shop = self.shop
        self.category.save()
        product = Product.objects.create(
            family=self.family, product_name="Pear", category=self.category,
        )
        item = ListItem.objects.create(
            family=self.family, product=product, creator=self.admin,
        )
        self.assertRedirects(
            self.client.post(self.url("shop_delete", slug=self.shop.slug)),
            self.url("shop_list"),
        )
        self.category.refresh_from_db()
        item.refresh_from_db()
        self.assertIsNone(self.category.usual_shop)
        self.assertEqual(item.preferred_shop, self.shop)
        self.assertIsNone(ListItem.objects.create(
            family=self.family, product=product, creator=self.admin,
        ).preferred_shop)
