"""Reset a testing account and explicitly attributed families, after confirmation."""

from collections import defaultdict

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import DatabaseError, connection, transaction
from django.db.models import Q
from django.db.models.deletion import Collector

from shopping_list.models import (
    Family, FamilyMembership, ListItem, PendingFamilyAdminRegistration,
)
from shopping_list.registration import (
    AmbiguousEmailOwnershipError, find_existing_user_for_email, normalize_email,
)


class Command(BaseCommand):
    help = (
        "Reset an account and families with its recorded original creator. "
        "Preserves unknown legacy families and other users. Requires confirmation."
    )

    def add_arguments(self, parser):
        parser.add_argument("email", help="Email address uniquely matching the account.")
        parser.add_argument("--dry-run", action="store_true",
                            help="Preview only, without asking for confirmation.")

    def handle(self, *args, **options):
        email = normalize_email(options["email"])
        try:
            validate_email(email)
        except ValidationError as exc:
            raise CommandError("Enter a valid email address.") from exc
        user = self._match(email)
        try:
            with transaction.atomic():
                user = get_user_model().objects.select_for_update().get(pk=user.pk)
                families = list(Family.objects.filter(created_by=user).order_by("pk"))
                created_ids = {family.pk for family in families}
                joined_ids = set(FamilyMembership.objects.filter(user=user)
                                 .values_list("family_id", flat=True)) - created_ids
                locked = list(Family.objects.select_for_update().filter(
                    pk__in=created_ids | joined_ids,
                ).order_by("pk"))
                joined = [family for family in locked if family.pk in joined_ids]
                pending = PendingFamilyAdminRegistration.objects.filter(email__iexact=email)
                planned = self._plan(user, families, created_ids, pending)
                self._preview(user, email, families, joined, planned)
                for family in joined:
                    if (family.memberships.filter(user=user, role="admin").exists()
                            and not family.memberships.exclude(user=user)
                            .filter(role="admin").exists()):
                        raise CommandError(
                            f"Preserved family {family.name!r} would lose its only "
                            "administrator. Promote another administrator first; "
                            "nothing was changed."
                        )
                if options["dry_run"]:
                    self.stdout.write("Dry run only; nothing was changed.")
                    return
                try:
                    answer = input(f"Type DELETE {email} to confirm: ")
                except (EOFError, KeyboardInterrupt):
                    answer = ""
                if answer.strip() != f"DELETE {email}":
                    self.stdout.write("Cancelled; nothing was changed.")
                    return
                if self._match(email).pk != user.pk:
                    raise CommandError("Account matching changed; nothing was deleted.")
                shared_items = ListItem.objects.exclude(family_id__in=created_ids)
                shared_items.filter(put_in_basket_by=user).update(
                    put_in_basket_by=None, in_basket=False, time_put_in_basket=None,
                )
                shared_items.filter(buyer=user).update(buyer=None)
                shared_items.filter(cancelled_by=user).update(cancelled_by=None)
                actual = defaultdict(int)
                for queryset in (Family.objects.filter(pk__in=created_ids), pending):
                    _, counts = queryset.delete()
                    for label, count in counts.items():
                        actual[label] += count
                _, counts = user.delete()
                for label, count in counts.items():
                    actual[label] += count
                expected = {model._meta.label: len(ids)
                            for model, ids in planned.items() if ids}
                if {label: count for label, count in actual.items() if count} != expected:
                    raise CommandError(
                        "Deletion counts changed from the preview; cleanup rolled back."
                    )
        except (DatabaseError, ValidationError) as exc:
            raise CommandError(
                f"Cleanup blocked and rolled back; nothing was deleted: {exc}"
            ) from exc
        self.stdout.write(self.style.SUCCESS(
            f"Deleted account {email!r} and {len(families)} recorded-created "
            f"family/families ({sum(actual.values())} records). Other accounts "
            "and preserved families remain."
        ))

    @staticmethod
    def _match(email):
        try:
            user = find_existing_user_for_email(email)
        except AmbiguousEmailOwnershipError as exc:
            raise CommandError(f"Email does not uniquely identify an account: {exc}") from exc
        if user is None:
            raise CommandError("No account matches this email; nothing was changed.")
        return user

    def _plan(self, user, families, created_ids, pending):
        planned = defaultdict(set)
        for objects, account in ((families, False), ([user], True)):
            collector = Collector(using=connection.alias)
            collector.collect(objects)
            collected = defaultdict(set)
            for model, instances in collector.data.items():
                collected[model].update(instance.pk for instance in instances)
            for queryset in collector.fast_deletes:
                collected[queryset.model].update(queryset.values_list("pk", flat=True))
            for model, ids in collected.items():
                if any(field.name == "family" for field in model._meta.fields):
                    outside = set(model._base_manager.filter(pk__in=ids)
                                  .exclude(family_id__in=created_ids)
                                  .values_list("pk", flat=True))
                    if account and model is ListItem:
                        ids -= outside
                    elif outside and not (account and model is FamilyMembership):
                        raise CommandError(
                            f"Deletion would cascade into preserved family data "
                            f"({model._meta.label}: {len(outside)} records); "
                            "nothing was changed."
                        )
                planned[model].update(ids)
        planned[PendingFamilyAdminRegistration].update(pending.values_list("pk", flat=True))
        return planned

    def _preview(self, user, email, families, joined, planned):
        self.stdout.write(
            f"Database: {connection.alias} ({connection.settings_dict['ENGINE']}, "
            f"{connection.settings_dict['NAME']})"
        )
        self.stdout.write(f"Account: {user.username!r} (id={user.pk}), matched email {email!r}")
        self.stdout.write(f"Recorded-created families to delete: {len(families)}")
        for family in families:
            self.stdout.write(f"  - {family.name!r} (id={family.pk}, slug={family.slug})")
            for membership in family.memberships.exclude(user=user).select_related("user"):
                self.stdout.write(
                    f"    Membership removed: {membership.display_name!r} "
                    f"(account {membership.user.username!r} will be preserved)"
                )
        for family in joined:
            self.stdout.write(f"Preserved joined family: {family.name!r} (id={family.pk})")
        unknown = Family.objects.filter(created_by__isnull=True).count()
        if unknown:
            self.stdout.write(self.style.WARNING(
                f"WARNING: {unknown} legacy family/families have unknown creators "
                "and will be preserved. This is not complete historical account erasure."
            ))
        self.stdout.write("Records to delete:")
        for model, ids in sorted(planned.items(), key=lambda entry: entry[0]._meta.label):
            if ids:
                self.stdout.write(f"  {model._meta.label}: {len(ids)}")
        references = ListItem.objects.exclude(family_id__in=[family.pk for family in families])
        references = references.filter(
            Q(put_in_basket_by=user) | Q(buyer=user) | Q(cancelled_by=user)
        )
        self.stdout.write(
            f"Preserved list items with account references to detach: {references.count()}. "
            "Basket ownership will be cleared; bought/cancelled history remains. "
            "Other nullable creator references are cleared by Django."
        )
