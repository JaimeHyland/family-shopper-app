from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponseBadRequest, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.decorators import method_decorator
from django.views import View

from .forms import usual_shop_choices
from .models import Category, Product, Shop
from .seed_lists import get_default_seed_id, load_seed_lists
from .shop_seed_data import load_shop_collections
from .starter_imports import (
    CategoryDestination, can_import_products, can_import_shops,
    import_products, import_shops, shop_candidate_groups,
)
from .templatetags.i18n_json import t
from .views import FamilyMembershipRequiredMixin


def review_key(family):
    return f"starter_review_{family.pk}"


def draft_key(family, step):
    return f"starter_draft_{step}_{family.pk}"


def save_draft(request, step):
    request.session[draft_key(request.family, step)] = {
        key: values for key, values in request.POST.lists()
        if key not in {"csrfmiddlewaretoken", "action"}
    }


def load_draft(request, step):
    data = QueryDict("", mutable=True)
    for key, values in request.session.get(draft_key(request.family, step), {}).items():
        data.setlist(key, values)
    return data


@method_decorator(login_required, name="dispatch")
class StarterWelcomeView(FamilyMembershipRequiredMixin, View):
    def get(self, request, *args, **kwargs):
        if not can_import_shops(request.user, request.family):
            raise PermissionDenied
        return render(request, "shopping_list/starter_welcome.html")


@method_decorator(login_required, name="dispatch")
class StarterSkipView(FamilyMembershipRequiredMixin, View):
    def show(self, request, step):
        if step not in ("products", "shops"):
            raise Http404("No such setup step.")
        permitted = (can_import_products(request.user, request.family)
                     if step == "products" else can_import_shops(request.user, request.family))
        if not permitted:
            raise PermissionDenied
        if request.method == "POST":
            if request.POST.get("action") != "confirm":
                return HttpResponseBadRequest("Unknown skip action.")
            destination = "starter_shops" if step == "products" else "shopping_list"
            return redirect(destination, family_slug=request.family.slug)
        return render(request, "shopping_list/starter_skip.html", {"step": step})

    def get(self, request, step, *args, **kwargs):
        return self.show(request, step)

    def post(self, request, step, *args, **kwargs):
        return self.show(request, step)


@method_decorator(login_required, name="dispatch")
class StarterProductsView(FamilyMembershipRequiredMixin, View):
    def get(self, request, *args, **kwargs):
        return self.show(request)

    def post(self, request, *args, **kwargs):
        return self.show(request)

    def show(self, request):
        if not can_import_products(request.user, request.family):
            raise PermissionDenied
        seeds = load_seed_lists()
        draft = load_draft(request, "products")
        seed_id = (request.POST.get("seed") if request.method == "POST"
                   else request.GET.get("seed") or draft.get("seed"))
        seed_id = seed_id or get_default_seed_id(seeds, request.family)
        if seed_id not in seeds:
            raise Http404("No such seed list.")
        data = (request.POST if request.method == "POST" else
                draft if draft.get("seed") == seed_id else QueryDict())
        if request.method == "POST":
            action = request.POST.get("action", "import")
            if action in ("back", "next", "skip"):
                save_draft(request, "products")
                if action == "skip":
                    return redirect("starter_skip", family_slug=request.family.slug, step="products")
                destination = "starter_welcome" if action == "back" else "starter_shops"
                return redirect(destination, family_slug=request.family.slug)
            if action != "import":
                return HttpResponseBadRequest("Unknown setup action.")
        seed = seeds[seed_id]
        categories = []
        product_index = 0
        for index, category in enumerate(seed["categories"]):
            products = []
            for name in category["products"]:
                products.append({
                    "id": str(product_index), "name": name,
                    "destination": data.get(
                        f"destination_{product_index}", f"adopted:{index}",
                    ),
                })
                product_index += 1
            categories.append({"id": str(index), "name": category["name"],
                               "products": products})
        existing = Category.objects.filter(family=request.family, current=True).order_by(
            "category_name",
        )
        error = None
        if request.method == "POST":
            try:
                allowed_categories = {entry["id"]: entry["name"] for entry in categories}
                allowed_products = {product["id"]: product["name"]
                                    for category in categories for product in category["products"]}
                adopted_ids = set(request.POST.getlist("adopted"))
                selected = set(request.POST.getlist("products"))
                if not adopted_ids <= allowed_categories.keys() or not selected <= allowed_products.keys():
                    raise ValidationError(t("starter.invalid_selection"))
                adopted = [allowed_categories[value] for value in adopted_ids]
                new_name = request.POST.get("new_category", "").strip()
                assignments = {}
                for product_id in selected:
                    value = request.POST.get(f"destination_{product_id}", "")
                    kind, separator, key = value.partition(":")
                    if not separator:
                        raise ValidationError(t("starter.invalid_selection"))
                    if kind == "adopted" and key in allowed_categories:
                        destination = CategoryDestination(kind, allowed_categories[key])
                    elif kind == "existing" and key.isdecimal():
                        destination = CategoryDestination(kind, int(key))
                    elif kind == "new" and key == "category" and new_name:
                        destination = CategoryDestination(kind, new_name)
                    else:
                        raise ValidationError(t("starter.invalid_selection"))
                    assignments[allowed_products[product_id]] = destination
                new_categories = [new_name] if any(
                    destination.kind == "new" for destination in assignments.values()
                ) else []
                result = import_products(
                    request.user, request.family, seed_id, adopted, new_categories, assignments,
                )
            except ValidationError:
                error = t("starter.invalid_selection")
            else:
                request.session[review_key(request.family)] = [product.pk for product in result.created]
                request.session.pop(draft_key(request.family, "products"), None)
                return redirect("starter_review", family_slug=request.family.slug)
        return render(request, "shopping_list/starter_products.html", {
            "seeds": seeds, "seed_id": seed_id, "categories": categories,
            "existing_categories": existing, "error": error,
            "selected": data.getlist("products"),
            "adopted": data.getlist("adopted"),
            "new_category": data.get("new_category", ""),
        }, status=400 if error else 200)


@method_decorator(login_required, name="dispatch")
class StarterReviewView(FamilyMembershipRequiredMixin, View):
    def get(self, request, *args, **kwargs):
        products = Product.objects.filter(
            family=request.family, current=True,
            pk__in=request.session.get(review_key(request.family), []),
        ).order_by("product_name")
        return render(request, "shopping_list/starter_review.html", {"products": products})


@method_decorator(login_required, name="dispatch")
class StarterShopsView(FamilyMembershipRequiredMixin, View):
    def get(self, request, *args, **kwargs):
        return self.show(request)

    def post(self, request, *args, **kwargs):
        return self.show(request)

    def show(self, request):
        if not can_import_shops(request.user, request.family):
            raise PermissionDenied
        wizard = kwargs_wizard(request)
        collections = load_shop_collections()
        draft = load_draft(request, "shops") if wizard else QueryDict()
        collection_id = (request.POST.get("collection") if request.method == "POST"
                         else request.GET.get("collection") or draft.get("collection"))
        collection_id = collection_id or next(iter(collections))
        if collection_id not in collections:
            raise Http404("No such shop collection.")
        data = (request.POST if request.method == "POST" else
                draft if draft.get("collection") == collection_id else QueryDict())
        groups = shop_candidate_groups(request.user, request.family, collection_id)
        error = None
        if request.method == "POST":
            action = request.POST.get("action", "import")
            if wizard and action in ("back", "next", "skip"):
                save_draft(request, "shops")
                if action == "skip":
                    return redirect("starter_skip", family_slug=request.family.slug, step="shops")
                destination = "starter_products" if action == "back" else "shopping_list"
                return redirect(destination, family_slug=request.family.slug)
            if action != "import":
                return HttpResponseBadRequest("Unknown setup action.")
            try:
                import_shops(request.user, request.family, collection_id,
                             request.POST.getlist("shops"))
            except ValidationError:
                error = t("starter.invalid_shops")
            else:
                if wizard:
                    request.session.pop(draft_key(request.family, "shops"), None)
                destination = "starter_usual_shops" if wizard else "shop_list"
                return redirect(destination, family_slug=request.family.slug)
        return render(request, "shopping_list/starter_shops.html", {
            "collections": collections, "collection_id": collection_id,
            "groups": groups, "error": error, "wizard": wizard,
            "selected": data.getlist("shops"),
        }, status=400 if error else 200)


def kwargs_wizard(request):
    return request.resolver_match.url_name == "starter_shops"


class UsualShopForm(forms.Form):
    shop = forms.ModelChoiceField(queryset=Shop.objects.none(), required=False)
    categories = forms.ModelMultipleChoiceField(queryset=Category.objects.none())

    def __init__(self, *args, family, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["shop"].queryset = Shop.objects.filter(family=family, current=True)
        self.fields["shop"].choices = usual_shop_choices(family)
        self.fields["categories"].widget = forms.CheckboxSelectMultiple()
        self.fields["categories"].queryset = Category.objects.filter(
            family=family, current=True,
        ).order_by("category_name")


@method_decorator(login_required, name="dispatch")
class StarterUsualShopsView(FamilyMembershipRequiredMixin, View):
    def get(self, request, *args, **kwargs):
        return self.show(request)

    def post(self, request, *args, **kwargs):
        return self.show(request)

    def show(self, request):
        if not request.family_membership.is_family_admin:
            raise PermissionDenied
        selected_shop = None
        if request.method == "GET" and request.GET.get("shop"):
            if not request.GET["shop"].isdecimal():
                raise Http404("No such shop.")
            selected_shop = get_object_or_404(
                Shop, family=request.family, current=True, pk=request.GET["shop"],
            )
        form = UsualShopForm(request.POST if request.method == "POST" else None,
                             family=request.family, initial={"shop": selected_shop})
        if request.method == "POST" and form.is_valid():
            form.cleaned_data["categories"].update(usual_shop=form.cleaned_data["shop"])
            return redirect("starter_usual_shops", family_slug=request.family.slug)
        suggested_ids = []
        if selected_shop and selected_shop.starter_branch_key:
            candidates = (
                candidate
                for collection in load_shop_collections().values()
                for candidate in collection["candidates"]
            )
            if any(candidate.key == selected_shop.starter_branch_key
                   and candidate.category == "Supermarket" for candidate in candidates):
                grocery_names = {
                    "Vegetables", "Fruit", "Bread and Bakery", "Dairy and Eggs",
                    "Meat and Fish", "Cupboard Staples", "Frozen Food", "Snacks",
                    "Tea, Coffee and Drinks", "Household Essentials",
                }
                suggested_ids = [
                    str(pk) for pk in Category.objects.filter(
                        family=request.family, current=True, category_name__in=grocery_names,
                    ).values_list("pk", flat=True)
                ]
        suggestion_form = UsualShopForm(family=request.family, initial={"shop": selected_shop})
        suggestion_form.fields["shop"].widget.attrs["id"] = "suggestion-shop"
        return render(request, "shopping_list/starter_usual_shops.html", {
            "form": form,
            "suggested_ids": suggested_ids,
            "suggestion_form": suggestion_form,
            "categories": Category.objects.filter(
                family=request.family, current=True,
            ).select_related("usual_shop").order_by("category_name"),
        }, status=400 if request.method == "POST" and form.errors else 200)
