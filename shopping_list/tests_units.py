from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from threading import Barrier
from unittest.mock import patch

from asgiref.sync import sync_to_async
from channels.testing import WebsocketCommunicator
from django.core.management import call_command
from django.db import close_old_connections, connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder
from django.db.models.query import QuerySet
from django.test import Client, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone

from family_shopping_list.consumers import ShoppingConsumer
from .models import ListItem, ShoppingList
from .tests import TwoFamilyTestCase, TwoFamilyFixtureMixin, add_test_units, ws_path
from .views import aggregate_product_rows, aggregate_unit_rows


class ConsolidatedProductRowTests(TwoFamilyTestCase):
    def rows(self, viewer=None, remaining=None):
        return aggregate_product_rows(
            ListItem.objects.filter(
                family=self.family_a, current=True,
                shopping_list=self.list_item_a.shopping_list,
            ).order_by('pk'),
            self.family_a, (viewer or self.member_a).pk, remaining,
        )

    def test_mixed_states_and_owners_form_one_row_without_mutating_units(self):
        units = add_test_units(self.list_item_a, 5)
        for unit, owner in zip(units[:2], [self.member_a, self.admin_a]):
            unit.in_basket = True
            unit.put_in_basket_by = owner
            unit.save()
        for unit, buyer in zip(units[2:4], [self.member_a, self.admin_a]):
            unit.date_bought = timezone.now()
            unit.quantity_bought = 1
            unit.buyer = buyer
            unit.save()
        units[4].cancelled = True
        units[4].cancelled_by = self.admin_a
        units[4].save()
        before = list(ListItem.objects.order_by('pk').values())
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(
            (row.unit_count, row.unassigned_count, row.basket_count,
             row.bought_count, row.cancelled_count), (6, 1, 2, 2, 1),
        )
        self.assertEqual(row.on_list_count, 5)
        self.assertEqual(
            {(group.owner_name, group.unit_count) for group in row.basket_groups},
            {('member_a', 1), ('admin_a', 1)},
        )
        self.assertEqual(
            {(group.buyer_name, group.unit_count) for group in row.bought_groups},
            {('member_a', 1), ('admin_a', 1)},
        )
        self.assertEqual(set(row.unit_ids), {self.list_item_a.pk, *(u.pk for u in units)})
        self.assertEqual(row.put_in_basket_id, self.list_item_a.pk)
        self.assertEqual(row.remove_unit_id, self.list_item_a.pk)
        self.assertEqual(row.return_unit_id, units[0].pk)
        self.assertFalse(row.bought_only)
        self.assertFalse(row.all_cancelled)
        self.assertEqual(row.progress_state, 'partial')
        self.assertEqual(row.progress_basket_owner_count, 2)
        self.assertEqual(list(ListItem.objects.order_by('pk').values()), before)

    def test_controls_target_eligible_units_even_when_first_unit_is_bought(self):
        free, own, other = add_test_units(self.list_item_a, 3)
        self.list_item_a.date_bought = timezone.now()
        self.list_item_a.quantity_bought = 1
        self.list_item_a.save()
        for unit, owner in [(own, self.member_a), (other, self.admin_a)]:
            unit.in_basket = True
            unit.put_in_basket_by = owner
            unit.save()
        row = self.rows()[0]
        self.assertEqual(row.add_unit_id, free.pk)
        self.assertEqual(row.remove_unit_id, free.pk)
        self.assertEqual(row.put_in_basket_id, free.pk)
        self.assertEqual(row.return_unit_id, own.pk)
        self.assertEqual(self.rows(self.admin_a)[0].return_unit_id, other.pk)

    def test_basket_exhaustion_and_bought_only_rows_keep_assignment(self):
        self.list_item_a.in_basket = True
        self.list_item_a.put_in_basket_by = self.admin_a
        self.list_item_a.save()
        row = self.rows()[0]
        self.assertEqual(row.progress_state, 'complete')
        self.assertEqual(row.put_in_basket_id, self.list_item_a.pk)
        self.assertIsNone(row.remove_unit_id)
        self.assertIsNone(row.return_unit_id)
        self.assertEqual(row.add_unit_id, self.list_item_a.pk)
        self.list_item_a.date_bought = timezone.now()
        self.list_item_a.quantity_bought = 1
        self.list_item_a.in_basket = False
        self.list_item_a.save()
        row = self.rows()[0]
        self.assertTrue(row.bought_only)
        self.assertEqual(row.progress_state, 'complete')
        self.assertEqual(row.bought_count, 1)
        self.assertEqual(row.add_unit_id, self.list_item_a.pk)
        self.assertEqual(row.put_in_basket_id, self.list_item_a.pk)
        self.assertIsNone(row.return_unit_id)

    def test_filtered_basket_row_can_assign_unfiltered_eligible_unit(self):
        self.list_item_a.in_basket = True
        self.list_item_a.put_in_basket_by = self.admin_a
        self.list_item_a.save()
        row = self.rows(remaining={self.product_a.pk: 1})[0]
        self.assertEqual(row.unassigned_count, 0)
        self.assertEqual(row.put_in_basket_id, self.list_item_a.pk)
        self.assertIsNone(row.remove_unit_id)

    def test_distinct_product_ids_never_merge(self):
        from .models import Product
        variant = Product.objects.create(
            family=self.family_a, creator=self.admin_a,
            product_name='Product A variant', category=self.category_a,
            default_shop=self.shop_a, based_on=self.product_a,
        )
        ListItem.objects.create(
            family=self.family_a, product=variant, creator=self.admin_a,
        )
        self.assertEqual({row.product_id for row in self.rows()},
                         {self.product_a.pk, variant.pk})


class UnitControlTests(TwoFamilyTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.member_a)

    def action(self, item, action):
        return self.client.post(self.url_a('shopping_list'), {
            'item_id': item.pk, 'action': action,
        })

    def unit(self, **overrides):
        values = dict(
            family=self.family_a, product=self.product_a,
            creator=self.admin_a, request_key=self.list_item_a.request_key,
        )
        values.update(overrides)
        return ListItem.objects.create(**values)

    def controls(self, language="en"):
        class Controls(HTMLParser):
            def __init__(self):
                super().__init__()
                self.buttons = {}
                self.active = None

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == 'button' and 'data-basket-action' in attrs:
                    self.active = attrs
                    self.buttons[attrs['data-basket-action']] = attrs
                elif tag == 'svg' and self.active is not None:
                    self.active['icon'] = attrs

            def handle_endtag(self, tag):
                if tag == 'button' and self.active is not None:
                    self.active = None

        parser = Controls()
        parser.feed(self.client.get(self.url_a('shopping_list'), HTTP_ACCEPT_LANGUAGE=language).content.decode())
        return parser.buttons

    def test_controls_and_titles_follow_row_state_and_ownership(self):
        ordinary = self.controls()
        self.assertEqual(set(ordinary), {'add_unit', 'remove_unit', 'add_to_basket', 'remove_from_basket'})
        self.assertEqual({a for a, b in ordinary.items() if 'disabled' not in b}, {'add_unit', 'remove_unit', 'add_to_basket'})
        self.action(self.list_item_a, 'add_to_basket')
        own = self.controls()
        self.assertEqual(set(own), {'add_unit', 'remove_unit', 'add_to_basket', 'remove_from_basket'})
        self.assertEqual({a for a, b in own.items() if 'disabled' not in b}, {'add_unit', 'remove_from_basket'})
        expected = {
            'add_unit': 'Add one item to the shopping list',
            'remove_unit': 'Remove one from list and reduce the required quantity by one',
            'remove_from_basket': 'Return one item from my basket',
        }
        for action, button in {**ordinary, **own}.items():
            title = expected.get(action)
            if action != 'add_to_basket':
                self.assertEqual(button['icon']['aria-hidden'], 'true')
                self.assertEqual(button['icon']['focusable'], 'false')
                self.assertEqual(button['title'], title)
            else:
                self.assertNotIn('title', button)
            self.assertEqual(
                button['aria-label'],
                'Add one to basket' if action == 'add_to_basket' else f'Product A: {title}',
            )
            if 'disabled' in button:
                self.assertEqual(button['aria-disabled'], 'true')
        self.client.force_login(self.admin_a)
        self.assertEqual(
            set(self.controls()), {'add_unit', 'remove_unit', 'add_to_basket', 'remove_from_basket'},
        )
        self.assertEqual({a for a, b in self.controls().items() if 'disabled' not in b}, {'add_unit'})
        self.client.force_login(self.member_a)
        self.action(self.list_item_a, 'remove_from_basket')
        self.action(self.list_item_a, 'cancel')
        self.assertTrue(all('disabled' in b for b in self.controls().values()))
        self.action(self.list_item_a, 'uncancel')
        self.action(self.list_item_a, 'add_to_basket')
        self.client.post(self.url_a('shopping_list'), {'action': 'buy_basket'})
        bought = self.controls()
        self.assertEqual(set(bought), {'add_to_basket', 'add_unit', 'remove_unit'})
        self.assertIn('disabled', bought['remove_unit'])

    def test_disabled_controls_and_modal_are_accessible_and_localized(self):
        self.action(self.list_item_a, 'add_to_basket')
        self.client.force_login(self.admin_a)
        for language in ('en', 'de', 'es'):
            from .templatetags.i18n_json import _load_catalog
            from html import escape
            catalog = _load_catalog(language)
            page = self.client.get(self.url_a('shopping_list'), HTTP_ACCEPT_LANGUAGE=language)
            html = page.content.decode()
            self.assertIn(escape(catalog['shopping_list.remove_unavailable']), html)
            keys = dict(add_unit='add_unit', remove_unit='remove_unit', remove_from_basket='return_unit')
            for action, button in self.controls(language).items():
                if action == 'add_to_basket':
                    self.assertNotIn('title', button)
                else:
                    self.assertEqual(button['title'], catalog['shopping_list.' + keys[action]])
                if 'disabled' in button:
                    self.assertIn('tabindex="0" role="button" aria-disabled="true"', html)
            self.assertIn(
                f'title="{escape(catalog["shopping_list.row_tooltip.adjust_covered"])}"', html,
            )
            self.assertIn(
                'aria-haspopup="dialog" aria-controls="itemDetailsModal"', html,
            )
            self.assertIn('aria-labelledby="itemDetailsModalLabel"', html)
            for key in ('unavailable', 'basket_notice_one', 'basket_notice_many', 'complete_notice'):
                self.assertIn(escape(catalog['shopping_list.item_details.' + key]), html)
            self.assertIn('aria-labelledby="finalUnitModalLabel" aria-describedby="finalUnitModalDescription"', html)
            for key in ('title', 'description', 'dismiss', 'confirm'):
                self.assertIn(escape(catalog['shopping_list.final_unit.' + key]), html)
            self.assertIn('id="confirm-final-unit"', html)
            self.assertNotIn('id="extraUnitModal"', html)
            self.assertIn('data-bs-dismiss="modal"', html)

    def test_plus_creates_one_ordinary_unit_for_each_source_owner(self):
        for owner in (None, self.member_a, self.admin_a):
            with self.subTest(owner=owner):
                source = self.list_item_a
                source.in_basket = owner is not None
                source.put_in_basket_by = owner
                source.time_put_in_basket = timezone.now() if owner else None
                source.buyer = self.admin_a
                source.restored_by = self.admin_a
                source.creator_notes = 'shared request notes'
                source.save()
                before = list(ListItem.objects.order_by('pk').values())
                ids = [row['id'] for row in before]
                self.assertEqual(self.action(source, 'add_unit').status_code, 200)
                self.assertEqual(list(ListItem.objects.filter(pk__in=ids).order_by('pk').values()), before)
                new = ListItem.objects.exclude(pk__in=ids).get()
                for field in ('family_id', 'product_id', 'shopping_list_id',
                              'request_key', 'creator_id', 'preferred_shop_id',
                              'creator_notes', 'shopper_notes'):
                    self.assertEqual(getattr(new, field), getattr(source, field))
                self.assertEqual(new.quantity_required, 1)
                self.assertEqual(new.quantity_bought, 0)
                self.assertFalse(new.in_basket)
                self.assertFalse(new.cancelled)
                for field in ('put_in_basket_by_id', 'time_put_in_basket',
                              'buyer_id', 'date_bought', 'shop_bought_id',
                              'cancelled_by_id', 'date_cancelled', 'restored_by_id'):
                    self.assertIsNone(getattr(new, field), field)

    def test_plus_can_use_bought_unit_as_anchor(self):
        self.list_item_a.date_bought = timezone.now()
        self.list_item_a.save()
        self.assertEqual(self.action(self.list_item_a, 'add_unit').status_code, 200)
        added = ListItem.objects.filter(
            family=self.family_a, product=self.product_a, date_bought__isnull=True,
        ).get()
        self.assertFalse(added.in_basket)
        self.assertFalse(added.cancelled)

    def test_quantity_dialogs_share_controls_and_keep_page_actions_separate(self):
        from .templatetags.i18n_json import _load_catalog
        from html import escape

        self.client.force_login(self.admin_a)
        self.client.post(self.url_a('add_to_shopping_list'), {
            'selected-products': [self.product_a.pk],
        })
        for language in ('en', 'de', 'es'):
            catalog = _load_catalog(language)
            shopping = self.client.get(
                self.url_a('shopping_list'), HTTP_ACCEPT_LANGUAGE=language,
            ).content.decode()
            products = self.client.get(
                self.url_a('product_list'), HTTP_ACCEPT_LANGUAGE=language,
            ).content.decode()
            self.assertIn(escape(catalog['shopping_list.adjust_quantity']), shopping)
            self.assertIn('shopping_list/icons/quantity-adjust.svg', shopping)
            for html in (shopping, products):
                self.assertIn('class="quantity-controls"', html)
                self.assertIn('data-basket-action="add_unit"', html)
                self.assertIn('data-basket-action="remove_unit"', html)
            self.assertIn('data-basket-action="remove_from_basket"', shopping)
            self.assertNotIn('data-basket-action="remove_from_basket"', products)
            self.assertIn(escape(catalog['shopping_list.create_variant']), products)
            self.assertNotIn('name="variant_name"', shopping)
            self.assertIn('product-name-text fw-bold', products)
            self.assertIn(escape(catalog['tooltip.adjust_list_quantity']), products)
            self.assertNotIn("Don't add it this time", products)

    def test_minus_removes_only_ordinary_units_and_last_ordinary_row(self):
        ordinary = self.unit()
        baskets = [self.unit(in_basket=True, put_in_basket_by=owner)
                   for owner in (self.member_a, self.admin_a)]
        before = list(ListItem.objects.filter(pk__in=[u.pk for u in baskets]).order_by('pk').values())
        self.assertEqual(self.action(self.list_item_a, 'remove_unit').status_code, 200)
        self.list_item_a.refresh_from_db()
        self.assertTrue(self.list_item_a.cancelled)
        self.assertEqual(self.list_item_a.cancelled_by, self.member_a)
        page = self.client.get(self.url_a('shopping_list'))
        self.assertEqual(len(page.context['shopping_list']), 1)
        row = page.context['shopping_list'][0]
        self.assertEqual((row.unit_count, row.unassigned_count, row.basket_count),
                         (4, 1, 2))
        self.assertEqual(self.action(ordinary, 'remove_unit').status_code, 409)
        self.assertEqual(self.action(ordinary, 'cancel_final_unit').status_code, 200)
        page = self.client.get(self.url_a('shopping_list'))
        self.assertTrue(all(r.state in ('in_basket', 'cancelled') for r in page.context['shopping_list']))
        self.assertEqual(list(ListItem.objects.filter(pk__in=[u.pk for u in baskets]).order_by('pk').values()), before)
        for unit in baskets:
            self.assertEqual(self.action(unit, 'remove_unit').status_code, 403)

    def test_final_unit_confirmation_preserves_data_until_confirmed(self):
        other = self.unit(in_basket=True, put_in_basket_by=self.admin_a)
        snapshot = list(ListItem.objects.order_by('pk').values())
        response = self.action(self.list_item_a, 'remove_unit')
        self.assertEqual(response.status_code, 409)
        self.assertTrue(response.json()['confirmation_required'])
        self.assertEqual(response.json()['item_id'], self.list_item_a.pk)
        self.assertEqual(list(ListItem.objects.order_by('pk').values()), snapshot)
        self.assertEqual(self.action(self.list_item_a, 'cancel_final_unit').status_code, 200)
        self.list_item_a.refresh_from_db()
        self.assertTrue(self.list_item_a.cancelled)
        self.assertEqual(self.list_item_a.cancelled_by, self.member_a)
        self.assertIsNotNone(self.list_item_a.date_cancelled)
        self.assertIsNone(self.list_item_a.restored_by)
        self.assertEqual(ListItem.objects.filter(pk=other.pk).values().get(), snapshot[-1])

    def test_returned_unit_is_removable_but_basketed_and_bought_are_not(self):
        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 302)
        product = next(p for p in self.client.get(
            self.url_a('product_list'),
        ).context['product_list'] if p.pk == self.product_a.pk)
        self.assertIsNone(product.list_removable_item_id)
        self.assertEqual(self.action(self.list_item_a, 'remove_unit').status_code, 403)

        self.assertEqual(self.action(self.list_item_a, 'remove_from_basket').status_code, 302)
        product = next(p for p in self.client.get(
            self.url_a('product_list'),
        ).context['product_list'] if p.pk == self.product_a.pk)
        self.assertEqual(product.list_removable_item_id, self.list_item_a.pk)
        self.assertEqual(self.action(self.list_item_a, 'remove_unit').status_code, 409)
        self.assertEqual(self.action(self.list_item_a, 'cancel_final_unit').status_code, 200)
        self.list_item_a.refresh_from_db()
        self.assertTrue(self.list_item_a.cancelled)

        bought = self.unit(date_bought=timezone.now(), quantity_bought=1)
        product = next(p for p in self.client.get(
            self.url_a('product_list'),
        ).context['product_list'] if p.pk == self.product_a.pk)
        self.assertIsNone(product.list_removable_item_id)
        self.assertEqual(self.action(bought, 'remove_unit').status_code, 409)

    def test_claim_prevents_stale_confirmed_removal(self):
        self.assertEqual(self.action(self.list_item_a, 'remove_unit').status_code, 409)
        self.client.force_login(self.admin_a)
        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 302)
        self.client.force_login(self.member_a)
        self.assertEqual(self.action(self.list_item_a, 'cancel_final_unit').status_code, 403)
        self.list_item_a.refresh_from_db()
        self.assertTrue(self.list_item_a.in_basket)
        self.assertFalse(self.list_item_a.cancelled)

    def test_confirmed_removal_prevents_stale_claim(self):
        self.assertEqual(self.action(self.list_item_a, 'remove_unit').status_code, 409)
        self.assertEqual(self.action(self.list_item_a, 'cancel_final_unit').status_code, 200)
        self.client.force_login(self.admin_a)
        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 400)
        self.list_item_a.refresh_from_db()
        self.assertTrue(self.list_item_a.cancelled)
        self.assertFalse(self.list_item_a.in_basket)

    def test_products_dialog_remove_control_is_localized_and_reflects_eligibility(self):
        from html import escape
        from .templatetags.i18n_json import _load_catalog

        self.client.post(self.url_a('add_to_shopping_list'), {
            'selected-products': [self.product_a.pk],
        })
        for language in ('en', 'de', 'es'):
            catalog = _load_catalog(language)
            html = self.client.get(
                self.url_a('product_list'), HTTP_ACCEPT_LANGUAGE=language,
            ).content.decode()
            self.assertIn(escape(catalog['shopping_list.remove_unit']), html)
            self.assertIn(escape(catalog['shopping_list.remove_unavailable']), html)
            self.assertIn(f'data-item-id="{self.list_item_a.pk}"', html)
            self.assertIn('id="finalUnitModal"', html)
        self.action(self.list_item_a, 'add_to_basket')
        html = self.client.get(self.url_a('product_list')).content.decode()
        control = html.split('quantity-remove-control', 1)[1].split('</span>', 1)[0]
        self.assertIn('disabled', control)
        self.assertIn('No outstanding unit is available to remove.', control)

    def test_quantity_dialog_hides_remove_without_permission(self):
        membership = self.family_a.memberships.get(user=self.member_a)
        membership.can_remove_list = False
        membership.save()
        self.client.post(self.url_a('add_to_shopping_list'), {
            'selected-products': [self.product_a.pk],
        })
        products = self.client.get(self.url_a('product_list')).content.decode()
        shopping = self.client.get(self.url_a('shopping_list')).content.decode()
        self.assertNotIn('class="unit-control quantity-remove-control', products)
        self.assertNotIn('class="unit-control quantity-remove-control', shopping)
        self.assertIn('data-basket-action="add_unit"', products)

    def test_minus_counts_unbasketed_units_hidden_by_filters(self):
        from .models import Shop
        shop = Shop.objects.create(family=self.family_a, creator=self.admin_a,
                                   shop_name='Hidden shop', type_of_shop=1)
        self.unit(preferred_shop=shop)
        page = self.client.get(self.url_a('shopping_list'), {
            'filter_applied': '1', 'filter_shops': [self.shop_a.pk],
        })
        self.assertEqual(page.context['shopping_list'][0].unit_count, 1)
        self.assertEqual(self.action(self.list_item_a, 'remove_unit').status_code, 200)
        remaining = ListItem.objects.get(family=self.family_a, cancelled=False)
        self.assertEqual(self.action(remaining, 'remove_unit').status_code, 409)

    def test_stale_confirmation_cannot_cancel_when_quantity_has_increased(self):
        self.assertEqual(self.action(self.list_item_a, 'remove_unit').status_code, 409)
        self.unit()
        snapshot = list(ListItem.objects.order_by('pk').values())
        self.assertEqual(self.action(self.list_item_a, 'cancel_final_unit').status_code, 409)
        self.assertEqual(list(ListItem.objects.order_by('pk').values()), snapshot)

    def test_down_and_return_move_existing_unit_without_creating_or_deleting(self):
        before = ListItem.objects.count()
        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 302)
        self.list_item_a.refresh_from_db()
        self.assertTrue(self.list_item_a.in_basket)
        self.assertEqual(self.list_item_a.put_in_basket_by, self.member_a)
        self.assertEqual(ListItem.objects.count(), before)
        self.assertEqual(self.action(self.list_item_a, 'remove_from_basket').status_code, 302)
        self.list_item_a.refresh_from_db()
        self.assertFalse(self.list_item_a.in_basket)
        self.assertIsNone(self.list_item_a.put_in_basket_by)
        self.assertIsNone(self.list_item_a.time_put_in_basket)
        self.assertEqual(ListItem.objects.count(), before)

    def test_return_and_purchase_cannot_affect_another_members_basket(self):
        other = self.unit(in_basket=True, put_in_basket_by=self.admin_a)
        self.action(self.list_item_a, 'add_to_basket')
        before = ListItem.objects.filter(pk=other.pk).values().get()
        self.assertEqual(self.action(other, 'remove_from_basket').status_code, 403)
        self.client.post(self.url_a('shopping_list'), {'action': 'buy_basket'})
        self.assertEqual(ListItem.objects.filter(pk=other.pk).values().get(), before)
        self.list_item_a.refresh_from_db()
        self.assertEqual(self.list_item_a.buyer, self.member_a)

    def test_four_actions_reject_other_families_and_terminal_or_closed_units(self):
        actions = ('add_unit', 'remove_unit', 'cancel_final_unit', 'add_to_basket', 'remove_from_basket')
        before = list(ListItem.objects.order_by('pk').values())
        for action in actions:
            self.assertEqual(self.action(self.list_item_b, action).status_code, 404)
        self.assertEqual(list(ListItem.objects.order_by('pk').values()), before)
        self.action(self.list_item_a, 'cancel')
        before = list(ListItem.objects.order_by('pk').values())
        for action in actions:
            self.assertIn(self.action(self.list_item_a, action).status_code, (400, 403, 409))
        self.assertEqual(list(ListItem.objects.order_by('pk').values()), before)
        self.action(self.list_item_a, 'uncancel')
        self.action(self.list_item_a, 'add_to_basket')
        self.client.post(self.url_a('shopping_list'), {'action': 'buy_basket'})
        before = list(ListItem.objects.order_by('pk').values())
        for action in ('remove_unit', 'cancel_final_unit', 'remove_from_basket'):
            self.assertEqual(self.action(self.list_item_a, action).status_code, 409)
        self.assertEqual(list(ListItem.objects.order_by('pk').values()), before)
        self.client.force_login(self.admin_a)
        self.client.post(self.url_a('close_shopping_list'), {
            'shopping_list_id': self.list_item_a.shopping_list_id,
        })
        before = list(ListItem.objects.order_by('pk').values())
        for action in actions:
            self.assertEqual(self.action(self.list_item_a, action).status_code, 400)
        self.assertEqual(list(ListItem.objects.order_by('pk').values()), before)


class UnitBasketTests(TwoFamilyTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.member_a)

    def add_units(self, count):
        return [ListItem.objects.create(
            family=self.family_a, product=self.product_a,
            creator=self.admin_a, request_key=self.list_item_a.request_key,
            creator_notes='original request notes',
        ) for _ in range(count)]

    def action(self, item, action):
        return self.client.post(self.url_a('shopping_list'), {
            'item_id': item.pk, 'action': action,
        })

    def rows(self):
        return aggregate_product_rows(ListItem.objects.filter(
            family=self.family_a, current=True,
        ), self.family_a, self.member_a.pk)

    def test_purchase_button_tracks_own_basket_on_page_and_live_refresh(self):
        def assert_button(enabled):
            page = self.client.get(self.url_a('shopping_list'))
            html = page.content.decode()
            header, bar = html.split('<div class="shopping-list-fixed-actions">', 1)
            bar = bar.split('</form>', 1)[0]
            button = bar.split('id="buy-my-basket-btn"', 1)[1].split('>', 1)[0]
            self.assertEqual('disabled' not in button, enabled)
            self.assertIn('data-bs-target="#buyBasketModal"', button)
            self.assertNotIn('data-bs-target="#listCompleteModal"', header)
            close = bar.split('data-bs-target="#listCompleteModal"', 1)[0].rsplit('<button', 1)[1]
            self.assertNotIn('disabled', close)
            self.assertLess(bar.index('id="buy-my-basket-btn"'), bar.index('data-bs-target="#listCompleteModal"'))
            data = self.client.get(self.url_a('shopping_list'), {'rows_only': '1'}).json()
            self.assertEqual(data['has_basket_items'], enabled)

        assert_button(False)
        self.action(self.list_item_a, 'add_to_basket')
        assert_button(True)
        self.action(self.list_item_a, 'remove_from_basket')
        assert_button(False)
        self.action(self.list_item_a, 'add_to_basket')
        self.client.post(self.url_a('shopping_list'), {'action': 'buy_basket'})
        assert_button(False)

    def test_purchase_button_ignores_other_owners_and_list_filters(self):
        self.action(self.list_item_a, 'add_to_basket')
        self.client.force_login(self.admin_a)
        page = self.client.get(self.url_a('shopping_list'))
        self.assertFalse(page.context['has_basket_items'])
        self.client.force_login(self.member_a)
        page = self.client.get(self.url_a('shopping_list'), {
            'filter_applied': '1', 'filter_mode': 'exclude',
            'filter_categories': [self.category_a.pk],
        })
        self.assertEqual(page.context['shopping_list'], [])
        self.assertTrue(page.context['has_basket_items'])

    def test_one_unit_can_be_put_in_and_returned(self):
        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 302)
        self.list_item_a.refresh_from_db()
        self.assertEqual(self.list_item_a.put_in_basket_by, self.member_a)
        self.assertEqual(self.action(self.list_item_a, 'remove_from_basket').status_code, 302)
        self.list_item_a.refresh_from_db()
        self.assertFalse(self.list_item_a.in_basket)
        self.assertFalse(self.list_item_a.cancelled)
        self.assertIsNone(self.list_item_a.put_in_basket_by)

    def test_each_down_assigns_one_unit_and_remaining_units_group(self):
        self.add_units(3)
        self.action(self.list_item_a, 'add_to_basket')
        self.action(self.list_item_a, 'add_to_basket')
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].unit_count, rows[0].basket_count,
                          rows[0].unassigned_count), (4, 2, 2))
        self.assertTrue(all(r.quantity_required == 1 for r in rows))

    def test_multiple_owners_and_remaining_units_share_one_row(self):
        units = self.add_units(3)
        self.action(self.list_item_a, 'add_to_basket')
        self.client.force_login(self.admin_a)
        self.action(units[-1], 'add_to_basket')
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual({group.put_in_basket_by_id for group in rows[0].basket_groups}, {
            self.member_a.pk, self.admin_a.pk,
        })
        self.assertEqual(rows[0].unassigned_count, 2)

    def test_down_rejects_exhausted_product_and_return_rejects_other_owner(self):
        self.action(self.list_item_a, 'add_to_basket')
        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 409)
        self.client.force_login(self.admin_a)
        self.assertEqual(self.action(self.list_item_a, 'remove_from_basket').status_code, 403)
        self.assertEqual(ListItem.objects.filter(product=self.product_a).count(), 1)

    def test_purchase_only_own_units_and_preserves_per_unit_buyers(self):
        second, ordinary = self.add_units(2)
        self.action(self.list_item_a, 'add_to_basket')
        self.client.force_login(self.admin_a)
        self.action(second, 'add_to_basket')
        self.client.post(self.url_a('shopping_list'), {'action': 'buy_basket'})
        second.refresh_from_db()
        self.assertEqual(second.buyer, self.admin_a)
        self.assertEqual(second.quantity_bought, 1)
        self.list_item_a.refresh_from_db()
        self.assertTrue(self.list_item_a.in_basket)
        ordinary.refresh_from_db()
        self.assertIsNone(ordinary.date_bought)

    def test_cancel_restore_do_not_silently_change_other_units(self):
        second = self.add_units(1)[0]
        self.action(self.list_item_a, 'cancel')
        self.list_item_a.refresh_from_db()
        self.assertEqual(self.list_item_a.cancelled_by, self.member_a)
        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 400)
        self.client.force_login(self.admin_a)
        self.action(self.list_item_a, 'uncancel')
        self.list_item_a.refresh_from_db()
        self.assertEqual(self.list_item_a.restored_by, self.admin_a)
        second.refresh_from_db()
        self.assertFalse(second.cancelled)
        self.assertIsNone(second.restored_by)

    def test_duplicate_increase_adds_ordinary_unit_with_request_identity(self):
        self.action(self.list_item_a, 'add_to_basket')
        self.client.post(self.url_a('resolve_shopping_list_duplicate'), {
            'product_id': self.product_a.pk, 'choice': 'increase_quantity',
        })
        units = ListItem.objects.filter(product=self.product_a)
        self.assertEqual(units.count(), 2)
        self.assertEqual(units.filter(in_basket=True).count(), 1)
        self.assertEqual(set(units.values_list('request_key', flat=True)), {
            self.list_item_a.request_key,
        })

    def test_close_carries_selected_units_and_notes_but_never_bought(self):
        cancelled, bought = self.add_units(2)
        self.action(cancelled, 'cancel')
        self.action(bought, 'add_to_basket')
        self.client.post(self.url_a('shopping_list'), {'action': 'buy_basket'})
        old_list = self.list_item_a.shopping_list
        self.client.force_login(self.admin_a)
        self.client.post(self.url_a('close_shopping_list'), {
            'shopping_list_id': old_list.pk,
            'carry_forward_unpurchased': 'on', 'carry_forward_cancelled': 'on',
        })
        new_units = ListItem.objects.filter(family=self.family_a, current=True)
        self.assertEqual(new_units.count(), 2)
        self.assertFalse(new_units.filter(cancelled=True).exists())
        self.assertFalse(new_units.filter(date_bought__isnull=False).exists())
        self.assertEqual(set(new_units.values_list('request_key', flat=True)), {
            self.list_item_a.request_key,
        })
        self.assertTrue(new_units.filter(creator_notes='original request notes').exists())
        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 400)

    def test_grouped_fragments_match_initial_page_and_viewer_permissions(self):
        second, third = self.add_units(2)
        self.action(self.list_item_a, 'add_to_basket')
        self.action(second, 'add_to_basket')
        response = self.client.get(self.url_a('shopping_list'))
        self.assertEqual(len(response.context['shopping_list']), 1)
        data = self.client.get(self.url_a('shopping_list'), {'rows_only': '1'}).json()
        self.assertIn(data['rows_html'], response.content.decode())
        self.assertEqual(data['rows_html'].count('<li '), 1)
        self.assertIn('class="unit-total-quantity">3</span>', data['rows_html'])
        self.assertIn('class="unit-basket-quantity">2</span>', data['rows_html'])
        self.assertNotIn('completed-chkbx', data['rows_html'])
        self.assertIn('Add one item to the shopping list', data['rows_html'])
        self.client.force_login(self.admin_a)
        other = self.client.get(self.url_a('shopping_list'), {'rows_only': '1'}).json()
        self.assertIn('data-basket-action="remove_from_basket"', other['rows_html'])
        self.assertIn('disabled aria-disabled="true"', other['rows_html'])
        self.assertEqual(data['shopping_list_id'], third.shopping_list_id)

    def test_fragments_use_viewers_language_and_existing_filters(self):
        self.add_units(1)
        self.client.get(self.url_a('shopping_list'), {
            'filter_applied': '1', 'filter_mode': 'exclude',
            'filter_categories': [self.category_a.pk],
        })
        filtered = self.client.get(self.url_a('shopping_list'), {'rows_only': '1'}).json()
        self.assertNotIn('Product A', filtered['rows_html'])
        self.client.get(self.url_a('shopping_list'), {'filter_applied': '1'})
        for language, label in [('de', 'zur Einkaufsliste'),
                                ('es', 'a la lista de la compra')]:
            data = self.client.get(self.url_a('shopping_list'), {'rows_only': '1'},
                                   HTTP_ACCEPT_LANGUAGE=language).json()
            self.assertIn(label, data['rows_html'])
            self.assertNotIn('Add one unit', data['rows_html'])

    def test_bought_count_counts_units_and_buyer_groups_remain_attributed(self):
        self.add_units(1)
        self.action(self.list_item_a, 'add_to_basket')
        self.action(self.list_item_a, 'add_to_basket')
        self.client.post(self.url_a('shopping_list'), {'action': 'buy_basket'})
        data = self.client.get(self.url_a('shopping_list'), {'rows_only': '1'}).json()
        self.assertEqual(data['bought_count'], 2)
        self.assertEqual(data['rows_html'].count('<li '), 1)
        self.assertIn('bought-only-list-item', data['rows_html'])
        self.assertIn('Bought by member_a: 2', data['rows_html'])

    def test_stale_purchase_form_cannot_purchase_replacement_list_units(self):
        old_id = self.list_item_a.shopping_list_id
        self.client.force_login(self.admin_a)
        self.client.post(self.url_a('close_shopping_list'), {
            'shopping_list_id': old_id, 'carry_forward_unpurchased': 'on',
        })
        new_unit = ListItem.objects.get(family=self.family_a, current=True)
        self.action(new_unit, 'add_to_basket')
        response = self.client.post(self.url_a('shopping_list'), {
            'action': 'buy_basket', 'shopping_list_id': old_id,
        })
        self.assertEqual(response.status_code, 409)
        new_unit.refresh_from_db()
        self.assertIsNone(new_unit.date_bought)

    def test_hidden_units_still_enable_plus_for_visible_product(self):
        from .models import Shop
        second = self.add_units(1)[0]
        other_shop = Shop.objects.create(
            family=self.family_a, creator=self.admin_a,
            shop_name='Other shop', type_of_shop=1,
        )
        second.preferred_shop = other_shop
        second.save()
        self.action(self.list_item_a, 'add_to_basket')
        response = self.client.get(self.url_a('shopping_list'), {
            'filter_applied': '1', 'filter_shops': [self.shop_a.pk],
        })
        row = response.context['shopping_list'][0]
        self.assertEqual(row.units_not_in_baskets, 1)
        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 302)

    def test_detail_quantity_matches_ordinary_group_without_changing_units(self):
        from .models import Product
        self.add_units(1)
        # Independent requests for the same Product share a visible row.
        ListItem.objects.create(
            family=self.family_a, product=self.product_a, creator=self.admin_a,
        )
        for owner in (self.member_a, self.admin_a):
            ListItem.objects.create(
                family=self.family_a, product=self.product_a,
                creator=self.admin_a, in_basket=True,
                put_in_basket_by=owner, time_put_in_basket=timezone.now(),
            )
        ListItem.objects.create(
            family=self.family_a, product=self.product_a, creator=self.admin_a,
            cancelled=True, cancelled_by=self.member_a,
        )
        ListItem.objects.create(
            family=self.family_a, product=self.product_a, creator=self.admin_a,
            date_bought=timezone.now(), buyer=self.member_a, quantity_bought=1,
        )
        closed = ShoppingList.objects.create(
            family=self.family_a, status=ShoppingList.Status.CLOSED,
        )
        ListItem.objects.create(
            family=self.family_a, product=self.product_a, creator=self.admin_a,
            shopping_list=closed, current=False,
        )
        variant = Product.objects.create(
            family=self.family_a, product_name='Product A variant',
            category=self.category_a, default_shop=self.shop_a,
            creator=self.admin_a, based_on=self.product_a,
        )
        ListItem.objects.create(
            family=self.family_a, product=variant, creator=self.admin_a,
        )
        snapshot = list(ListItem.objects.order_by('pk').values())
        response = self.client.get(self.url_a('list_item', slug=self.list_item_a.slug))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['requested_quantity'], 3)
        self.assertContains(response, '<strong>Quantity required:</strong> 3 X')
        self.assertEqual(list(ListItem.objects.order_by('pk').values()), snapshot)

    def test_detail_quantity_respects_visible_group_shop_filter(self):
        from .models import Shop
        self.add_units(1)
        other_shop = Shop.objects.create(
            family=self.family_a, creator=self.admin_a,
            shop_name='Different shop', type_of_shop=1,
        )
        ListItem.objects.create(
            family=self.family_a, product=self.product_a, creator=self.admin_a,
            preferred_shop=other_shop,
        )
        page = self.client.get(self.url_a('shopping_list'), {
            'filter_applied': '1', 'filter_shops': [self.shop_a.pk],
        })
        self.assertEqual(page.context['shopping_list'][0].unit_count, 2)
        detail = self.client.get(self.url_a('list_item', slug=self.list_item_a.slug))
        self.assertEqual(detail.context['requested_quantity'], 2)


class ConsolidatedProductDisplayTests(TwoFamilyTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.member_a)
        self.own, self.other, self.bought = add_test_units(self.list_item_a, 3)
        for unit, owner in [(self.own, self.member_a), (self.other, self.admin_a)]:
            unit.in_basket = True
            unit.put_in_basket_by = owner
            unit.save()
        self.bought.date_bought = timezone.now()
        self.bought.quantity_bought = 1
        self.bought.buyer = self.admin_a
        self.bought.save()

    def test_mixed_product_stays_in_one_row_in_every_grouping_mode(self):
        for group_by in ('none', 'category', 'shop', 'category_shop', 'shop_category'):
            with self.subTest(group_by=group_by):
                page = self.client.get(self.url_a('shopping_list'), {'group_by': group_by})
                rows = page.context['shopping_list']
                self.assertEqual(len(rows), 1)
                html = page.content.decode()
                self.assertEqual(html.count(f'data-product-id="{self.product_a.pk}"'), 1)
                for selector, quantity in [
                    ('total', 4), ('unassigned', 1), ('basket', 2), ('bought', 1),
                ]:
                    self.assertIn(f'class="unit-{selector}-quantity">{quantity}</span>', html)
                summary = html.split('<template class="item-details-template">', 1)[0]
                self.assertIn('basket-primary--partial', summary)
                self.assertIn('Product A</a> x 4', summary)
                self.assertNotIn('quantity-ring', summary)
                self.assertIn('aria-label="Add one to basket"', html)
                self.assertIn('In basket: member_a: 1', html)
                self.assertIn('In basket: admin_a: 1', html)
                self.assertIn('Bought by admin_a: 1', html)
                self.assertIn('<template class="item-details-template">', html)
                self.assertNotIn('member-color-', html.split('product-unit-row', 1)[1].split('>', 1)[0])
                self.assertNotIn('id="bought-items-list"', html)
                self.assertFalse(rows[0].bought_only)

    def test_controls_use_separate_real_unit_ids_and_reenable_after_return(self):
        controls = UnitControlTests.controls(self)
        self.assertNotIn('disabled', controls['add_to_basket'])
        self.assertEqual(controls['add_to_basket']['data-item-id'], str(self.list_item_a.pk))
        self.assertEqual(controls['remove_unit']['data-item-id'], str(self.list_item_a.pk))
        self.assertEqual(controls['remove_from_basket']['data-item-id'], str(self.own.pk))
        self.client.post(self.url_a('shopping_list'), {
            'action': 'add_to_basket', 'item_id': controls['add_to_basket']['data-item-id'],
        })
        self.assertIn('disabled', UnitControlTests.controls(self)['add_to_basket'])
        self.client.post(self.url_a('shopping_list'), {
            'action': 'remove_from_basket', 'item_id': self.own.pk,
        })
        self.assertNotIn('disabled', UnitControlTests.controls(self)['add_to_basket'])
        self.client.force_login(self.admin_a)
        controls = UnitControlTests.controls(self)
        self.assertEqual(controls['remove_from_basket']['data-item-id'], str(self.other.pk))

    def test_status_labels_follow_language_and_member_names_are_escaped(self):
        from .models import FamilyMembership
        from .templatetags.i18n_json import _load_catalog
        FamilyMembership.objects.filter(family=self.family_a, user=self.member_a).update(
            display_name='<script>alert(1)</script>',
        )
        for language in ('en', 'de', 'es'):
            with self.subTest(language=language):
                page = self.client.get(self.url_a('shopping_list'), HTTP_ACCEPT_LANGUAGE=language)
                html = page.content.decode()
                catalog = _load_catalog(language)
                self.assertIn(catalog['shopping_list.item_details.outstanding'], html)
                for key in ('total', 'in_basket', 'bought'):
                    self.assertIn(catalog['shopping_list.status.' + key], html)
                self.assertIn('basket-primary--partial', html)
                self.assertNotIn('quantity-ring', html)
                self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)
                self.assertNotIn('<script>alert(1)</script>', html)

    def test_cancelled_unit_does_not_hide_a_mixed_product(self):
        self.list_item_a.cancelled = True
        self.list_item_a.save()
        page = self.client.get(self.url_a('shopping_list'))
        row = page.context['shopping_list'][0]
        self.assertFalse(row.all_cancelled)
        self.assertEqual(row.cancelled_count, 1)
        self.assertEqual(row.on_list_count, 3)
        self.assertIn('basket-primary--complete', page.content.decode())
        self.assertIn('Product A</a> x 3', page.content.decode())
        self.assertIn('Cancelled: 1', page.content.decode())
        html = page.content.decode().split('product-unit-row', 1)[1].split('>', 1)[0]
        self.assertNotIn('cancelled-list-item', html)


class ProductRowPresentationTests(TwoFamilyTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.member_a)

    def rendered_row(self):
        response = self.client.get(self.url_a('shopping_list'))
        html = response.content.decode()
        start = html.rfind('<li', 0, html.index('product-unit-row'))
        end = html.index('</li>', start) + len('</li>')
        return response, html[start:end]

    def test_ordinary_row_shows_name_and_pale_primary_action(self):
        _response, row = self.rendered_row()

        summary = row.split('<template class="item-details-template">', 1)[0]
        self.assertIn('basket-primary--none', summary)
        self.assertIn('Product A</a>', summary)
        self.assertNotIn(' x 1', summary)
        self.assertNotIn('basket-status-icon', summary)
        self.assertNotIn('quantity-ring', summary)
        self.assertNotIn('1 on list', summary)
        self.assertNotIn('unit-breakdown', summary)
        self.assertNotIn('basket-controls', summary)
        self.assertIn('aria-label="Add one to basket"', summary)
        self.assertIn('basket-action-arrow', summary)
        self.assertIn('basket-action-basket', summary)
        self.assertIn('shopping_list/icons/quantity-adjust.svg', summary)
        self.assertNotIn('Put 1 in my basket', summary)
        self.assertIn('data-item-details aria-haspopup="dialog"', row)
        self.assertGreater(row.index('data-item-details'), row.index('product-name-style'))
        self.assertNotIn('unit-total-quantity">1</span>', summary)
        self.assertIn('data-basket-action="add_unit"', row.split('<template class="item-details-template">', 1)[1])

    def test_translation_catalog_cache_reloads_after_file_change(self):
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        from .templatetags import i18n_json

        with TemporaryDirectory() as directory:
            catalog_path = Path(directory) / 'en.json'
            catalog_path.write_text('{"test.key":"old wording"}', encoding='utf-8')
            with patch.object(i18n_json, 'TRANSLATIONS_DIR', Path(directory)):
                i18n_json._load_catalog_cached.cache_clear()
                try:
                    self.assertEqual(
                        i18n_json._load_catalog('en')['test.key'],
                        'old wording',
                    )
                    before = catalog_path.stat()
                    catalog_path.write_text(
                        '{"test.key":"new wording"}', encoding='utf-8',
                    )
                    os.utime(
                        catalog_path,
                        ns=(before.st_atime_ns, before.st_mtime_ns + 2_000_000_000),
                    )
                    self.assertEqual(
                        i18n_json._load_catalog('en')['test.key'],
                        'new wording',
                    )
                finally:
                    i18n_json._load_catalog_cached.cache_clear()

    def test_summary_renders_translated_in_page_and_rows_refresh(self):
        units = [self.list_item_a] + add_test_units(self.list_item_a, 1)
        for unit in units:
            unit.in_basket = True
            unit.put_in_basket_by = self.member_a
            unit.save()

        for language, label in (
            ('en', 'All required units are covered, and at least one unit is still in a basket.'),
            ('de', 'Alle benötigten Artikel sind abgedeckt, und mindestens ein Artikel ist noch in einem Korb.'),
            ('es', 'Todas las unidades necesarias están cubiertas y al menos una sigue en una cesta.'),
        ):
            with self.subTest(language=language):
                page = self.client.get(
                    self.url_a('shopping_list'),
                    HTTP_ACCEPT_LANGUAGE=language,
                )
                refresh = self.client.get(
                    self.url_a('shopping_list'),
                    {'rows_only': '1'},
                    HTTP_ACCEPT_LANGUAGE=language,
                )
                expected_label = f'aria-label="{label}"'
                self.assertIn('Product A</a> x 2', page.content.decode())
                self.assertIn(expected_label, page.content.decode())
                self.assertIn(f'title="{label}"', page.content.decode())
                self.assertIn('role="img" tabindex="0"', page.content.decode())
                self.assertIn('<template class="item-details-template">', page.content.decode())
                self.assertNotIn('data-countdown-label=', page.content.decode())
                self.assertIn('Product A</a> x 2', refresh.json()['rows_html'])
                self.assertIn(expected_label, refresh.json()['rows_html'])
                self.assertIn('<template class="item-details-template">', refresh.json()['rows_html'])
                self.assertIn('basket-primary--complete', refresh.json()['rows_html'])

    def test_mixed_baskets_show_unassigned_and_mine_counts(self):
        own, other, bought = add_test_units(self.list_item_a, 3)
        own.in_basket = True
        own.put_in_basket_by = self.member_a
        own.save()
        other.in_basket = True
        other.put_in_basket_by = self.admin_a
        other.save()
        bought.date_bought = timezone.now()
        bought.quantity_bought = 1
        bought.buyer = self.admin_a
        bought.save()

        response, row_html = self.rendered_row()
        row = response.context['shopping_list'][0]

        self.assertEqual((row.units_to_buy, row.unassigned_count,
                          row.basket_count, row.my_basket_count,
                          row.bought_count), (3, 1, 2, 1, 1))
        summary = row_html.split('<template class="item-details-template">', 1)[0]
        self.assertIn('basket-primary--partial', summary)
        self.assertNotIn('basket-status-icon', summary)
        self.assertIn('aria-label="Add one to basket"', row_html)
        self.assertIn('In basket: member_a: 1', row_html)
        self.assertIn('In basket: admin_a: 1', row_html)
        self.assertIn('Bought by admin_a: 1', row_html)

    def test_all_remaining_claimed_shows_basket_and_primary_action(self):
        own, other, bought = add_test_units(self.list_item_a, 3)
        for unit, owner in (
            (self.list_item_a, self.member_a),
            (own, self.member_a),
            (other, self.admin_a),
        ):
            unit.in_basket = True
            unit.put_in_basket_by = owner
            unit.save()
        bought.date_bought = timezone.now()
        bought.quantity_bought = 1
        bought.buyer = self.admin_a
        bought.save()

        response, row_html = self.rendered_row()
        row = response.context['shopping_list'][0]

        self.assertEqual((row.units_to_buy, row.unassigned_count,
                          row.basket_count, row.my_basket_count,
                          row.bought_count), (3, 0, 3, 2, 1))
        summary = row_html.split('<template class="item-details-template">', 1)[0]
        self.assertIn('basket-primary--complete', summary)
        self.assertIn('basket-status-icon--basket', summary)
        self.assertIn('aria-label="All required units are covered, and at least one unit is still in a basket."', summary)
        self.assertIn('class="btn btn-success basket-primary', row_html)
        self.assertIn('data-basket-action="remove_from_basket"', row_html)

    def test_all_basketed_units_show_basket_and_primary_action(self):
        units = [self.list_item_a] + add_test_units(self.list_item_a, 3)
        for unit in units:
            unit.in_basket = True
            unit.put_in_basket_by = self.member_a
            unit.save()

        row_html = self.client.get(
            self.url_a('shopping_list'), {'rows_only': '1'},
        ).json()['rows_html']

        self.assertIn('basket-primary--complete', row_html)
        self.assertIn('aria-label="All required units are covered, and at least one unit is still in a basket."', row_html)
        self.assertIn('basket-primary', row_html)

    def test_cancelled_only_row_shows_cancelled_and_zero_on_list(self):
        self.list_item_a.cancelled = True
        self.list_item_a.save()

        response, row_html = self.rendered_row()
        row = response.context['shopping_list'][0]

        self.assertEqual(row.on_list_count, 0)
        self.assertTrue(row.all_cancelled)
        summary = row_html.split('<template class="item-details-template">', 1)[0]
        self.assertNotIn('data-basket-action="add_to_basket"', summary)
        self.assertNotIn('quantity-ring', summary)
        self.assertIn('cancelled-list-item', row_html)

    def test_returning_basket_unit_refreshes_full_green_to_pale(self):
        self.client.post(self.url_a('shopping_list'), {
            'action': 'add_to_basket', 'item_id': self.list_item_a.pk,
        })
        covered = self.client.get(
            self.url_a('shopping_list'), {'rows_only': '1'},
        ).json()['rows_html']
        self.assertIn('basket-primary--complete', covered)
        self.assertIn('basket-status-icon--basket', covered)

        self.client.post(self.url_a('shopping_list'), {
            'action': 'remove_from_basket', 'item_id': self.list_item_a.pk,
        })
        refreshed = self.client.get(
            self.url_a('shopping_list'), {'rows_only': '1'},
        ).json()['rows_html']
        self.assertIn('basket-primary--none', refreshed)
        self.assertNotIn('basket-status-icon', refreshed)
        self.assertIn('basket-primary', refreshed)

    def test_returning_basket_unit_refreshes_full_green_to_partial(self):
        basket_unit, bought_unit = [self.list_item_a] + add_test_units(
            self.list_item_a, 1,
        )
        basket_unit.in_basket = True
        basket_unit.put_in_basket_by = self.member_a
        basket_unit.save()
        bought_unit.date_bought = timezone.now()
        bought_unit.quantity_bought = 1
        bought_unit.buyer = self.member_a
        bought_unit.save()

        covered = self.client.get(
            self.url_a('shopping_list'), {'rows_only': '1'},
        ).json()['rows_html']
        self.assertIn('basket-primary--complete', covered)

        self.client.post(self.url_a('shopping_list'), {
            'action': 'remove_from_basket', 'item_id': basket_unit.pk,
        })
        refreshed = self.client.get(
            self.url_a('shopping_list'), {'rows_only': '1'},
        ).json()['rows_html']

        self.assertIn('basket-primary--partial', refreshed)
        self.assertNotIn('basket-status-icon', refreshed)
        self.assertIn('basket-primary', refreshed)

    def test_basket_checkout_button_keeps_success_style(self):
        response = self.client.get(self.url_a('shopping_list'))
        checkout_button = response.content.decode().split(
            'id="buy-my-basket-btn"', 1,
        )[1].split('>', 1)[0]

        self.assertIn('class="btn btn-success"', checkout_button)

    def test_fully_bought_then_increased_quantity_returns_to_buyable_state(self):
        units = [self.list_item_a] + add_test_units(self.list_item_a, 3)
        for unit in units:
            unit.date_bought = timezone.now()
            unit.quantity_bought = 1
            unit.buyer = self.member_a
            unit.save()

        _response, bought_row = self.rendered_row()
        self.assertIn('basket-primary--complete', bought_row)
        self.assertIn('aria-label="All required units have been bought."', bought_row)
        self.assertIn('title="Purchase complete. Add another to list?"', bought_row)
        self.assertNotIn('to buy', bought_row)
        self.assertIn('basket-primary', bought_row)
        self.assertIn('disabled', UnitControlTests.controls(self)['add_to_basket'])

        self.client.post(self.url_a('shopping_list'), {
            'item_id': self.list_item_a.pk, 'action': 'add_unit',
        })

        response, active_row = self.rendered_row()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['shopping_list'][0].unit_count, 5)
        self.assertIn('basket-primary--partial', active_row)
        self.assertIn('aria-label="Add one to basket"', active_row)
        self.assertNotIn('disabled', UnitControlTests.controls(self)['add_to_basket'])


class UnitWebSocketTests(TwoFamilyFixtureMixin, TransactionTestCase):
    @override_settings(CHANNEL_LAYERS={
        "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"},
    })
    async def test_four_controls_broadcast_and_refresh_grouped_quantities(self):
        communicator = WebsocketCommunicator(ShoppingConsumer.as_asgi(), ws_path(self.family_a))
        communicator.scope['user'] = self.member_a
        communicator.scope['url_route'] = {'kwargs': {'family_slug': self.family_a.slug}}
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        await sync_to_async(self.client.force_login)(self.member_a)
        try:
            expected = [
                ('add_unit', ['list_item_added', 'product_list_status'], 1, False),
                ('add_to_basket', ['list_item_update', 'product_list_status'], 1, True),
                ('remove_from_basket', ['list_item_update', 'product_list_status'], 1, False),
                ('remove_unit', ['list_item_update', 'product_list_status'], 1, False),
            ]
            for action, types, groups, has_basket in expected:
                await sync_to_async(self.client.post)(self.url_a('shopping_list'), {
                    'item_id': self.list_item_a.pk, 'action': action,
                })
                events = [await communicator.receive_json_from() for _ in types]
                self.assertEqual([event['type'] for event in events], types)
                response = await sync_to_async(self.client.get)(self.url_a('shopping_list'), {'rows_only': '1'})
                self.assertEqual(response.json()['rows_html'].count('<li '), groups) # noqa
                self.assertEqual(response.json()['has_basket_items'], has_basket)
            remaining = await sync_to_async(ListItem.objects.get)(family=self.family_a, cancelled=False)
            await sync_to_async(self.client.post)(self.url_a('shopping_list'), {
                'item_id': remaining.pk, 'action': 'cancel_final_unit',
            })
            event = await communicator.receive_json_from()
            self.assertEqual(event['type'], 'list_item_update')
            self.assertTrue(event['cancelled'])
            status = await communicator.receive_json_from()
            self.assertEqual(status['type'], 'product_list_status')
            self.assertEqual(status['list_required_quantity'], 0)
            completion = await communicator.receive_json_from()
            self.assertEqual(completion['type'], 'shopping_list_complete')
            response = await sync_to_async(self.client.get)(self.url_a('shopping_list'), {'rows_only': '1'})
            self.assertIn('data-state="cancelled"', response.json()['rows_html'])
            self.assertTrue(response.json()['show_completion_suggestion'])
        finally:
            await communicator.disconnect()

    @override_settings(CHANNEL_LAYERS={
        "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"},
    })
    async def test_unit_events_refresh_persisted_grouped_quantities(self):
        second = await sync_to_async(ListItem.objects.create)(
            product=self.product_a, family=self.family_a, creator=self.admin_a,
            request_key=self.list_item_a.request_key,
        )
        communicator = WebsocketCommunicator(ShoppingConsumer.as_asgi(), ws_path(self.family_a))
        communicator.scope['user'] = self.member_a
        communicator.scope['url_route'] = {'kwargs': {'family_slug': self.family_a.slug}}
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        await sync_to_async(self.client.force_login)(self.member_a)
        try:
            for item, action, expected in [
                (self.list_item_a, 'add_to_basket', 1),
                (second, 'add_to_basket', 1),
                (self.list_item_a, 'remove_from_basket', 1),
                (self.list_item_a, 'cancel', 1),
                (self.list_item_a, 'uncancel', 1),
            ]:
                await sync_to_async(self.client.post)(self.url_a('shopping_list'), {
                    'item_id': item.pk, 'action': action,
                })
                event = await communicator.receive_json_from()
                self.assertEqual(event['type'], 'list_item_update')
                if action in ('add_to_basket', 'remove_from_basket', 'cancel', 'uncancel'):
                    status = await communicator.receive_json_from()
                    self.assertEqual(status['type'], 'product_list_status')
                response = await sync_to_async(self.client.get)(self.url_a('shopping_list'), {
                    'rows_only': '1',
                })
                self.assertEqual(response.json()['rows_html'].count('<li '), expected) # noqa
            # Forged WebSocket mutations remain ignored.
            await communicator.send_json_to({'list_item_id': second.pk, 'action': 'remove_from_basket'})
            self.assertTrue(await communicator.receive_nothing(timeout=0.2))
            await sync_to_async(second.refresh_from_db)()
            self.assertTrue(second.in_basket)
        finally:
            await communicator.disconnect()

    async def test_members_refresh_one_row_after_basket_and_purchase_events(self):
        await sync_to_async(add_test_units)(self.list_item_a, 2)
        communicators = []
        try:
            for user in (self.member_a, self.admin_a):
                communicator = WebsocketCommunicator(ShoppingConsumer.as_asgi(), ws_path(self.family_a))
                communicator.scope['user'] = user
                communicator.scope['url_route'] = {'kwargs': {'family_slug': self.family_a.slug}}
                connected, _ = await communicator.connect()
                self.assertTrue(connected)
                communicators.append((user, communicator))
            for user, action, event_count, quantities in [
                (self.member_a, 'add_to_basket', 2, (2, 1, 0)),
                (self.admin_a, 'add_to_basket', 2, (1, 2, 0)),
                (self.admin_a, 'buy_basket', 3, (1, 1, 1)),
            ]:
                await sync_to_async(self.client.force_login)(user)
                await sync_to_async(self.client.post)(self.url_a('shopping_list'), {
                    'item_id': self.list_item_a.pk, 'action': action,
                })
                for viewer, communicator in communicators:
                    events = [await communicator.receive_json_from() for _ in range(event_count)]
                    self.assertIn('list_item_update', [event['type'] for event in events])
                    await sync_to_async(self.client.force_login)(viewer)
                    response = await sync_to_async(self.client.get)(
                        self.url_a('shopping_list'), {'rows_only': '1'},
                    )
                    html = response.json()['rows_html']
                    self.assertEqual(html.count('<li '), 1)
                    for selector, count in zip(('unassigned', 'basket', 'bought'), quantities):
                        self.assertIn(f'class="unit-{selector}-quantity">{count}</span>', html)
                    if action == 'buy_basket':
                        self.assertIn('In basket: member_a: 1', html)
                        self.assertIn('Bought by admin_a: 1', html)
        finally:
            for _, communicator in communicators:
                await communicator.disconnect()


class ExtraBasketUnitTests(TwoFamilyTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.member_a)
        self.url = self.url_a('shopping_list')

    def action(self, item, action):
        return self.client.post(self.url, {'item_id': item.pk, 'action': action})

    def test_details_progress_counts_follow_confirmed_units_and_purchases(self):
        add_test_units(self.list_item_a, 2)

        def counts():
            row = self.client.get(self.url).context['shopping_list'][0]
            return (row.required_quantity, row.outstanding_quantity,
                    row.progress_basket_count, row.progress_bought_count)

        self.assertEqual(counts(), (3, 3, 0, 0))
        for expected in ((3, 2, 1, 0), (3, 1, 2, 0), (3, 0, 3, 0)):
            self.action(self.list_item_a, 'add_to_basket')
            self.assertEqual(counts(), expected)
        self.action(self.list_item_a, 'confirm_extra_to_basket')
        self.assertEqual(counts(), (4, 0, 4, 0))
        added = ListItem.objects.filter(product=self.product_a).latest('pk')
        self.assertFalse(added.is_extra)
        self.action(added, 'remove_from_basket')
        self.assertEqual(counts(), (4, 1, 3, 0))
        self.client.post(self.url, {'action': 'buy_basket'})
        self.assertEqual(counts(), (4, 1, 0, 3))
        self.action(self.list_item_a, 'add_to_basket')
        self.client.post(self.url, {'action': 'buy_basket'})
        self.assertEqual(counts(), (4, 0, 0, 4))

    def test_row_tooltips_follow_live_progress_in_all_languages(self):
        from .templatetags.i18n_json import _load_catalog

        class RowButtons(HTMLParser):
            def __init__(self):
                super().__init__()
                self.buttons = {}

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == 'button' and attrs.get('data-basket-action') == 'add_to_basket':
                    self.buttons['disabled'] = 'disabled' in attrs
                    if not self.buttons['disabled']:
                        self.buttons['basket'] = attrs['title']
                if tag == 'span' and 'basket-status-tooltip' in attrs.get('class', ''):
                    self.buttons['basket'] = attrs['title']
                    self.buttons['wrapper'] = (
                        attrs.get('tabindex'), attrs.get('role'),
                        attrs.get('aria-disabled'), attrs.get('aria-label'),
                    )
                if tag == 'button' and 'data-item-details' in attrs:
                    self.buttons['adjust'] = attrs['title']

        add_test_units(self.list_item_a, 2)

        def check(basket_key, adjust_key, count, english):
            for language in ('en', 'de', 'es'):
                catalog = _load_catalog(language)
                expected = {
                    'basket': (
                        catalog['shopping_list.row_tooltip.' + basket_key].format(count=count)
                        if basket_key else None
                    ),
                    'adjust': catalog['shopping_list.row_tooltip.' + adjust_key],
                    'disabled': count == 0,
                }
                if count == 0:
                    expected['wrapper'] = ('0', 'button', 'true', expected['basket'])
                if language == 'en':
                    self.assertEqual(expected, english)
                page = self.client.get(self.url, HTTP_ACCEPT_LANGUAGE=language)
                rows = self.client.get(
                    self.url, {'rows_only': '1'}, HTTP_ACCEPT_LANGUAGE=language,
                ).json()['rows_html']
                self.assertIn(rows, page.content.decode())
                parser = RowButtons()
                parser.feed(rows.split('<template class="item-details-template">', 1)[0])
                self.assertEqual(parser.buttons, expected)

        check('basket_many', 'adjust_outstanding', 3, {
            'basket': '3 items outstanding; add 1 to basket.',
            'adjust': 'Adjust quantity on list',
            'disabled': False,
        })
        self.action(self.list_item_a, 'add_to_basket')
        self.action(self.list_item_a, 'add_to_basket')
        check('basket_one', 'adjust_outstanding', 1, {
            'basket': '1 item outstanding; add 1 to basket.',
            'adjust': 'Adjust quantity on list',
            'disabled': False,
        })
        self.action(self.list_item_a, 'add_to_basket')
        check('basket_covered', 'adjust_covered', 0, {
            'basket': 'All items collected',
            'adjust': 'All bought or in a basket. Add another to list?',
            'disabled': True,
            'wrapper': ('0', 'button', 'true', 'All items collected'),
        })
        response = self.action(self.list_item_a, 'add_to_basket')
        self.assertEqual(response.status_code, 409)
        self.assertTrue(response.json()['extra_confirmation_required'])
        self.client.post(self.url, {'action': 'buy_basket'})
        check('basket_bought', 'adjust_bought', 0, {
            'basket': 'All done',
            'adjust': 'Purchase complete. Add another to list?',
            'disabled': True,
            'wrapper': ('0', 'button', 'true', 'All done'),
        })
        self.action(self.list_item_a, 'add_unit')
        check('basket_one', 'adjust_outstanding', 1, {
            'basket': '1 item outstanding; add 1 to basket.',
            'adjust': 'Adjust quantity on list',
            'disabled': False,
        })

    def test_details_progress_counts_include_units_hidden_by_shop_filter(self):
        from .models import Shop

        other_shop = Shop.objects.create(
            family=self.family_a, creator=self.admin_a,
            shop_name='Other shop', type_of_shop=1,
        )
        hidden = add_test_units(self.list_item_a, 1)[0]
        hidden.preferred_shop = other_shop
        hidden.in_basket = True
        hidden.put_in_basket_by = self.admin_a
        hidden.save()
        page = self.client.get(self.url, {
            'filter_applied': '1', 'filter_shops': [self.shop_a.pk],
        })
        row = page.context['shopping_list'][0]
        self.assertEqual(row.basket_count, 0)
        self.assertEqual(
            (row.required_quantity, row.outstanding_quantity,
             row.progress_basket_count, row.progress_bought_count),
            (2, 1, 1, 0),
        )

    def test_modal_basket_indicator_tracks_baskets_and_covered_progress(self):
        from .templatetags.i18n_json import _load_catalog

        add_test_units(self.list_item_a, 1)

        def details(language='en'):
            page = self.client.get(self.url, HTTP_ACCEPT_LANGUAGE=language)
            rows = self.client.get(
                self.url, {'rows_only': '1'}, HTTP_ACCEPT_LANGUAGE=language,
            ).json()['rows_html']
            self.assertIn(rows, page.content.decode())
            return rows.split('<template class="item-details-template">', 1)[1]

        self.assertNotIn('modal-basket-status', details())
        self.action(self.list_item_a, 'add_to_basket')
        for language in ('en', 'de', 'es'):
            html = details(language)
            self.assertIn('modal-basket-status icon-tooltip', html)
            self.assertNotIn('modal-basket-status--full', html)
            self.assertIn(_load_catalog(language)['shopping_list.item_details.basket_one'].format(count=1), html)
            self.assertIn('role="img" tabindex="0"', html)
        self.client.post(self.url, {'action': 'buy_basket'})
        self.assertNotIn('modal-basket-status', details())
        self.action(self.list_item_a, 'add_to_basket')
        for language in ('en', 'de', 'es'):
            html = details(language)
            self.assertIn('modal-basket-status--full', html)
            self.assertIn(_load_catalog(language)['shopping_list.item_details.basket_one'].format(count=1), html)
        self.client.post(self.url, {'action': 'buy_basket'})
        self.assertNotIn('modal-basket-status', details())
        self.action(self.list_item_a, 'confirm_extra_to_basket')
        self.assertIn('modal-basket-status--full', details())
        added = ListItem.objects.filter(product=self.product_a).latest('pk')
        self.action(added, 'remove_from_basket')
        self.assertNotIn('modal-basket-status', details())

    def test_modal_basket_tooltip_counts_units_and_distinct_shoppers(self):
        from .templatetags.i18n_json import _load_catalog

        add_test_units(self.list_item_a, 2)

        def check(key, count, english):
            for language in ('en', 'de', 'es'):
                label = _load_catalog(language)[
                    'shopping_list.item_details.' + key
                ].format(count=count)
                if language == 'en':
                    self.assertEqual(label, english)
                page = self.client.get(self.url, HTTP_ACCEPT_LANGUAGE=language)
                rows = self.client.get(
                    self.url, {'rows_only': '1'}, HTTP_ACCEPT_LANGUAGE=language,
                ).json()['rows_html']
                self.assertIn(rows, page.content.decode())
                details = rows.split('<template class="item-details-template">', 1)[1]
                self.assertIn(f'title="{label}" aria-label="{label}"', details)

        self.action(self.list_item_a, 'add_to_basket')
        check('basket_one', 1, '1 unit is in a basket')
        self.action(self.list_item_a, 'add_to_basket')
        self.action(self.list_item_a, 'add_to_basket')
        check('basket_many_one_basket', 3, '3 units are in a basket')
        self.action(self.list_item_a, 'remove_from_basket')
        self.client.force_login(self.admin_a)
        self.action(self.list_item_a, 'add_to_basket')
        check('basket_many_baskets', 3, '3 units are in baskets')

    def test_modal_basket_indicator_includes_filtered_out_basket_units(self):
        from .models import Shop

        other_shop = Shop.objects.create(
            family=self.family_a, creator=self.admin_a,
            shop_name='Other shop', type_of_shop=1,
        )
        hidden = add_test_units(self.list_item_a, 1)[0]
        hidden.preferred_shop = other_shop
        hidden.in_basket = True
        hidden.put_in_basket_by = self.admin_a
        hidden.save()
        visible = add_test_units(self.list_item_a, 1)[0]
        visible.in_basket = True
        visible.put_in_basket_by = self.member_a
        visible.save()
        self.list_item_a.date_bought = timezone.now()
        self.list_item_a.quantity_bought = 1
        self.list_item_a.buyer = self.member_a
        self.list_item_a.save()
        page = self.client.get(self.url, {
            'filter_applied': '1', 'filter_shops': [self.shop_a.pk],
        })
        self.assertIn('modal-basket-status--full', page.content.decode())
        self.assertIn('title="2 units are in baskets"', page.content.decode())

    def test_details_table_renders_localized_counts_in_page_and_refresh(self):
        import re
        from html import escape
        from .templatetags.i18n_json import _load_catalog

        add_test_units(self.list_item_a, 1)

        def check_table(language, counts):
            page = self.client.get(self.url, HTTP_ACCEPT_LANGUAGE=language)
            rows = self.client.get(
                self.url, {'rows_only': '1'}, HTTP_ACCEPT_LANGUAGE=language,
            ).json()['rows_html']
            self.assertIn(rows, page.content.decode())
            catalog = _load_catalog(language)
            labels = [
                catalog['shopping_list.status.total'],
                catalog['shopping_list.item_details.outstanding'],
                catalog['shopping_list.status.in_one_basket' if counts[2] else 'shopping_list.status.in_basket'],
                catalog['shopping_list.status.bought'],
            ]
            table = rows.split('<table class="unit-breakdown">', 1)[1].split('</table>', 1)[0]
            cells = re.findall(
                r'<tr><th scope="row"[^>]*>([^<]+)</th><td><span class="[^"]+">(\d+)</span></td></tr>',
                table,
            )
            self.assertEqual(cells, list(zip(map(escape, labels), map(str, counts))))
            if not counts[3]:
                self.assertIn('data-basket-action="add_unit"', rows)
                self.assertIn('data-basket-action="remove_unit"', rows)
            return rows

        for language in ('en', 'de', 'es'):
            check_table(language, (2, 2, 0, 0))
        self.action(self.list_item_a, 'add_to_basket')
        self.action(self.list_item_a, 'add_to_basket')
        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 409)
        self.action(self.list_item_a, 'confirm_extra_to_basket')
        rows = check_table('en', (3, 0, 3, 0))
        self.assertIn('In basket: member_a: 3', rows)
        self.client.post(self.url, {'action': 'buy_basket'})
        rows = check_table('en', (3, 0, 0, 3))
        self.assertIn('Bought by member_a: 3', rows)

    def test_basket_heading_matches_shoppers_on_both_pages(self):
        import re
        from .templatetags.i18n_json import _load_catalog

        add_test_units(self.list_item_a, 2)
        self.client.post(self.url_a('add_to_shopping_list'), {
            'selected-products': [self.product_a.pk],
        })

        def check(key):
            for language in ('en', 'de', 'es'):
                label = _load_catalog(language)['shopping_list.status.' + key]
                shopping = self.client.get(
                    self.url, {'rows_only': '1'}, HTTP_ACCEPT_LANGUAGE=language,
                ).json()['rows_html']
                products = self.client.get(
                    self.url_a('product_list'), HTTP_ACCEPT_LANGUAGE=language,
                ).content.decode()
                for html in (shopping, products):
                    heading = re.search(r'class="unit-basket-heading"[^>]*>([^<]+)</th>', html)
                    self.assertIsNotNone(heading)
                    self.assertEqual(heading.group(1), label)

        check('in_basket')
        for _ in range(3):
            self.action(self.list_item_a, 'add_to_basket')
        check('in_one_basket')
        unit = ListItem.objects.filter(product=self.product_a, in_basket=True).last()
        unit.put_in_basket_by = self.admin_a
        unit.save()
        check('in_basket')

    def test_confirmed_extra_increases_required_quantity(self):
        add_test_units(self.list_item_a, 2)
        for _ in range(3):
            self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 302)
        response = self.action(self.list_item_a, 'add_to_basket')
        self.assertEqual(response.status_code, 409)
        self.assertTrue(response.json()['extra_confirmation_required'])
        self.assertEqual(response.json()['required'], 3)
        units = ListItem.objects.filter(product=self.product_a)
        self.assertEqual(units.count(), 3)
        self.assertEqual(units.filter(in_basket=True).count(), 3)

        self.assertEqual(
            self.action(self.list_item_a, 'confirm_extra_to_basket').status_code, 302,
        )
        added = units.latest('pk')
        self.assertFalse(units.filter(is_extra=True).exists())
        self.assertTrue(added.in_basket)
        self.assertEqual(added.put_in_basket_by, self.member_a)
        row = self.client.get(self.url).context['shopping_list'][0]
        self.assertEqual((row.on_list_count, row.required_quantity), (4, 4))
        self.assertEqual(row.progress_state, 'complete')

        self.assertEqual(self.action(added, 'remove_from_basket').status_code, 302)
        row = self.client.get(self.url).context['shopping_list'][0]
        self.assertEqual(
            (row.required_quantity, row.covered_quantity, row.outstanding_quantity),
            (4, 3, 1),
        )
        self.assertNotEqual(row.progress_state, 'complete')
        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 302)
        self.assertEqual(units.count(), 4)
        added.refresh_from_db()
        self.assertTrue(added.in_basket)

    def test_historical_extra_is_required_and_can_be_basketed_again(self):
        self.action(self.list_item_a, 'add_to_basket')
        extra = add_test_units(self.list_item_a, 1)[0]
        extra.is_extra = True
        extra.in_basket = True
        extra.put_in_basket_by = self.member_a
        extra.save()
        row = self.client.get(self.url).context['shopping_list'][0]
        self.assertEqual((row.on_list_count, row.required_quantity), (2, 2))

        self.action(extra, 'remove_from_basket')
        row = self.client.get(self.url).context['shopping_list'][0]
        self.assertEqual((row.required_quantity, row.outstanding_quantity), (2, 1))
        self.assertEqual(row.progress_state, 'partial')

        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 302)
        extra.refresh_from_db()
        self.assertTrue(extra.is_extra)
        self.assertTrue(extra.in_basket)
        self.assertEqual(ListItem.objects.filter(product=self.product_a).count(), 2)

    def test_mixed_cancelled_and_extra_counts_match_products_and_basket_confirmation(self):
        from html import escape
        from .templatetags.i18n_json import _load_catalog

        units = [self.list_item_a] + add_test_units(self.list_item_a, 5)
        for unit in units[:2]:
            unit.date_bought = timezone.now()
            unit.quantity_bought = 1
            unit.save()
        for unit in units[2:5]:
            unit.in_basket = True
            unit.put_in_basket_by = self.member_a
            unit.save()
        units[4].is_extra = True
        units[4].save()
        units[5].cancelled = True
        units[5].save()

        row = self.client.get(self.url).context['shopping_list'][0]
        product = next(p for p in self.client.get(
            self.url_a('product_list'),
        ).context['product_list'] if p.pk == self.product_a.pk)
        self.assertEqual(
            (row.required_quantity, row.outstanding_quantity,
             row.progress_basket_count, row.progress_bought_count),
            (5, 0, 3, 2),
        )
        self.assertEqual(
            (product.list_total_quantity, product.list_unbasketed_quantity,
             product.list_basket_quantity, product.list_bought_quantity),
            (5, 0, 3, 2),
        )
        self.client.post(self.url_a('add_to_shopping_list'), {
            'selected-products': [self.product_a.pk],
        })
        for language in ('en', 'de', 'es'):
            catalog = _load_catalog(language)
            products_html = self.client.get(
                self.url_a('product_list'), HTTP_ACCEPT_LANGUAGE=language,
            ).content.decode()
            details = self.client.get(
                self.url, {'rows_only': '1'}, HTTP_ACCEPT_LANGUAGE=language,
            ).json()['rows_html'].split('<template class="item-details-template">', 1)[1]
            for key in ('shopping_list.status.total', 'shopping_list.item_details.outstanding',
                        'shopping_list.status.in_one_basket', 'shopping_list.status.bought'):
                label = escape(catalog[key])
                self.assertIn(label, products_html)
                self.assertIn(label, details)
            self.assertNotIn(escape(catalog['shopping_list.cancelled_heading']) + ':', details)
            self.assertNotIn('Cancelled by', details)
        conflicts = self.client.get(self.url_a('product_list')).context['duplicate_conflicts']
        self.assertEqual(conflicts[0]['on_list_quantity'], 5)
        response = self.action(units[2], 'add_to_basket')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['required'], 5)
        self.assertEqual(self.action(units[2], 'confirm_extra_to_basket').status_code, 302)
        self.assertEqual(
            self.client.get(self.url).context['shopping_list'][0].required_quantity, 6,
        )
        self.assertEqual(ListItem.objects.filter(product=self.product_a).count(), 7)
        units[4].refresh_from_db()
        self.assertTrue(units[4].is_extra)
        self.client.post(self.url_a('resolve_shopping_list_duplicate'), {
            'product_id': self.product_a.pk, 'choice': 'increase_quantity',
        })
        self.assertEqual(
            self.client.get(self.url).context['shopping_list'][0].required_quantity, 7,
        )
        self.assertEqual(self.action(units[2], 'add_unit').status_code, 200)
        self.assertEqual(
            self.client.get(self.url).context['shopping_list'][0].required_quantity, 8,
        )

    def test_bought_anchor_can_add_an_extra_and_recalculate_progress(self):
        self.action(self.list_item_a, 'add_to_basket')
        self.client.post(self.url, {'action': 'buy_basket'})
        response = self.action(self.list_item_a, 'add_to_basket')
        self.assertTrue(response.json()['extra_confirmation_required'])
        self.assertEqual(
            self.action(self.list_item_a, 'confirm_extra_to_basket').status_code, 302,
        )
        row = self.client.get(self.url).context['shopping_list'][0]
        self.assertEqual((row.required_quantity, row.covered_quantity), (2, 2))
        self.assertEqual(row.progress_basket_count, 1)
        self.client.post(self.url, {'action': 'buy_basket'})
        row = self.client.get(self.url).context['shopping_list'][0]
        self.assertEqual(row.required_quantity, 2)
        self.assertTrue(row.bought_only)
        self.assertEqual(row.progress_basket_count, 0)

    def test_confirmed_request_uses_newly_outstanding_unit(self):
        self.action(self.list_item_a, 'add_to_basket')
        self.assertEqual(self.action(self.list_item_a, 'add_to_basket').status_code, 409)
        self.action(self.list_item_a, 'remove_from_basket')
        self.assertEqual(
            self.action(self.list_item_a, 'confirm_extra_to_basket').status_code, 302,
        )
        self.assertEqual(ListItem.objects.filter(product=self.product_a).count(), 1)

    def test_historical_bought_and_cancelled_unit_is_excluded(self):
        self.list_item_a.date_bought = timezone.now()
        self.list_item_a.quantity_bought = 1
        self.list_item_a.cancelled = True
        self.list_item_a.save()
        page = self.client.get(self.url)
        row = page.context['shopping_list'][0]
        self.assertEqual((row.required_quantity, row.covered_quantity), (0, 0))
        self.assertEqual(page.context['bought_unit_count'], 0)
        self.assertEqual(row.bought_count, 0)
        self.assertNotIn('Bought by', page.content.decode())

    def test_basket_action_available_if_only_extra_remains(self):
        extra = add_test_units(self.list_item_a, 1)[0]
        extra.is_extra = True
        extra.save()
        self.list_item_a.cancelled = True
        self.list_item_a.save()
        page = self.client.get(self.url)
        row = page.context['shopping_list'][0]
        self.assertEqual(row.required_quantity, 1)
        self.assertIsNotNone(row.put_in_basket_id)
        self.assertEqual(self.action(extra, 'add_to_basket').status_code, 302)

    def test_page_and_live_rows_follow_progress_and_preserve_required_count(self):
        from .templatetags.i18n_json import _load_catalog

        add_test_units(self.list_item_a, 2)

        def row_html(language='en', quantity=3, icon='arrow'):
            page = self.client.get(self.url, HTTP_ACCEPT_LANGUAGE=language)
            refresh = self.client.get(
                self.url, {'rows_only': '1'}, HTTP_ACCEPT_LANGUAGE=language,
            ).json()['rows_html']
            self.assertIn(refresh, page.content.decode())
            self.assertIn(f'Product A</a> x {quantity}', refresh)
            self.assertNotIn('quantity-ring', refresh)
            self.assertIn('data-basket-action="add_to_basket"', refresh)
            basket_button = refresh.split('data-basket-action="add_to_basket"', 1)[1].split('</button>', 1)[0]
            adjust_button = refresh.split('data-item-details', 1)[1].split('</button>', 1)[0]
            for name, marker in (
                ('arrow', 'basket-action-arrow'),
                ('basket', 'basket-status-icon--basket'),
                ('check', 'fa-check'),
            ):
                if name == icon:
                    self.assertIn(marker, basket_button)
                else:
                    self.assertNotIn(marker, basket_button)
            expected_icon = (
                'quantity-adjust.svg' if icon == 'arrow'
                else 'quantity-adjust-plus-only.svg'
            )
            self.assertIn(f'shopping_list/icons/{expected_icon}', adjust_button)
            self.assertIn('width="32" height="32" alt="" aria-hidden="true"', adjust_button)
            self.assertNotIn('basket-status-icon', adjust_button)
            self.assertNotIn('fa-check', adjust_button)
            return refresh.split('<template class="item-details-template">', 1)[0]

        self.assertIn('basket-primary--none', row_html())
        self.action(self.list_item_a, 'add_to_basket')
        self.assertIn('basket-primary--partial', row_html())
        self.client.force_login(self.admin_a)
        self.action(self.list_item_a, 'add_to_basket')
        self.action(self.list_item_a, 'add_to_basket')
        for language in ('en', 'de', 'es'):
            summary = row_html(language, icon='basket')
            self.assertIn('basket-primary--complete', summary)
            self.assertIn('basket-status-icon--basket', summary)
            self.assertIn(
                _load_catalog(language)['shopping_list.status.covered_in_basket'],
                summary,
            )
        self.assertTrue(self.action(self.list_item_a, 'add_to_basket').json()[
            'extra_confirmation_required'
        ])
        self.action(self.list_item_a, 'confirm_extra_to_basket')
        summary = row_html(quantity=4, icon='basket')
        self.assertIn('basket-primary--complete', summary)
        self.assertIn('basket-status-icon--basket', summary)
        added = ListItem.objects.filter(product=self.product_a).latest('pk')
        self.action(added, 'remove_from_basket')
        self.assertIn('basket-primary--partial', row_html(quantity=4))
        self.action(self.list_item_a, 'add_to_basket')
        self.assertIn('basket-primary--complete', row_html(quantity=4, icon='basket'))

        self.client.post(self.url, {'action': 'buy_basket'})
        self.client.force_login(self.member_a)
        self.client.post(self.url, {'action': 'buy_basket'})
        summary = row_html(quantity=4, icon='check')
        self.assertIn('fa-check', summary)
        self.assertNotIn('basket-status-icon--basket', summary)
        self.action(self.list_item_a, 'confirm_extra_to_basket')
        self.assertIn('basket-status-icon--basket', row_html(quantity=5, icon='basket'))
        self.client.post(self.url, {'action': 'buy_basket'})
        self.assertIn('fa-check', row_html(quantity=5, icon='check'))


class UnitConcurrencyTests(TwoFamilyFixtureMixin, TransactionTestCase):
    @skipUnlessDBFeature('has_select_for_update')
    def test_confirmed_removal_racing_basket_assignment_preserves_winner(self):
        barrier = Barrier(2)
        clients = [Client(), Client()]
        clients[0].force_login(self.admin_a)
        clients[1].force_login(self.member_a)

        def operate(index):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return clients[index].post(self.url_a('shopping_list'), {
                    'item_id': self.list_item_a.pk,
                    'action': ('cancel_final_unit', 'add_to_basket')[index],
                }).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            removed, assigned = list(pool.map(operate, [0, 1]))
        self.assertIn((removed, assigned), [(200, 400), (403, 302)])
        unit = ListItem.objects.get(pk=self.list_item_a.pk)
        if assigned == 302:
            self.assertTrue(unit.in_basket)
            self.assertEqual(unit.put_in_basket_by, self.member_a)
            self.assertFalse(unit.cancelled)
        else:
            self.assertTrue(unit.cancelled)
            self.assertFalse(unit.in_basket)

    @skipUnlessDBFeature('has_select_for_update')
    def test_two_users_cannot_claim_the_same_unit(self):
        barrier = Barrier(2)
        clients = [Client(), Client()]
        clients[0].force_login(self.member_a)
        clients[1].force_login(self.admin_a)

        def claim(client):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return client.post(self.url_a('shopping_list'), {
                    'item_id': self.list_item_a.pk, 'action': 'add_to_basket',
                }).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, clients))
        self.assertCountEqual(results, [302, 409])
        self.list_item_a.refresh_from_db()
        self.assertTrue(self.list_item_a.in_basket)
        self.assertIn(self.list_item_a.put_in_basket_by_id, [self.member_a.pk, self.admin_a.pk])

    @skipUnlessDBFeature('has_select_for_update')
    def test_last_required_unit_cannot_create_an_unconfirmed_extra(self):
        barrier = Barrier(2)
        clients = [Client(), Client()]
        clients[0].force_login(self.member_a)
        clients[1].force_login(self.admin_a)

        def claim(client):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                response = client.post(self.url_a('shopping_list'), {
                    'item_id': self.list_item_a.pk, 'action': 'add_to_basket',
                })
                return response.status_code, (
                    response.json().get('extra_confirmation_required')
                    if response.status_code == 409 else None
                )
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, clients))
        self.assertCountEqual(results, [(302, None), (409, True)])
        self.assertEqual(ListItem.objects.filter(product=self.product_a).count(), 1)

    @skipUnlessDBFeature('has_select_for_update')
    def test_claim_racing_close_cannot_mutate_carried_forward_unit(self):
        barrier = Barrier(2)
        clients = [Client(), Client()]
        clients[0].force_login(self.member_a)
        clients[1].force_login(self.admin_a)
        old_list = self.list_item_a.shopping_list

        def operate(index):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                if index == 0:
                    return clients[index].post(self.url_a('shopping_list'), {
                        'item_id': self.list_item_a.pk, 'action': 'add_to_basket',
                    }).status_code
                return clients[index].post(self.url_a('close_shopping_list'), {
                    'shopping_list_id': old_list.pk, 'carry_forward_unpurchased': 'on',
                }).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            claim_status, close_status = list(pool.map(operate, [0, 1]))
        self.assertIn(claim_status, [302, 400])
        self.assertEqual(close_status, 302)
        old_list.refresh_from_db()
        self.assertEqual(old_list.status, ShoppingList.Status.CLOSED)
        new_unit = ListItem.objects.get(family=self.family_a, current=True)
        self.assertFalse(new_unit.in_basket)
        self.assertEqual(new_unit.request_key, self.list_item_a.request_key)


class UnitMigrationTests(TransactionTestCase):
    before = [('shopping_list', '0046_listitem_restored_by')]
    after = [('shopping_list', '0047_individual_units')]

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        self.apps = executor.loader.project_state(self.before).apps
        self.Item = self.apps.get_model('shopping_list', 'ListItem')

    def tearDown(self):
        MigrationExecutor(connection).migrate(self.after)
        # Restores the schema fully, including any migrations added after
        # 0047 (e.g. 0048's AutomaticAdultGroupMembership removal) - this
        # class only ever exercises 0046/0047 directly, but leaving a
        # later migration's reversal undone here would strand an orphaned
        # table that Django's per-test flush no longer knows about.
        call_command('migrate', 'shopping_list', verbosity=0)
        super().tearDown()

    def legacy_item(self, **overrides):
        Family = self.apps.get_model('shopping_list', 'Family')
        Product = self.apps.get_model('shopping_list', 'Product')
        ShoppingList = self.apps.get_model('shopping_list', 'ShoppingList')
        User = self.apps.get_model('auth', 'User')
        family, _ = Family.objects.get_or_create(
            slug='migration', defaults={'name': 'Migration'},
        )
        user, _ = User.objects.get_or_create(username='migration-owner')
        product, _ = Product.objects.get_or_create(
            family=family, slug='milk', defaults={'product_name': 'Milk'},
        )
        shopping_list, _ = ShoppingList.objects.get_or_create(family=family)
        values = dict(
            family=family, product=product, shopping_list=shopping_list,
            creator_id=user.pk, quantity_required=3, quantity_bought=0,
            creator_notes='request notes', shopper_notes='shopper notes',
            in_basket=True, put_in_basket_by_id=user.pk,
            time_put_in_basket=timezone.now(), slug='milk-original',
        )
        values.update(overrides)
        return self.Item.objects.create(**values)

    def snapshot(self):
        return list(self.Item.objects.order_by('pk').values())

    def assert_failed_migration_restored_before_state(self, snapshot):
        self.assertEqual(self.snapshot(), snapshot)
        columns = {
            column.name for column in connection.introspection.get_table_description(
                connection.cursor(), self.Item._meta.db_table,
            )
        }
        self.assertNotIn('request_key', columns)
        self.assertNotIn(self.after[0], MigrationRecorder(connection).applied_migrations())
        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(cursor, self.Item._meta.db_table)
        self.assertNotIn('list_item_is_one_unit', constraints)
        self.assertNotIn('list_item_bought_at_most_one', constraints)

    def assert_units_preserve(self, original, units):
        self.assertEqual(len(units), original.quantity_required)
        self.assertEqual(len({unit.request_key for unit in units}), 1)
        self.assertIsNotNone(units[0].request_key)
        preserved = [
            field.attname for field in self.Item._meta.concrete_fields
            if field.name not in ('id', 'slug', 'quantity_required', 'quantity_bought')
        ]
        for unit in units:
            self.assertEqual(unit.quantity_required, 1)
            self.assertEqual(unit.quantity_bought, 1 if original.date_bought else 0)
            for field in preserved:
                self.assertEqual(getattr(unit, field), getattr(original, field), field)
        original_unit = next(unit for unit in units if unit.pk == original.pk)
        self.assertEqual(original_unit.slug, original.slug)
        self.assertEqual(len({unit.slug for unit in units}), len(units))

    def test_split_and_reverse_preserve_original_data_and_attribution(self):
        original = self.legacy_item()
        second = self.legacy_item(
            slug='second-request', quantity_required=2,
            in_basket=False, put_in_basket_by_id=None, time_put_in_basket=None,
            creator_notes='independent request',
        )
        snapshot = self.snapshot()
        executor = MigrationExecutor(connection)
        executor.migrate(self.after)
        Item = executor.loader.project_state(self.after).apps.get_model('shopping_list', 'ListItem')
        self.assertEqual(Item.objects.count(), 5)
        keys = []
        for source in (original, second):
            key = Item.objects.get(pk=source.pk).request_key
            keys.append(key)
            self.assert_units_preserve(source, list(Item.objects.filter(request_key=key)))
        self.assertNotEqual(*keys)
        MigrationExecutor(connection).migrate(self.before)
        self.assert_failed_migration_restored_before_state(snapshot)
        self.assertEqual(self.Item.objects.count(), 2)

    def test_bought_and_cancelled_history_is_preserved(self):
        original = self.legacy_item(
            date_bought=timezone.now(), quantity_bought=3,
            buyer_id=None, cancelled=True, date_cancelled=timezone.now(),
            in_basket=False, put_in_basket_by_id=None,
        )
        snapshot = self.snapshot()
        MigrationExecutor(connection).migrate(self.after)
        self.assert_units_preserve(original, list(ListItem.objects.all()))
        MigrationExecutor(connection).migrate(self.before)
        self.assert_failed_migration_restored_before_state(snapshot)

    def test_known_owner_buyer_canceller_and_restorer_survive(self):
        basket = self.legacy_item()
        User = self.apps.get_model('auth', 'User')
        buyer = User.objects.create(username='recorded-buyer')
        canceller = User.objects.create(username='recorded-canceller')
        restorer = User.objects.create(username='recorded-restorer')
        Shop = self.apps.get_model('shopping_list', 'Shop')
        shop = Shop.objects.create(
            family_id=basket.family_id, shop_name='Recorded shop', type_of_shop=1,
        )
        bought = self.legacy_item(
            slug='bought-history', date_bought=timezone.now(), quantity_bought=3,
            buyer_id=buyer.pk, cancelled=True, cancelled_by_id=canceller.pk,
            date_cancelled=timezone.now(), restored_by_id=restorer.pk,
            in_basket=False, put_in_basket_by_id=basket.creator_id,
            preferred_shop_id=shop.pk, shop_bought_id=shop.pk, current=False,
        )
        cancelled = self.legacy_item(
            slug='cancelled-request', cancelled=True, cancelled_by_id=canceller.pk,
            date_cancelled=timezone.now(), in_basket=False,
            put_in_basket_by_id=None, time_put_in_basket=None,
        )
        restored = self.legacy_item(
            slug='restored-request', restored_by_id=restorer.pk,
            in_basket=False, put_in_basket_by_id=None, time_put_in_basket=None,
        )
        snapshot = self.snapshot()
        MigrationExecutor(connection).migrate(self.after)
        for original in (basket, bought, cancelled, restored):
            key = ListItem.objects.get(pk=original.pk).request_key
            self.assert_units_preserve(original, list(ListItem.objects.filter(request_key=key)))
        MigrationExecutor(connection).migrate(self.before)
        self.assert_failed_migration_restored_before_state(snapshot)

    def test_reverse_refuses_to_merge_different_owners(self):
        original = self.legacy_item()
        MigrationExecutor(connection).migrate(self.after)
        other = self.apps.get_model('auth', 'User').objects.create(username='other-owner')
        clone = ListItem.objects.exclude(pk=original.pk).first()
        ListItem.objects.filter(pk=clone.pk).update(put_in_basket_by_id=other.pk)
        snapshot = list(ListItem.objects.order_by('pk').values())
        with self.assertRaisesRegex(RuntimeError, 'different states'):
            MigrationExecutor(connection).migrate(self.before)
        self.assertEqual(list(ListItem.objects.order_by('pk').values()), snapshot)
        self.assertIn(self.after[0], MigrationRecorder(connection).applied_migrations())

    def assert_preflight_rejects_without_conversion(self, overrides, error):
        self.legacy_item()
        invalid = self.legacy_item(slug='later-invalid-record', **overrides)
        snapshot = self.snapshot()
        writes = []

        def observe(execute, sql, params, many, context):
            statement = sql.lstrip().upper()
            if (statement.startswith(('INSERT INTO', 'UPDATE', 'DELETE FROM'))
                    and '"SHOPPING_LIST_LISTITEM"' in statement):
                writes.append(sql)
            return execute(sql, params, many, context)

        try:
            with connection.execute_wrapper(observe):
                with self.assertRaisesRegex(RuntimeError, f'ListItem {invalid.pk}.*{error}'):
                    MigrationExecutor(connection).migrate(self.after)
            self.assertEqual(writes, [], 'Preflight must finish before any unit data changes')
            self.assert_failed_migration_restored_before_state(snapshot)
        finally:
            # Repair only the deliberately invalid test fixture, after
            # asserting that the failed migration left it unchanged.
            self.Item.objects.filter(pk=invalid.pk).update(
                quantity_bought=0, cancelled=False, in_basket=True,
                put_in_basket_by_id=invalid.creator_id,
            )

    def test_ambiguous_quantity_fails_before_data_conversion(self):
        self.assert_preflight_rejects_without_conversion(
            {'quantity_bought': 1}, 'ambiguous quantities',
        )

    def test_cancelled_basket_is_rejected_before_any_conversion(self):
        self.assert_preflight_rejects_without_conversion(
            {'cancelled': True},
            'both cancelled and in a basket.*Reconcile.*migration 0047',
        )

    def test_owner_without_basket_is_rejected_before_any_conversion(self):
        self.assert_preflight_rejects_without_conversion(
            {'in_basket': False},
            'basket owner while in_basket=False.*Reconcile.*migration 0047',
        )

    @skipUnlessDBFeature('can_rollback_ddl')
    def test_late_failure_automatically_rolls_back_entire_migration(self):
        first = self.legacy_item()
        self.legacy_item(slug='second-valid-request', quantity_required=2)
        snapshot = self.snapshot()
        original_create = QuerySet.create
        converted = []

        def fail_after_conversion(queryset, **kwargs):
            result = original_create(queryset, **kwargs)
            if (queryset.model._meta.label_lower == 'shopping_list.listitem'
                    and kwargs.get('request_key') is not None):
                converted.append(result.pk)
                if len(converted) == 3:
                    # First request is fully split and the second has
                    # begun. Prove changes exist inside the transaction.
                    saved = queryset.get(pk=first.pk)
                    self.assertEqual(saved.quantity_required, 1)
                    self.assertIsNotNone(saved.request_key)
                    self.assertEqual(queryset.count(), 5)
                    raise RuntimeError('Injected failure after unit insertion')
            return result

        with patch.object(QuerySet, 'create', new=fail_after_conversion):
            with self.assertRaisesRegex(RuntimeError, 'Injected failure'):
                MigrationExecutor(connection).migrate(self.after)
        self.assertEqual(len(converted), 3)
        # No explicit atomic block or forced rollback: the executor must
        # restore rows, cloned records, schema and migration bookkeeping.
        self.assert_failed_migration_restored_before_state(snapshot)


class AdultGroupRemovalMigrationTests(TransactionTestCase):
    """Forward coverage for 0049_remove_adult_group, run against an
    isolated migration state (never the working development database).
    The migration is intentionally forward-only (see its own
    docstring), so there is no reverse-restoration behaviour to test."""

    before = [('shopping_list', '0048_remove_automatic_adult_group_membership')] # noqa
    after = [('shopping_list', '0049_remove_adult_group')]

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        apps = executor.loader.project_state(self.before).apps
        Group = apps.get_model('auth', 'Group')
        Permission = apps.get_model('auth', 'Permission')
        User = apps.get_model('auth', 'User')

        self.member_a = User.objects.create(username='adult_member_a')
        self.member_b = User.objects.create(username='adult_member_b')
        self.unrelated_user = User.objects.create(username='unrelated_user')
        self.other_group = Group.objects.create(name='unrelated_group')
        self.other_group.user_set.add(self.unrelated_user)

        self.adult_group = Group.objects.create(name='adult')
        self.sample_permission = Permission.objects.filter(
            content_type__app_label='shopping_list',
        ).first()
        self.adult_group.permissions.add(self.sample_permission)
        self.adult_group.user_set.add(self.member_a, self.member_b)

    def tearDown(self):
        MigrationExecutor(connection).migrate(self.after)
        call_command('migrate', 'shopping_list', verbosity=0)
        super().tearDown()

    def test_forward_removes_only_the_adult_group_and_its_associations(self): # noqa
        MigrationExecutor(connection).migrate(self.after)

        apps = MigrationExecutor(connection).loader.project_state(
            self.after,
        ).apps
        Group = apps.get_model('auth', 'Group')
        User = apps.get_model('auth', 'User')
        Permission = apps.get_model('auth', 'Permission')

        self.assertFalse(Group.objects.filter(name='adult').exists())
        # Nothing else was touched: the unrelated group, its membership,
        # the users themselves, and the permission object all remain.
        self.assertTrue(Group.objects.filter(name='unrelated_group').exists()) # noqa
        self.assertTrue(
            Group.objects.get(name='unrelated_group').user_set.filter(
                pk=self.unrelated_user.pk,
            ).exists(),
        )
        self.assertTrue(User.objects.filter(pk=self.member_a.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.member_b.pk).exists())
        self.assertTrue(
            Permission.objects.filter(pk=self.sample_permission.pk).exists(), # noqa
        )

    def test_forward_on_an_already_absent_group_is_a_safe_no_op(self):
        self.adult_group.delete()

        MigrationExecutor(connection).migrate(self.after)

        apps = MigrationExecutor(connection).loader.project_state(
            self.after,
        ).apps
        Group = apps.get_model('auth', 'Group')
        self.assertFalse(Group.objects.filter(name='adult').exists())
