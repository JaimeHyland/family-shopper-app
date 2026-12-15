from django import template
from django.contrib import messages
from shopping_list.models import FamilyMembership
from .i18n_json import t


register = template.Library()


@register.simple_tag
def consume_sign_in_confirmation(request):
    return request.session.pop("show_sign_in_confirmation", False)


@register.simple_tag
def sign_in_memberships(request):
    membership = getattr(request, "navigation_membership", None)
    if membership is not None:
        return [membership]
    return FamilyMembership.objects.filter(user=request.user).select_related("family")


@register.simple_tag
def notify_already_signed_in(request):
    messages.info(request, t("auth.already_signed_in"))
    return ""


NAVIGATION_SECTIONS = {
    "shopping_list": "shopping_list",
    "list_item": "shopping_list",
    "product_list": "product_list",
    "product_detail": "product_list",
    "product_delete": "product_list",
    "add_product": "product_list",
    "seed_lists": "product_list",
    "category_list": "category_list",
    "category_seed_list": "category_list",
    "category_detail": "category_list",
    "category_delete": "category_list",
    "add_category": "category_list",
    "shop_list": "shop_list",
    "shop_detail": "shop_list",
    "shop_delete": "shop_list",
    "add_shop": "shop_list",
    "family_members": "family_members",
    "invite_member": "family_members",
    "family_chooser": "family_chooser",
    "account_change_password": "account_change_password",
    "password_change_done": "account_change_password",
    "force_password_change": "account_change_password",
    "account_logout": "account_logout",
    "account_login": "account_login",
    "family_login": "account_login",
}


@register.simple_tag
def navigation_section(request):
    match = getattr(request, "resolver_match", None)
    return NAVIGATION_SECTIONS.get(match.url_name) if match else None


@register.filter
def member_display_name(user, family):
    """
    The name this user goes by in this family, with a safe fallback for
    historical users whose membership may no longer exist.
    """
    if user is None or family is None:
        return None
    membership = FamilyMembership.objects.filter(
        user=user, family=family,
    ).first()
    if membership is not None:
        return membership.display_name
    return user.get_full_name() or t("identity.member")


@register.filter
def logged_in_identity(user, request=None):
    """
    What to show for "You are logged in as ..." (and anywhere else the
    CURRENTLY logged-in user's own identity is surfaced): always
    "<display_name> (<family name>)", resolved fresh from this user's
    FamilyMembership and the corresponding Family record -- never a
    separately stored/cached combined string. This applies uniformly to
    EVERY account, including "Option A" (email-based) accounts with a
    real, self-chosen Django username: that technical username remains
    the authentication identifier, but is never the human-facing
    identity shown to the person themselves, exactly as for any other
    member.
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return None

    family = getattr(request, "family", None) if request else None
    membership = getattr(request, "navigation_membership", None)
    if membership is None and family is not None:
        membership = FamilyMembership.objects.filter(
            user=user, family=family,
        ).select_related("family").first()
    if membership is None:
        membership = FamilyMembership.objects.filter(
            user=user,
        ).select_related("family").first()

    if membership is not None:
        return f"{membership.display_name} ({membership.family.name})"
    # No membership at all (e.g. a Django-only superuser, or an
    # orphaned account) -- never fall back to the raw username.
    return "your account"
