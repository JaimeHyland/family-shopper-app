from django.urls import reverse
from django.utils import timezone

from .models import ListItem, PendingPasswordChange, ShoppingList
from .tests import TwoFamilyTestCase, create_family_with_members


class ShoppingListAPITests(TwoFamilyTestCase):
    route = "api-family-shopping-list"

    def test_member_receives_only_current_units_on_own_open_list(self):
        def create_unit(**fields):
            return ListItem.objects.create(
                family=self.family_a,
                product=self.product_a,
                creator=self.admin_a,
                **fields,
            )

        basketed = create_unit(in_basket=True, put_in_basket_by=self.member_a)
        cancelled = create_unit(cancelled=True)
        bought = create_unit(
            date_bought=timezone.now(), buyer=self.member_a, quantity_bought=1,
        )
        create_unit(current=False)
        closed_list = ShoppingList.objects.create(
            family=self.family_a, status=ShoppingList.Status.CLOSED,
        )
        create_unit(shopping_list=closed_list)

        self.client.force_login(self.member_a)
        response = self.client.get(self.url_a(self.route))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "items": [
                {
                    "id": item.pk,
                    "product_name": self.product_a.product_name,
                    "quantity_required": 1,
                    "quantity_bought": quantity_bought,
                    "state": state,
                }
                for item, quantity_bought, state in (
                    (self.list_item_a, 0, "ordinary"),
                    (basketed, 0, "in_basket"),
                    (cancelled, 0, "cancelled"),
                    (bought, 1, "bought"),
                )
            ],
        })

    def test_family_without_open_list_remains_without_one(self):
        family, member, _ = create_family_with_members("Empty", "empty_admin")
        self.client.force_login(member)

        response = self.client.get(reverse(
            self.route, kwargs={"family_slug": family.slug},
        ))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"items": []})
        self.assertFalse(ShoppingList.objects.filter(family=family).exists())

    def test_nonmember_and_unknown_family_receive_same_json_404(self):
        self.client.force_login(self.member_a)
        nonmember = self.client.get(self.url_b(self.route))
        unknown = self.client.get(reverse(
            self.route, kwargs={"family_slug": "unknown-family"},
        ))

        for response in (nonmember, unknown):
            self.assertEqual(response.status_code, 404)
            self.assertIn("detail", response.json())
        self.assertEqual(nonmember.json(), unknown.json())

    def test_signed_out_caller_receives_json_403(self):
        response = self.client.get(self.url_a(self.route))

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json(), {"detail": "Authentication credentials were not provided."},
        )

    def test_pending_password_change_receives_json_403_without_redirect(self):
        PendingPasswordChange.objects.create(user=self.member_a)
        self.client.force_login(self.member_a)

        response = self.client.get(self.url_a(self.route))

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "password_change_required")
        self.assertNotIn("items", response.json())
        self.assertNotIn("Location", response.headers)

    def test_authenticated_post_is_not_allowed(self):
        self.client.force_login(self.member_a)

        response = self.client.post(self.url_a(self.route))

        self.assertEqual(response.status_code, 405)
        self.assertIn("detail", response.json())
