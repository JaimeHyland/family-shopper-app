from . import catalogue_views, family_login_views, invitation_views, views, starter_views
from .seed_views import CategorySeedListView, SeedListView
from django.urls import path


urlpatterns = [
    path('login/', family_login_views.FamilyLoginView.as_view(), name='family_login'), # noqa
    path('shopping-list/', views.ShoppingListView.as_view(), name='shopping_list'), # noqa
    path('seed-lists/', SeedListView.as_view(), name='seed_lists'),
    path('starter/', starter_views.StarterWelcomeView.as_view(), name='starter_welcome'),
    path('starter/invite/', invitation_views.InviteMemberView.as_view(), name='starter_invite'),
    path('starter/finish/', starter_views.StarterFinishSignupView.as_view(), name='starter_finish_signup'),
    path('starter/categories/', starter_views.StarterCategoriesView.as_view(), name='starter_categories'),
    path('starter/skip/<str:step>/', starter_views.StarterSkipView.as_view(), name='starter_skip'),
    path('starter/products/', starter_views.StarterProductsView.as_view(), name='starter_products'),
    path('starter/review/', starter_views.StarterReviewView.as_view(), name='starter_review'),
    path('starter/shops/', starter_views.StarterShopsView.as_view(), name='starter_shops'),
    path('starter/usual-shops/', starter_views.StarterUsualShopsView.as_view(), name='starter_usual_shops'),
    path('shop-seed-list/', starter_views.StarterShopsView.as_view(), name='shop_seed_list'),
    path('list-item-<slug:slug>/', views.ListItemView.as_view(), name='list_item'),  # noqa
    path('add-to-shopping-list/', views.AddToShoppingListView.as_view(), name='add_to_shopping_list'),  # noqa
    path('resolve-shopping-list-duplicate/', views.ResolveShoppingListDuplicateView.as_view(), name='resolve_shopping_list_duplicate'),  # noqa
    path('dismiss-shopping-list-duplicate/', views.DismissShoppingListDuplicateView.as_view(), name='dismiss_shopping_list_duplicate'),  # noqa
    path('close-shopping-list/', views.CloseShoppingListView.as_view(), name='close_shopping_list'),  # noqa
    path('dismiss-shopping-list-completion/', views.DismissShoppingListCompletionView.as_view(), name='dismiss_shopping_list_completion'),  # noqa
    path('products/', views.ProductListView.as_view(), name='product_list'),
    path('products/<slug:slug>/', views.ProductView.as_view(), name='product_detail'), # noqa
    path('products/<slug:slug>/delete/', views.ProductDeleteView.as_view(), name='product_delete'), # noqa
    path('add-product/', views.AddProductView.as_view(), name='add_product'),
    path('shops/', views.ShopListView.as_view(), name='shop_list'),
    path('shops/<slug:slug>/', catalogue_views.ShopView.as_view(), name='shop_detail'), # noqa
    path('shops/<slug:slug>/delete/', views.ShopDeleteView.as_view(), name='shop_delete'), # noqa
    path('add-shop/', catalogue_views.AddShopView.as_view(), name='add_shop'),
    path('categories/', views.CategoryListView.as_view(), name='category_list'), # noqa
    path('category-seed-list/', CategorySeedListView.as_view(), name='category_seed_list'),
    path('categories/<slug:slug>/', catalogue_views.CategoryView.as_view(), name='category_detail'), # noqa
    path('categories/<slug:slug>/delete/', views.CategoryDeleteView.as_view(), name='category_delete'), # noqa
    path('add-category/', catalogue_views.AddCategoryView.as_view(), name='add_category'), # noqa
    path('members/', views.FamilyMembersView.as_view(), name='family_members'), # noqa
    path('members/invite/', invitation_views.InviteMemberView.as_view(), name='invite_member'), # noqa
]
