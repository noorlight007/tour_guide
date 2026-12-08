from tour_plan.permissions import PanelScope
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.filters import SearchFilter
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated

from tour_plan import inventory
from tour_plan.models import Booking, BookingItem
from tour_plan.permissions import IsAdmin
from tour_plan.rest.filters.bookings import BookingFilter
from tour_plan.rest.serializers.booking import (
    AdminBookingItemCreateSerializer,
    BookingDetailsSerializer,
    BookingItemSerializer,
    BookingSerializer,
)


class BookingListCreateAPIView(ListCreateAPIView):
    serializer_class = BookingSerializer
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = BookingFilter
    search_fields = ["id"]

    def get_permissions(self):
        if self.request.method == "POST":
            return [AllowAny(), PanelScope()]
        return [IsAuthenticated(), PanelScope()]

    def get_queryset(self):
        if IsAdmin().has_permission(self.request, self):
            return Booking.objects.filter().order_by("-created_at")
        return Booking.objects.filter(user=self.request.user).order_by("-created_at")


class BookingRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    serializer_class = BookingDetailsSerializer
    lookup_field = "id"

    def get_permissions(self):
        if self.request.method in ["PUT", "PATCH", "DELETE"]:
            return [IsAdmin()]
        return [IsAuthenticated(), PanelScope()]

    def get_queryset(self):
        if IsAdmin().has_permission(self.request, self):
            return Booking.objects.filter()
        return Booking.objects.filter(user=self.request.user)

    def perform_destroy(self, instance):
        inventory.delete_booking(instance)


class BookingItemListCreate(ListCreateAPIView):
    serializer_class = BookingItemSerializer
    permission_classes = [IsAdmin]
    queryset = BookingItem.objects.filter()

    def get_serializer_class(self):
        if self.request.method == "POST":
            return AdminBookingItemCreateSerializer
        return BookingItemSerializer


class BookingItemDetails(RetrieveUpdateDestroyAPIView):
    serializer_class = BookingItemSerializer
    permission_classes = [IsAdmin]
    lookup_field = "id"
    queryset = BookingItem.objects.filter()

    def perform_destroy(self, instance):
        inventory.delete_booking_item(instance)


from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import serializers


class CancelBookingSerializer(serializers.Serializer):
    item_id = serializers.IntegerField(required=False, allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True, allow_null=True, trim_whitespace=True)

    def validate(self, attrs):
        if not attrs.get('reason'):
            raise serializers.ValidationError({'reason': ['Please tell us why you are cancelling.']})
        if len(attrs['reason']) > 1000:
            raise serializers.ValidationError({'reason': ['Please keep the reason under 1000 characters.']})
        if not attrs.get('item_id'):
            raise serializers.ValidationError({'item_id': ['Choose the tour to cancel.']})
        return attrs


class BookingCancelAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, id):
        from django.shortcuts import get_object_or_404
        from tour_plan.cancellation import cancel_item
        from rest_framework.exceptions import NotFound
        if not Booking.objects.filter(pk=id, user=request.user).exists():
            raise NotFound()
        serializer = CancelBookingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        booking = cancel_item(id, request.user, **serializer.validated_data)
        return Response(BookingDetailsSerializer(booking, context={'request': request}).data)
