from django.shortcuts import get_object_or_404
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
    renderer_classes,
)
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from shopping_list.models import ListItem, ShoppingList
from shopping_list.views import annotate_item_state, get_user_memberships

from .serializers import ShoppingListItemSerializer


@api_view(["GET"])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
@renderer_classes([JSONRenderer])
def family_shopping_list(request, family_slug):
    membership = get_object_or_404(
        get_user_memberships(request.user), family__slug=family_slug,
    )
    items = list(ListItem.objects.filter(
        family=membership.family,
        current=True,
        shopping_list__family=membership.family,
        shopping_list__status=ShoppingList.Status.OPEN,
    ).select_related("product").order_by("product__product_name", "pk"))
    if items:
        annotate_item_state(items, membership.family)
    return Response({"items": ShoppingListItemSerializer(items, many=True).data})