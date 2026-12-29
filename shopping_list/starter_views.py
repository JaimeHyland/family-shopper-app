from hashlib import sha256
from pathlib import Path

from django import forms
from django.contrib.auth.decorators import login_required
from django.contrib.staticfiles import finders
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse, HttpResponseBadRequest, QueryDict
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View

from utilities.utils import is_family_admin

from .forms import usual_shop_choices
from .models import Category, Product, Shop
from .seed_lists import get_default_seed_id, load_seed_lists
from .shop_seed_data import load_shop_collections
from .signup_setup import (
    SIGNUP_SETUP_KEY, in_signup_setup, is_signup_founder, setup_finish_destination,
    setup_redirect,
)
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
        if key not in {"csrfmiddlewaretoken", "action", "confirm_choices"}
    }


def load_draft(request, step):
    data = QueryDict("", mutable=True)
    for key, values in request.session.get(draft_key(request.family, step), {}).items():
        data.setlist(key, values)
    return data


def catalogue_context(request, draft=None):
    return {
        "catalogue_config": {
            "draft": {key: draft.getlist(key) for key in draft} if draft is not None else {},
            "hasDraft": draft_key(request.family, "catalogue") in request.session,
            "urls": {step: reverse(f"starter_{step}", kwargs={"family_slug": request.family.slug})
                     for step in ("welcome", "categories", "products")},
            "csrf": get_token(request),
            "labels": {key: t(f"starter.{key}") for key in (
                "choose_category", "change_category", "select_categories_page",
                "deselect_categories_page", "select_products_page", "deselect_products_page",
                "select_products_category", "deselect_products_category",
                "select_products_no_category", "deselect_products_no_category",
                "unsaved_exit", "draft_error", "dataset_change",
                "custom_categories", "another_custom_category", "invalid_custom_category",
            )},
        },
        "starter_choices_version": sha256(
            Path(finders.find("shopping_list/starter_catalogue.js")).read_bytes()
        ).hexdigest()[:12],
    }


@method_decorator(login_required, name="dispatch")
class StarterWelcomeView(FamilyMembershipRequiredMixin, View):
    def get(self, request, *args, **kwargs):
        if not can_import_shops(request.user, request.family):
            raise PermissionDenied
        return render(request, "shopping_list/starter_welcome.html",
                      {**catalogue_context(request, load_draft(request, "catalogue")),
                       "signup_setup": in_signup_setup(request)})


@method_decorator(login_required, name="dispatch")
class StarterFinishSignupView(FamilyMembershipRequiredMixin, View):
    def post(self, request, *args, **kwargs):
        if is_signup_founder(request):
            request.session.pop(SIGNUP_SETUP_KEY, None)
        return redirect("shopping_list", family_slug=request.family.slug)


@method_decorator(login_required, name="dispatch")
class StarterSkipView(FamilyMembershipRequiredMixin, View):
    def show(self, request, step):
        if step not in ("products", "shops"):
            raise Http404("No such setup step.")
        permitted = (can_import_products(request.user, request.family)
                     if step == "products" else can_import_shops(request.user, request.family))
        if not permitted:
            raise PermissionDenied
        if step == "products":
            return setup_redirect(request, "starter_products")
        if request.method == "POST":
            if request.POST.get("action") != "confirm":
                return HttpResponseBadRequest("Unknown skip action.")
            return setup_redirect(request, setup_finish_destination(request))
        return render(request, "shopping_list/starter_skip.html", {
            "step": step, "signup_setup": in_signup_setup(request),
        })

    def get(self, request, step, *args, **kwargs):
        return self.show(request, step)

    def post(self, request, step, *args, **kwargs):
        return self.show(request, step)


@method_decorator(login_required, name="dispatch")
class StarterCategoriesView(FamilyMembershipRequiredMixin, View):
    template_name = "shopping_list/starter_categories.html"
    products_page = False

    def get(self, request, *args, **kwargs):
        return self.show(request)

    def post(self, request, *args, **kwargs):
        return self.show(request)

    def show(self, request):
        if not can_import_products(request.user, request.family):
            raise PermissionDenied
        seeds = load_seed_lists()
        draft = load_draft(request, "catalogue")
        seed_id = draft.get("seed") or get_default_seed_id(seeds, request.family)
        if not self.products_page:
            seed_id = request.POST.get("seed", seed_id) if request.method == "POST" else seed_id
        if seed_id not in seeds:
            raise Http404("No such seed list.")
        if draft.get("seed") != seed_id:
            draft = QueryDict("", mutable=True)
        draft["seed"] = seed_id
        error = None
        categories, product_index = [], {}
        for index, category in enumerate(seeds[seed_id]["categories"]):
            entry = {"id": str(index), "name": category["name"], "products": []}
            for name in category["products"]:
                product = {"id": str(len(product_index)), "name": name,
                           "source": f"adopted:{index}"}
                product_index[product["id"]] = product
                entry["products"].append(product)
            categories.append(entry)
        can_manage_categories = is_family_admin(request)
        if request.method == "POST":
            action = request.POST.get("action", "")
            if action == "discard":
                request.session.pop(draft_key(request.family, "catalogue"), None)
                return HttpResponse(status=204)
            allowed = {"back", "finish", "skip_products"} if self.products_page else {"back", "next", "dataset"}
            if action not in allowed:
                return HttpResponseBadRequest("Unknown setup action.")
            try:
                if self.products_page:
                    selected = request.POST.getlist("products")
                    if not set(selected) <= product_index.keys():
                        raise ValidationError(t("starter.invalid_selection"))
                    valid_destinations = catalogue_destinations(draft, categories)
                    draft.setlist("products", selected)
                    for product in product_index.values():
                        key = f'destination_{product["id"]}'
                        if key in request.POST:
                            if request.POST[key] and request.POST[key] not in valid_destinations:
                                raise ValidationError(t("starter.invalid_selection"))
                            draft[key] = request.POST[key]
                elif action != "dataset":
                    adopted = request.POST.getlist("adopted")
                    custom = [name.strip() for name in request.POST.get("custom_categories", "").splitlines()
                              if name.strip()]
                    available = [
                        name.strip() for name in request.POST.get(
                            "custom_category_names", request.POST.get("custom_categories", ""),
                        ).splitlines() if name.strip()
                    ]
                    if not set(adopted) <= {entry["id"] for entry in categories}:
                        raise ValidationError(t("starter.invalid_selection"))
                    if not can_manage_categories and (adopted or available):
                        raise PermissionDenied
                    names = custom + [entry["name"] for entry in categories if entry["id"] in adopted]
                    if (not set(custom) <= set(available)
                            or any(len(name) > 50 for name in available)
                            or len({name.casefold() for name in available}) != len(available)
                            or len({name.casefold() for name in names}) != len(names)):
                        raise ValidationError(t("starter.invalid_selection"))
                    draft.setlist("adopted", adopted)
                    draft["custom_categories"] = "\n".join(custom)
                    draft["custom_category_names"] = "\n".join(available)
                destinations = catalogue_destinations(draft, categories)
                for product in product_index.values():
                    key = f'destination_{product["id"]}'
                    # Removed destinations become uncategorised, without changing ticks.
                    if key in draft and draft[key] not in destinations:
                        draft[key] = ""
                request.session[draft_key(request.family, "catalogue")] = {
                    key: draft.getlist(key) for key in draft
                }
                if not self.products_page or action == "back":
                    destination = ("starter_categories" if self.products_page else
                                   "starter_welcome" if action == "back" else
                                   "starter_categories" if action == "dataset" else "starter_products")
                    return setup_redirect(request, destination)
                if request.POST.get("confirm_choices") != "1":
                    raise ValidationError(t("starter.confirm_choices_required"), code="confirmation_required")
                assignments = {
                    product_index[product_id]["name"]: destinations.get(
                        draft.get(f"destination_{product_id}", product_index[product_id]["source"]),
                        CategoryDestination("none", ""),
                    ) for product_id in draft.getlist("products")
                } if action == "finish" else {}
                result = import_products(
                    request.user, request.family, seed_id,
                    [entry["name"] for entry in categories if entry["id"] in draft.getlist("adopted")],
                    draft.get("custom_categories", "").splitlines(), assignments,
                )
            except ValidationError as exc:
                if not self.products_page:
                    draft.setlist("adopted", request.POST.getlist("adopted"))
                    draft["custom_categories"] = request.POST.get("custom_categories", "")
                    draft["custom_category_names"] = request.POST.get(
                        "custom_category_names", request.POST.get("custom_categories", ""),
                    )
                error = (
                    t("category_seed.admin_required")
                    if getattr(exc, "code", None) == "category_admin_required"
                    else t("starter.confirm_choices_required")
                    if getattr(exc, "code", None) == "confirmation_required"
                    else t("starter.invalid_selection")
                )
            else:
                request.session[review_key(request.family)] = [product.pk for product in result.created]
                request.session.pop(draft_key(request.family, "catalogue"), None)
                return setup_redirect(request, "starter_shops")
        destinations = catalogue_destinations(draft, categories)
        groups = [{"key": key, "name": destination.key, "products": []}
                  for key, destination in destinations.items()]
        groups.append({"key": "", "name": t("starter.no_category"), "products": []})
        group_index = {group["key"]: group for group in groups}
        for product in product_index.values():
            value = draft.get(f'destination_{product["id"]}', product["source"])
            product["destination"] = value if value in destinations else ""
            product["selected"] = product["id"] in draft.getlist("products")
            group_index[product["destination"]]["products"].append(product)
        return render(request, self.template_name, {
            "seeds": seeds, "seed_id": seed_id, "categories": categories,
            "groups": groups, "error": error,
            "can_manage_categories": can_manage_categories,
            "adopted": draft.getlist("adopted"),
            "custom_categories": draft.get("custom_categories", ""),
            "custom_category_names": draft.get(
                "custom_category_names", draft.get("custom_categories", ""),
            ),
            **catalogue_context(request, draft),
        }, status=400 if error else 200)


def catalogue_destinations(draft, categories):
    destinations = {
        f'adopted:{entry["id"]}': CategoryDestination("adopted", entry["name"])
        for entry in categories if entry["id"] in draft.getlist("adopted")
    }
    destinations.update({
        f"new:{name}": CategoryDestination("new", name)
        for name in draft.get("custom_categories", "").splitlines() if name
    })
    return destinations


@method_decorator(login_required, name="dispatch")
class StarterProductsView(StarterCategoriesView):
    template_name = "shopping_list/starter_products.html"
    products_page = True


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
            has_choices = bool(request.POST.getlist("shops"))
            if wizard and (action == "skip" or (action in ("back", "next") and not has_choices)):
                save_draft(request, "shops")
                if action == "skip":
                    return setup_redirect(request, "starter_skip", step="shops")
                destination = ("starter_products" if action == "back"
                               else setup_finish_destination(request))
                return setup_redirect(request, destination)
            if action != "import" and not (wizard and action in ("back", "next")):
                return HttpResponseBadRequest("Unknown setup action.")
            if wizard and action in ("back", "next") and request.POST.get("confirm_choices") != "1":
                error = t("starter.confirm_choices_required")
        if request.method == "POST" and not error:
            try:
                import_shops(request.user, request.family, collection_id,
                             request.POST.getlist("shops"))
            except ValidationError:
                error = t("starter.invalid_shops")
            else:
                if wizard:
                    request.session.pop(draft_key(request.family, "shops"), None)
                destination = ("starter_products" if wizard and action == "back" else
                               "starter_usual_shops" if wizard else "shop_list")
                return setup_redirect(request, destination)
        return render(request, "shopping_list/starter_shops.html", {
            "collections": collections, "collection_id": collection_id,
            "groups": groups, "error": error, "wizard": wizard,
            "selected": data.getlist("shops"), "signup_setup": in_signup_setup(request),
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
        if request.method == "POST":
            action = request.POST.get("action", "apply")
            if action not in ("apply", "back", "next"):
                return HttpResponseBadRequest("Unknown setup action.")
            destinations = {"apply": "starter_usual_shops", "back": "starter_shops",
                            "next": setup_finish_destination(request)}
            if action in ("back", "next") and not request.POST.getlist("categories"):
                return setup_redirect(request, destinations[action])
            valid = form.is_valid()
            if action in ("back", "next") and request.POST.get("confirm_choices") != "1":
                form.add_error(None, t("starter.confirm_choices_required"))
            elif valid:
                form.cleaned_data["categories"].update(usual_shop=form.cleaned_data["shop"])
                return setup_redirect(request, destinations[action])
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
            "signup_setup": in_signup_setup(request),
            "suggested_ids": suggested_ids,
            "suggestion_form": suggestion_form,
            "categories": Category.objects.filter(
                family=request.family, current=True,
            ).select_related("usual_shop").order_by("category_name"),
        }, status=400 if request.method == "POST" and form.errors else 200)
