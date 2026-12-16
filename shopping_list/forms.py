from django import forms
from .models import Product, Shop, Category, FamilyMembership
from .templatetags.i18n_json import t
from django.core.exceptions import ValidationError


def usual_shop_choices(family):
    from .shop_seed_data import load_shop_collections

    candidates = {
        candidate.key: candidate
        for collection in load_shop_collections().values()
        for candidate in collection["candidates"]
    }
    by_identity = {}
    for candidate in candidates.values():
        identity = (candidate.name.casefold(), candidate.address.casefold())
        by_identity.setdefault(identity, []).append(candidate)
    groups = {}
    for shop in Shop.objects.filter(family=family, current=True).order_by("shop_name"):
        candidate = candidates.get(shop.starter_branch_key)
        if candidate is None and shop.address:
            matches = by_identity.get((shop.shop_name.casefold(), shop.address.casefold()), [])
            if len(matches) == 1:
                candidate = matches[0]
        group = (f"{candidate.category} — {candidate.chain}" if candidate
                 else t("starter.manual_shops"))
        label = f"{shop.shop_name} — {shop.address}" if shop.address else shop.shop_name
        groups.setdefault(group, []).append((shop.pk, label))
    return [("", t("product_detail.no_default_shop"))] + list(groups.items())


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = [
            'product_name',
            'category',
            'default_quantity',
            'default_unit',
            'default_shop',
            'notes',
        ]
        widgets = {
            'notes': forms.Textarea(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, family=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.family = family or getattr(self.instance, "family", None)
        if self.family:
            self.instance.family = self.family

        for name, label in (
            ("product_name", "product_detail.product"),
            ("category", "product_detail.category"),
            ("default_quantity", "product_detail.default_quantity"),
            ("default_unit", "product_detail.default_unit"),
            ("default_shop", "product_detail.default_shop"),
            ("notes", "product_detail.notes"),
        ):
            field = self.fields[name]
            field.label = t(label)
            field.widget.attrs["class"] = (
                "form-select" if isinstance(field.widget, forms.Select)
                else "form-control"
            )

        # A category is required for ordinary product creation/editing.
        self.fields["category"].required = True
        self.fields["default_shop"].empty_label = t("product_detail.no_default_shop")

        self.fields["category"].queryset = Category.objects.none()
        self.fields["default_shop"].queryset = Shop.objects.none()

        if self.family:
            self.fields["category"].queryset = Category.objects.filter(
                family=self.family,
            )
            self.fields["default_shop"].queryset = Shop.objects.filter(
                family=self.family,
            )

    def clean_product_name(self):
        product_name = self.cleaned_data.get("product_name")

        if product_name and self.family:
            matching_products = Product.objects.filter(
                family=self.family,
                product_name__iexact=product_name,
                current=True,
            )

            if self.instance.pk:
                matching_products = matching_products.exclude(
                    pk=self.instance.pk,
                )

            if matching_products.exists():
                raise ValidationError(
                    "A current product with this name already exists "
                    "for this family."
                )

        return product_name


class ShopForm(forms.ModelForm):
    class Meta:
        model = Shop
        fields = ['shop_name', 'type_of_shop', 'notes',]
        widgets = {
            'notes': forms.Textarea(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, family=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.family = family or getattr(self.instance, "family", None)
        if self.family:
            self.instance.family = self.family
        self.fields["shop_name"].label = t("catalogue_form.shop_name")
        self.fields["type_of_shop"].label = t("catalogue_form.shop_type")
        self.fields["notes"].label = t("product_detail.notes")
        self.fields["shop_name"].widget.attrs["class"] = "form-control"
        self.fields["type_of_shop"].widget.attrs["class"] = "form-select"

    def clean_shop_name(self):
        shop_name = self.cleaned_data.get("shop_name")

        if shop_name and self.family:
            matching_shops = Shop.objects.filter(
                family=self.family,
                shop_name__iexact=shop_name,
                current=True,
            )

            if self.instance.pk:
                matching_shops = matching_shops.exclude(pk=self.instance.pk)

            if matching_shops.exists():
                raise ValidationError(
                    t("catalogue_form.duplicate_shop"),
                    code="duplicate",
                )

        return shop_name


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ['category_name', 'notes', 'usual_shop']
        widgets = {
            'notes': forms.Textarea(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, family=None, include_usual_shop=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.family = family or getattr(self.instance, "family", None)
        if self.family:
            self.instance.family = self.family
        self.fields["category_name"].label = t("catalogue_form.category_name")
        self.fields["notes"].label = t("product_detail.notes")
        self.fields["category_name"].widget.attrs["class"] = "form-control"
        if include_usual_shop:
            self.fields["usual_shop"] = forms.ModelChoiceField(
                queryset=Shop.objects.filter(family=self.family, current=True),
                required=False, label=t("starter.usual_shop"),
                widget=forms.Select(attrs={"class": "form-select"}),
            )
            self.fields["usual_shop"].choices = usual_shop_choices(self.family)
        else:
            self.fields.pop("usual_shop")

    def clean_category_name(self):
        category_name = self.cleaned_data.get("category_name")

        if category_name and self.family:
            matching_categories = Category.objects.filter(
                family=self.family,
                category_name__iexact=category_name,
                current=True,
            )

            if self.instance.pk:
                matching_categories = matching_categories.exclude(
                    pk=self.instance.pk,
                )

            if matching_categories.exists():
                raise ValidationError(
                    t("catalogue_form.duplicate_category"),
                    code="duplicate",
                )

        return category_name


class MembershipPermissionsForm(forms.ModelForm):
    """Lets a family administrator change one existing member's role and
    six granular permissions. Never creates or removes a membership
    itself (that is handled separately by FamilyMembersView), and never
    touches family/user/display_name."""

    class Meta:
        model = FamilyMembership
        fields = [
            'role',
            'can_add_list', 'can_remove_list',
            'can_add_catalogue', 'can_remove_catalogue',
            'can_add_shops', 'can_remove_shops',
        ]
