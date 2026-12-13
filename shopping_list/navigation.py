from .models import FamilyMembership


NAVIGATION_FAMILY_SESSION_KEY = "navigation_family_id"
FAMILY_NAVIGATION_DESTINATIONS = frozenset({
    "shopping_list", "product_list", "category_list", "shop_list",
    "family_members",
})


def navigation_context(request):
    if not getattr(request.user, "is_authenticated", False):
        return {}

    membership = getattr(request, "family_membership", None)
    if membership is None:
        family_id = request.session.get(NAVIGATION_FAMILY_SESSION_KEY)
        if family_id is not None:
            membership = FamilyMembership.objects.select_related("family").filter(
                user=request.user, family_id=family_id,
            ).first()
            if membership is None:
                request.session.pop(NAVIGATION_FAMILY_SESSION_KEY, None)

    request.navigation_membership = membership
    can_manage_family = (
        membership.is_family_admin if membership is not None else
        FamilyMembership.objects.filter(
            user=request.user, role=FamilyMembership.Role.ADMIN,
        ).exists()
    )
    return {
        "navigation_family": membership.family if membership else None,
        "navigation_can_manage_family": can_manage_family,
    }
