"""Family-scoped, transactional starter imports, independent of picker views."""
from dataclasses import dataclass, field

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from .models import Category, Family, FamilyMembership, Product, Shop
from .seed_lists import load_seed_lists
from .shop_seed_data import load_shop_collections
from .templatetags.i18n_json import t


@dataclass(frozen=True)
class CategoryDestination:
    # "adopted"/"new" use a name; "existing" uses a PK; "none" uses "".
    kind: str
    key: str | int


@dataclass
class ImportResult:
    created: list = field(default_factory=list)
    reused: list = field(default_factory=list)
    categories_created: list = field(default_factory=list)


def _membership(user, family, *, lock=False):
    if not getattr(user, "is_authenticated", False):
        raise PermissionDenied("A family membership is required.")
    if lock:
        family = Family.objects.select_for_update().get(pk=family.pk)
    membership = FamilyMembership.objects.filter(user=user, family=family).first()
    if membership is None:
        raise PermissionDenied("A family membership is required.")
    return membership


def can_import_shops(user, family, *, lock=False):
    return _membership(user, family, lock=lock).is_family_admin


def can_import_products(user, family, *, lock=False):
    membership = _membership(user, family, lock=lock)
    return membership.is_family_admin or membership.can_add_catalogue


def _require_permission(check, user, family, *, lock=False):
    if not check(user, family, lock=lock):
        raise PermissionDenied("You cannot import this starter collection.")


def _collection(collections, collection_id):
    if not isinstance(collection_id, str) or collection_id not in collections:
        raise ValidationError("Choose a valid starter collection.")
    return collections[collection_id]


def _shop_match(family, candidate):
    matched = Shop.objects.filter(
        family=family, starter_branch_key=candidate.key,
    ).first()
    if matched is None:
        matched = Shop.objects.filter(
            family=family, current=True, shop_name__iexact=candidate.name,
        ).order_by("pk").first()
    return matched


def shop_candidates(user, family, collection_id):
    _require_permission(can_import_shops, user, family)
    collection = _collection(load_shop_collections(), collection_id)
    return [
        (candidate, _shop_match(family, candidate))
        for candidate in collection["candidates"]
    ]


def shop_candidate_groups(user, family, collection_id):
    groups = {}
    for candidate, existing in shop_candidates(user, family, collection_id):
        groups.setdefault(candidate.category, {}).setdefault(candidate.chain, []).append(
            (candidate, existing),
        )
    return groups


def product_candidates(user, family, collection_id):
    _require_permission(can_import_products, user, family)
    collection = _collection(load_seed_lists(), collection_id)
    return [
        {
            "name": category["name"],
            "existing": Category.objects.filter(
                family=family, current=True,
                category_name__iexact=category["name"],
            ).order_by("pk").first(),
            "products": [
                (name, Product.objects.filter(
                    family=family, current=True, product_name__iexact=name,
                ).order_by("pk").first())
                for name in category["products"]
            ],
        }
        for category in collection["categories"]
    ]


def import_shops(user, family, collection_id, selected_keys):
    collection = _collection(load_shop_collections(), collection_id)
    return import_shop_candidates(user, family, collection["candidates"], selected_keys)


def import_shop_candidates(user, family, trusted_candidates, selected_keys):
    """Import from server-provided candidates; only keys may come from a client."""
    candidates = {candidate.key: candidate for candidate in trusted_candidates}
    if len(candidates) != len(trusted_candidates):
        raise ValidationError("The shop collection contains duplicate branch identifiers.")
    selected = set(selected_keys)
    if not selected <= candidates.keys():
        raise ValidationError("Choose branches from the selected collection.")
    result = ImportResult()
    with transaction.atomic():
        _require_permission(can_import_shops, user, family, lock=True)
        for key in sorted(selected):
            candidate = candidates[key]
            shop = _shop_match(family, candidate)
            if shop is None:
                shop = Shop(
                    family=family, creator=user, shop_name=candidate.name,
                    type_of_shop=candidate.shop_type, address=candidate.address,
                    starter_branch_key=candidate.key,
                )
                shop.full_clean()
                shop.save()
                result.created.append(shop)
            else:
                result.reused.append(shop)
    return result


def import_products(user, family, collection_id, adopted, new_categories, assignments):
    collection = _collection(load_seed_lists(), collection_id)
    source_categories = {category["name"] for category in collection["categories"]}
    source_products = {
        product for category in collection["categories"]
        for product in category["products"]
    }
    adopted = set(adopted)
    new_categories = set(new_categories)
    if not adopted <= source_categories or not set(assignments) <= source_products:
        raise ValidationError("Choose entries from the selected collection.")
    if any(not isinstance(name, str) or not name.strip() or name != name.strip()
           for name in new_categories):
        raise ValidationError("Enter a valid new category name.")
    for destination in assignments.values():
        if not isinstance(destination, CategoryDestination):
            raise ValidationError("Choose a destination category for each product.")
        if destination.kind == "adopted" and destination.key not in source_categories:
            raise ValidationError("Choose a category from the selected collection.")
        if destination.kind == "none" and destination.key != "":
            raise ValidationError("Choose a valid destination category.")
        if destination.kind == "new" and destination.key not in new_categories:
            raise ValidationError("Choose a confirmed new category.")
        if destination.kind not in {"adopted", "new", "existing", "none"}:
            raise ValidationError("Choose a valid destination category.")

    result = ImportResult()
    with transaction.atomic():
        _require_permission(can_import_products, user, family, lock=True)
        membership = _membership(user, family)
        destinations = {}
        for destination in assignments.values():
            if destination.kind == "none" or (
                destination.kind == "adopted" and destination.key not in adopted
            ):
                destinations[destination] = None
            elif destination.kind == "existing":
                if not isinstance(destination.key, int) or isinstance(destination.key, bool):
                    raise ValidationError("Choose a valid destination category.")
                category = Category.objects.filter(
                    family=family, current=True, pk=destination.key,
                ).first()
                if category is None:
                    raise ValidationError("Choose a category belonging to this family.")
                destinations[destination] = category
        for kind, names in (("adopted", adopted), ("new", new_categories)):
            for name in sorted(names):
                category = Category.objects.filter(
                    family=family, current=True, category_name__iexact=name,
                ).order_by("pk").first()
                if category is None:
                    if not membership.is_family_admin:
                        raise ValidationError(
                            t("category_seed.admin_required"),
                            code="category_admin_required",
                        )
                    category = Category(family=family, creator=user, category_name=name)
                    category.full_clean()
                    category.save()
                    result.categories_created.append(category)
                destinations[CategoryDestination(kind, name)] = category
        for name, destination in assignments.items():
            product = Product.objects.filter(
                family=family, current=True, product_name__iexact=name,
            ).order_by("pk").first()
            if product is None:
                product = Product(
                    family=family, creator=user, product_name=name,
                    category=destinations[destination], default_quantity=1,
                )
                product.full_clean()
                product.save()
                result.created.append(product)
            else:
                result.reused.append(product)
    return result
