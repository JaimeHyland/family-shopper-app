"""Shop and Category add/edit views."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.decorators import method_decorator
from django.views import View

from utilities.utils import has_family_permission, is_family_admin

from .forms import CategoryForm, ShopForm
from .models import Category, Shop
from .seed_lists import load_seed_lists
from .views import FamilyMembershipRequiredMixin


@method_decorator(login_required, name='dispatch')
class ShopView(FamilyMembershipRequiredMixin, View):
    def get(self, request, *args, **kwargs):
        slug = self.kwargs.get('slug')
        shop = get_object_or_404(Shop, slug=slug, family=request.family)
        form = ShopForm(instance=shop, family=request.family)
        return render(
            request,
            'shopping_list/shop.html',
            {'form': form, 'shop': shop}
        )

    def post(self, request, *args, **kwargs):
        slug = self.kwargs.get('slug')
        shop = get_object_or_404(Shop, slug=slug, family=request.family)
        if not is_family_admin(request):
            raise PermissionDenied
        form = ShopForm(request.POST, instance=shop, family=request.family)
        if form.is_valid():
            form.save()
            return redirect(
                'shop_list', family_slug=request.family.slug,
            )
        return render(
            request,
            'shopping_list/shop.html',
            {'form': form, 'shop': shop}
        )


@method_decorator(login_required, name='dispatch')
class CategoryView(FamilyMembershipRequiredMixin, View):
    def get(self, request, *args, **kwargs):
        slug = self.kwargs.get('slug')
        category = get_object_or_404(
            Category, slug=slug, family=request.family,
        )
        form = CategoryForm(
            instance=category, family=request.family,
            include_usual_shop=is_family_admin(request),
        )
        return render(
            request,
            'shopping_list/category.html',
            {'form': form, 'category': category}
        )

    def post(self, request, *args, **kwargs):
        slug = self.kwargs.get('slug')
        category = get_object_or_404(
            Category, slug=slug, family=request.family,
        )
        if not is_family_admin(request):
            raise PermissionDenied
        form = CategoryForm(
            request.POST, instance=category, family=request.family,
            include_usual_shop=is_family_admin(request),
        )
        if form.is_valid():
            form.save()
            return redirect(
                'category_list', family_slug=request.family.slug,
            )
        return render(
            request,
            'shopping_list/category.html',
            {'form': form, 'category': category}
        )


@method_decorator(login_required, name='dispatch')
class AddShopView(FamilyMembershipRequiredMixin, View):
    def post(self, request, *args, **kwargs):
        if not has_family_permission(request, 'can_add_shops'):
            raise PermissionDenied
        form = ShopForm(request.POST, family=request.family)
        if form.is_valid():
            shop = form.save(commit=False)
            shop.family = request.family
            shop.creator = request.user
            shop.save()
            return redirect(
                'shop_list', family_slug=request.family.slug,
            )
        return render(
            request, 'shopping_list/shop_list.html',
            {
                'shop_list': Shop.objects.filter(
                    family=request.family, current=True,
                ),
                'form': form,
                'empty_shop_form': ShopForm(
                    family=request.family, initial={'type_of_shop': 1},
                ),
            },
        )


@method_decorator(login_required, name='dispatch')
class AddCategoryView(FamilyMembershipRequiredMixin, View):
    def post(self, request, *args, **kwargs):
        if not is_family_admin(request):
            raise PermissionDenied
        form = CategoryForm(request.POST, family=request.family)
        if form.is_valid():
            category = form.save(commit=False)
            category.family = request.family
            category.creator = request.user
            category.save()
            return redirect(
                'category_list', family_slug=request.family.slug,
            )
        return render(
            request, 'shopping_list/category_list.html',
            {
                'category_list': Category.objects.filter(
                    family=request.family, current=True,
                ),
                'form': form,
                'empty_category_form': CategoryForm(family=request.family),
                'seed_collections': load_seed_lists(),
                'can_import_categories': is_family_admin(request),
            },
        )
