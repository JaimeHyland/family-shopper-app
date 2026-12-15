from io import StringIO
from unittest.mock import patch

from allauth.account.models import EmailAddress
from django.contrib import admin
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError
from django.test import RequestFactory, TestCase
from django.utils import timezone

from .admin import FamilyAdmin
from .models import (
    Category, Family, FamilyMembership, ListItem, PendingFamilyMemberInvitation,
    PendingPasswordChange, Product, Shop, ShoppingList,
)
from .registration import (
    complete_family_admin_registration_for_existing_user,
    complete_family_admin_registration_for_new_user,
    request_family_admin_registration,
)


class FamilyCreatorTrackingTests(TestCase):
    def test_new_and_existing_registration_record_the_original_creator(self):
        for solo in (False, True):
            email = f"founder-{solo}@example.com"
            pending = request_family_admin_registration(
                email=email, family_name="" if solo else "Wizard family",
                display_name="Founder",
            )
            completed = complete_family_admin_registration_for_new_user(
                raw_token=pending.raw_token, password="WizardFixture!927",
            )
            self.assertEqual(completed.family.created_by, completed.user)
            self.assertEqual(completed.family.is_solo, solo)
            second = request_family_admin_registration(
                email=email, family_name="Another wizard family",
                display_name="Founder",
            )
            existing = complete_family_admin_registration_for_existing_user(
                raw_token=second.raw_token, user=completed.user,
            )
            self.assertEqual(existing.family.created_by, completed.user)

    def test_admin_records_creator_on_add_but_does_not_replace_it_on_edit(self):
        founder = User.objects.create_user(username="admin_founder")
        editor = User.objects.create_user(username="admin_editor")
        request = RequestFactory().get("/admin/")
        request.user = founder
        model_admin = FamilyAdmin(Family, admin.site)
        family = Family(name="Admin-created family")
        model_admin.save_model(request, family, None, False)
        request.user = editor
        family.name = "Renamed family"
        model_admin.save_model(request, family, None, True)
        family.refresh_from_db()
        self.assertEqual(family.created_by, founder)


class DeleteAccountAndCreatedFamiliesTests(TestCase):
    email = "reset@example.com"

    def setUp(self):
        self.user = User.objects.create_user(username="reset_target", email=self.email)
        self.other = User.objects.create_user(username="retained_member", email="other@example.com")
        EmailAddress.objects.create(user=self.user, email=self.email, verified=True, primary=True)
        EmailAddress.objects.create(user=self.other, email=self.other.email, verified=True, primary=True)
        self.created = []
        for index in range(3):
            family = Family.objects.create(name=f"Created family {index}", created_by=self.user)
            self.created.append(family)
            if index < 2:
                FamilyMembership.objects.create(
                    user=self.user, family=family, role="admin", display_name="Founder",
                )
            FamilyMembership.objects.create(
                user=self.other, family=family, role="admin", display_name="Other member",
            )
            self._data(family)
            PendingFamilyMemberInvitation.objects.create(
                family=family, invited_by=self.user, email="invitee@example.com",
                token_digest=str(index), expires_at=timezone.now(),
            )
        self.joined = Family.objects.create(name="Joined family", created_by=self.other)
        FamilyMembership.objects.create(
            user=self.user, family=self.joined, display_name="Joined member",
        )
        FamilyMembership.objects.create(
            user=self.other, family=self.joined, role="admin", display_name="Other admin",
        )
        self.category, self.shop, self.product, self.shopping_list, self.item = self._data(self.joined)
        self.item.in_basket = True
        self.item.put_in_basket_by = self.user
        self.item.time_put_in_basket = timezone.now()
        self.item.save()
        self.bought = ListItem.objects.create(
            family=self.joined, product=self.product, shopping_list=self.shopping_list,
            creator=self.user, buyer=self.user, quantity_bought=1, date_bought=timezone.now(),
        )
        self.cancelled = ListItem.objects.create(
            family=self.joined, product=self.product, shopping_list=self.shopping_list,
            cancelled=True, cancelled_by=self.user, date_cancelled=timezone.now(),
        )
        self.restored = ListItem.objects.create(
            family=self.joined, product=self.product, shopping_list=self.shopping_list,
            restored_by=self.user,
        )
        self.invitation = PendingFamilyMemberInvitation.objects.create(
            family=self.joined, invited_by=self.user, email="shared-invitee@example.com",
            token_digest="shared", expires_at=timezone.now(),
        )
        PendingPasswordChange.objects.create(user=self.user)
        PendingPasswordChange.objects.create(user=self.other)
        self.group = Group.objects.create(name="Retained group")
        self.group.user_set.add(self.user, self.other)
        self.pending = request_family_admin_registration(
            email=self.email, family_name="Pending testing attempt",
        ).pending_registration

    def _data(self, family):
        category = Category.objects.create(
            family=family, creator=self.user, category_name="Fruit", notes="Keep category notes",
        )
        shop = Shop.objects.create(
            family=family, creator=self.user, shop_name="Shop",
            type_of_shop=1, notes="Keep shop notes",
        )
        product = Product.objects.create(
            family=family, creator=self.user, product_name="Apple",
            category=category, default_shop=shop, notes="Keep product notes",
        )
        shopping_list = ShoppingList.objects.create(family=family, created_by=self.user)
        item = ListItem.objects.create(
            family=family, product=product, shopping_list=shopping_list, creator=self.user,
        )
        return category, shop, product, shopping_list, item

    def _run(self, email=None, answer=None, **options):
        output = StringIO()
        with patch("builtins.input", return_value=answer or f"DELETE {self.email}") as confirm:
            call_command(
                "delete_account_and_created_families", email or self.email,
                stdout=output, **options,
            )
        return output.getvalue(), confirm

    def test_deletes_every_created_family_but_preserves_other_accounts_and_joined_data(self):
        output, _ = self._run(email="  RESET@EXAMPLE.COM  ")
        self.assertIn("Recorded-created families to delete: 3", output)
        self.assertIn("Other member", output)
        self.assertIn("account 'retained_member' will be preserved", output)
        self.assertIn("shopping_list.Product: 3", output)
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertFalse(Family.objects.filter(pk__in=[family.pk for family in self.created]).exists())
        for model in (FamilyMembership, Category, Shop, Product, ShoppingList, ListItem,
                      PendingFamilyMemberInvitation):
            self.assertFalse(model.objects.filter(family_id__in=[family.pk for family in self.created]).exists())
        self.assertTrue(User.objects.filter(pk=self.other.pk).exists())
        self.assertTrue(Family.objects.filter(pk=self.joined.pk).exists())
        self.assertEqual(FamilyMembership.objects.filter(family=self.joined).count(), 1)
        for record in (self.category, self.shop, self.product, self.shopping_list,
                       self.item, self.bought, self.cancelled, self.restored, self.invitation):
            record.refresh_from_db()
        self.assertEqual(self.product.category, self.category)
        self.assertEqual(self.product.default_shop, self.shop)
        self.assertEqual(self.product.notes, "Keep product notes")
        self.assertEqual(self.category.notes, "Keep category notes")
        self.assertEqual(self.shop.notes, "Keep shop notes")
        self.assertIsNone(self.category.creator)
        self.assertIsNone(self.shop.creator)
        self.assertIsNone(self.product.creator)
        self.assertIsNone(self.shopping_list.created_by)
        self.assertIsNone(self.item.creator)
        self.assertIsNone(self.item.put_in_basket_by)
        self.assertFalse(self.item.in_basket)
        self.assertIsNone(self.item.time_put_in_basket)
        self.assertIsNone(self.bought.buyer)
        self.assertEqual(self.bought.quantity_bought, 1)
        self.assertIsNotNone(self.bought.date_bought)
        self.assertIsNone(self.cancelled.cancelled_by)
        self.assertTrue(self.cancelled.cancelled)
        self.assertIsNone(self.restored.restored_by)
        self.assertIsNone(self.invitation.invited_by)
        self.assertTrue(self.group.user_set.filter(pk=self.other.pk).exists())
        self.assertTrue(PendingPasswordChange.objects.filter(user=self.other).exists())
        self.assertFalse(EmailAddress.objects.filter(user_id=self.user.pk).exists())
        self.assertTrue(EmailAddress.objects.filter(user=self.other).exists())
        self.assertFalse(type(self.pending).objects.filter(pk=self.pending.pk).exists())
        self.assertIsNotNone(request_family_admin_registration(
            email=self.email, family_name="Retry immediately",
        ))

    def test_cancellation_and_dry_run_do_not_write_anything(self):
        before = (Family.objects.count(), Product.objects.count(), ListItem.objects.count())
        output, _ = self._run(answer="cancel")
        self.assertIn("Cancelled", output)
        output, confirm = self._run(dry_run=True)
        confirm.assert_not_called()
        self.assertIn("Dry run only", output)
        self.assertEqual(before, (Family.objects.count(), Product.objects.count(), ListItem.objects.count()))
        self.item.refresh_from_db()
        self.assertEqual(self.item.put_in_basket_by, self.user)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.assertTrue(type(self.pending).objects.filter(pk=self.pending.pk).exists())

    def test_failed_account_deletion_rolls_back_family_deletions_and_reference_updates(self):
        with patch.object(User, "delete", side_effect=IntegrityError("Dependency blocked deletion")):
            with self.assertRaisesMessage(CommandError, "rolled back"):
                self._run()
        self.assertEqual(Family.objects.filter(pk__in=[family.pk for family in self.created]).count(), 3)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.item.refresh_from_db()
        self.bought.refresh_from_db()
        self.assertEqual(self.item.put_in_basket_by, self.user)
        self.assertTrue(self.item.in_basket)
        self.assertEqual(self.bought.buyer, self.user)
        self.assertTrue(type(self.pending).objects.filter(pk=self.pending.pk).exists())

    def test_unknown_legacy_family_is_preserved_even_when_target_is_an_admin(self):
        legacy = Family.objects.create(name="Unattributed legacy family")
        for user in (self.user, self.other):
            FamilyMembership.objects.create(
                user=user, family=legacy, role="admin", display_name=user.username,
            )
        _, _, product, _, _ = self._data(legacy)
        output, _ = self._run()
        self.assertIn("unknown creators", output)
        self.assertTrue(Family.objects.filter(pk=legacy.pk, created_by__isnull=True).exists())
        self.assertTrue(Product.objects.filter(pk=product.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.other.pk).exists())

    def test_unique_email_alias_matches_and_invalid_or_ambiguous_email_is_rejected(self):
        for email in ("invalid", "missing@example.com"):
            with self.assertRaises(CommandError):
                self._run(email=email)
        duplicate = User.objects.create_user(username="ambiguous_user", email=self.email.upper())
        with self.assertRaisesMessage(CommandError, "uniquely"):
            self._run()
        duplicate.delete()
        self.user.email = "another-address@example.com"
        self.user.save(update_fields=["email"])
        self._run()
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.other.pk).exists())

    def test_preserved_family_cannot_be_left_without_an_administrator(self):
        membership = FamilyMembership.objects.get(user=self.user, family=self.joined)
        membership.role = "admin"
        membership.save()
        other = FamilyMembership.objects.get(user=self.other, family=self.joined)
        other.role = "member"
        other.save()
        with self.assertRaisesMessage(CommandError, "only administrator"):
            self._run()
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.assertEqual(Family.objects.count(), 4)

    def test_changed_deletion_counts_roll_back_instead_of_deleting_unpreviewed_records(self):
        def confirm(_):
            Product.objects.create(
                family=self.created[0], product_name="Added after preview",
            )
            return f"DELETE {self.email}"
        with patch("builtins.input", side_effect=confirm):
            with self.assertRaisesMessage(CommandError, "counts changed"):
                call_command("delete_account_and_created_families", self.email, stdout=StringIO())
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.assertEqual(Family.objects.count(), 4)
        self.assertFalse(Product.objects.filter(product_name="Added after preview").exists())
