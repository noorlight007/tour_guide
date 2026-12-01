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
            return [AllowAny()]
        return [IsAuthenticated()]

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
        return [IsAuthenticated()]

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
