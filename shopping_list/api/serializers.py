from rest_framework import serializers


class ShoppingListItemSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    product_name = serializers.CharField(source="product.product_name", read_only=True)
    quantity_required = serializers.IntegerField(read_only=True)
    quantity_bought = serializers.IntegerField(read_only=True)
    state = serializers.CharField(read_only=True)