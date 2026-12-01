from rest_framework import serializers

from tour_plan.models import CartItem
from tour_plan.inventory import create_cart_item, update_cart_item, validate_counts


class CartItemSerializer(serializers.ModelSerializer):
    expires_at = serializers.DateTimeField(read_only=True)

    class Meta:
        model = CartItem
        exclude = ("inventory_reserved",)
        read_only_fields = ("user", "item_price")

    def validate(self, attrs):
        return validate_counts(attrs, self.instance)

    def create(self, validated_data):
        user = validated_data.pop("user", None)
        return create_cart_item(validated_data, user=user)

    def update(self, instance, validated_data):
        return update_cart_item(instance, validated_data)
