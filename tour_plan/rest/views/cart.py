from django.db.models import Q
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.permissions import AllowAny

from tour_plan.models import CartItem
from tour_plan.inventory import delete_cart_item, expire_carts
from tour_plan.rest.serializers.cart import CartItemSerializer


def accessible_carts(request):
    # Guest cart IDs remain usable when a visitor signs in before checkout.
    owner = Q(user__isnull=True)
    if request.user.is_authenticated:
        owner |= Q(user=request.user)
    return CartItem.objects.filter(owner)


class CartItemListCreateAPIView(ListCreateAPIView):
    serializer_class = CartItemSerializer

    def get_permissions(self):
        if self.request.method == "POST":
            return [AllowAny()]
        return [AllowAny()]

    def get_queryset(self):
        expire_carts()
        cart_ids = self.request.query_params.get("cart_ids")

        if cart_ids is None:
            raise ValidationError({"cart_ids": "This query parameter is required."})
        if not cart_ids.strip():
            return CartItem.objects.none()

        try:
            cart_ids = [int(cid) for cid in cart_ids.split(",")]
        except ValueError:
            raise ValidationError(
                {"cart_ids": "cart_ids must be a comma-separated list of integers."}
            )

        return accessible_carts(self.request).filter(id__in=cart_ids).order_by("id")

    def perform_create(self, serializer):
        if self.request.user.is_authenticated:
            serializer.save(user=self.request.user)
        else:
            serializer.save()


class CartItemRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    serializer_class = CartItemSerializer
    queryset = CartItem.objects.filter()
    def get_permissions(self):
        return [AllowAny()]

    def get_queryset(self):
        expire_carts()
        return accessible_carts(self.request)

    def perform_destroy(self, instance):
        delete_cart_item(instance)
