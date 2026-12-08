import json
import logging
import re
import threading

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string
from phonenumber_field.serializerfields import PhoneNumberField
from rest_framework import serializers

from core.models import GuestUser, User
from tour_plan import inventory
from tour_plan.models import Booking, BookingItem
from tour_plan.permissions import IsAdmin
from tour_plan.rest.serializers.tour_plan import TourPlanSerializer
from tour_plan.rest.serializers.tour_time import TimeSlotSerializer

logger = logging.getLogger(__name__)


def _format_travelers(raw):
    """Turns traveler_details (list/dict/JSON string) into rows for the email."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return [{"name": raw, "extras": []}] if raw.strip() else []
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return []

    travelers = []
    for entry in raw:
        if isinstance(entry, dict):
            name = entry.get("name") or entry.get("full_name") or "-"
            extras = [
                {"label": str(key).replace("_", " ").capitalize(), "value": value}
                for key, value in entry.items()
                if key not in ("name", "full_name") and value not in (None, "")
            ]
            travelers.append({"name": name, "extras": extras})
        elif entry not in (None, ""):
            travelers.append({"name": str(entry), "extras": []})
    return travelers


def _build_booking_email_context(booking):
    items = BookingItem.objects.filter(booking=booking).select_related(
        "tour_plan", "time_slot"
    ).order_by("id")

    item_rows = []
    for item in items:
        parts = [
            f"{count} {label}"
            for label, count in (
                ("Adults", item.num_adults),
                ("Children", item.num_children),
                ("Youth", item.num_youth),
                ("Infants", item.num_infants),
            )
            if count
        ]
        item_rows.append(
            {
                "tour": str(item.tour_plan),
                "slot": str(item.time_slot),
                "participants": ", ".join(parts) or "-",
                "price": item.item_price,
            }
        )

    guest = getattr(booking, "guest_user", None)
    user = getattr(booking, "user", None)
    customer_name = getattr(guest, "full_name", None)
    if not customer_name and user is not None and hasattr(user, "get_full_name"):
        customer_name = user.get_full_name()
    customer_name = customer_name or booking.email

    country = getattr(guest, "country", None) or getattr(user, "country", None)

    return {
        "booking": booking,
        "items": item_rows,
        "customer_name": customer_name,
        "customer_type": booking.user_type,
        "booked_by_admin": getattr(booking, "booked_by_admin", False),
        "country": country,
        "whatsapp_digits": re.sub(r"\D", "", str(booking.whatsapp)),
        "travelers": _format_travelers(booking.traveler_details),
        "created_at": getattr(booking, "created_at", None),
    }


def _send_booking_notification(booking_id, cancellation=False):
    """Builds and sends the new-booking email. Never raises."""
    try:
        booking = Booking.objects.get(id=booking_id)
        context = _build_booking_email_context(booking)

        text_body = render_to_string("emails/booking_notification.txt", context)
        html_body = render_to_string("emails/booking_notification.html", context)

        if cancellation:
            from django.utils.html import format_html
            details = '\n'.join(f'{item.tour_plan.title}: {item.cancelled_reason}' for item in booking.booking_items.filter(status='cancelled').select_related('tour_plan'))
            text_body = 'Customer cancellation\n' + details + '\n\n' + text_body
            html_body = str(format_html('<h2>Customer cancellation</h2><pre>{}</pre>', details)) + html_body
        email = EmailMultiAlternatives(
            subject=f"{'Booking cancellation' if cancellation else 'New Booking'} #{booking.id} - {context['customer_name']}",
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[settings.BOOKING_NOTIFICATION_EMAIL],
            reply_to=[booking.email],
        )
        email.attach_alternative(html_body, "text/html")
        email.send(fail_silently=False)
    except Exception:
        logger.exception(
            "Failed to send booking notification for booking %s", booking_id
        )


def send_booking_notification(booking_id, cancellation=False):
    # Background thread so the API response isn't delayed by SMTP
    threading.Thread(
        target=_send_booking_notification, args=(booking_id, cancellation), daemon=True
    ).start()


class BookingItemSerializer(serializers.ModelSerializer):
    tour_plan = TourPlanSerializer(read_only=True)
    time_slot = TimeSlotSerializer(read_only=True)

    class Meta:
        model = BookingItem
        fields = "__all__"
        read_only_fields = ["id", "booking", "tour_plan", "time_slot", "item_price", "status", "cancelled_reason", "cancelled_at"]

    def validate(self, attrs):
        inventory.validate_counts(attrs, instance=self.instance)
        return attrs

    def update(self, instance, validated_data):
        return inventory.update_booking_item(instance, validated_data)


class BookingItemCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = BookingItem
        fields = "__all__"
        read_only_fields = ["id", "booking", "item_price", "status", "cancelled_reason", "cancelled_at"]

    def validate(self, attrs):
        inventory.validate_counts(attrs)
        return attrs


class AdminBookingItemCreateSerializer(BookingItemCreateSerializer):
    booking = serializers.PrimaryKeyRelatedField(queryset=Booking.objects.all())

    class Meta(BookingItemCreateSerializer.Meta):
        read_only_fields = ["id", "item_price", "status", "cancelled_reason", "cancelled_at"]

    def create(self, validated_data):
        booking = validated_data.pop("booking")
        return inventory.create_booking_item(booking, validated_data)


class BookingStatusField(serializers.ChoiceField):
    # Accept the dashboard's previous mapping during rollout, and always return
    # the canonical status stored by the model.
    aliases = {
        "open": "processing",
        "in_review": "processing",
        "accepted": "confirmed",
    }

    def to_internal_value(self, data):
        if isinstance(data, str):
            data = self.aliases.get(data, data)
        return super().to_internal_value(data)


class BookingSerializer(serializers.ModelSerializer):
    items = serializers.SerializerMethodField()
    cart_item_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), write_only=True, required=False
    )
    full_name = serializers.CharField(write_only=True, required=False)
    email = serializers.EmailField(required=True, max_length=254)
    whatsapp = PhoneNumberField(
        required=True,
        help_text="WhatsApp number including the international country code.",
    )
    country = serializers.CharField(write_only=True, required=False)
    phone = serializers.CharField(write_only=True, required=False, allow_blank=True)
    book_now = serializers.BooleanField(write_only=True, required=False)
    single_item = BookingItemCreateSerializer(write_only=True, required=False)

    class Meta:
        model = Booking
        fields = "__all__"
        read_only_fields = [
            "id", "user", "guest_user", "user_type", "total_price", "status", "booked_by_admin"
        ]

    def get_items(self, obj):
        return BookingItemSerializer(
            obj.booking_items.order_by("id"), many=True, context=self.context
        ).data

    def validate_email(self, value):
        return value.lower()

    def validate(self, attrs):
        request = self.context["request"]
        is_admin = IsAdmin().has_permission(request, self.context.get("view"))
        errors = {}
        if not request.user.is_authenticated or is_admin:
            for field in ("full_name", "country"):
                if field not in attrs:
                    errors[field] = "This field is required."
        book_now = attrs.get("book_now", bool(attrs.get("single_item")))
        if book_now:
            if not attrs.get("single_item"):
                errors["single_item"] = "This field is required when booking now."
            if attrs.get("cart_item_ids"):
                errors["cart_item_ids"] = "Choose either a single item or cart items."
        else:
            if attrs.get("single_item"):
                errors["book_now"] = "Set book_now to true to book a single item."
            if not request.user.is_authenticated and not attrs.get("cart_item_ids"):
                errors["cart_item_ids"] = "Choose at least one cart item."
        if errors:
            raise serializers.ValidationError(errors)
        attrs["book_now"] = book_now
        return attrs

    def create(self, validated_data):
        inventory.expire_carts()
        with transaction.atomic():
            request = self.context["request"]
            is_admin = IsAdmin().has_permission(request, self.context.get("view"))
            contact_details = {
                "email": validated_data.pop("email"),
                "whatsapp": validated_data.pop("whatsapp"),
            }
            book_now = validated_data.pop("book_now")
            single_item = validated_data.pop("single_item", None)
            cart_item_ids = validated_data.pop("cart_item_ids", None)
            booking_details = {
                **contact_details,
                "traveler_details": validated_data.pop("traveler_details", []),
                "booked_by_admin": bool(is_admin),
            }
            if request.user.is_authenticated and not is_admin:
                customer = request.user
                cart_user = customer
                booking_details.update(user=customer, user_type="user")
            else:
                customer = User.objects.filter(
                    email__iexact=contact_details["email"]
                ).first()
                # An anonymous checkout still owns guest cart rows even when
                # its email happens to match an existing account.
                cart_user = customer if is_admin else None
                if customer is not None:
                    booking_details.update(user=customer, user_type="user")
                else:
                    guest = GuestUser.objects.create(
                        full_name=validated_data.pop("full_name"),
                        email=contact_details["email"],
                        country=validated_data.pop("country"),
                        phone=validated_data.pop("phone", None),
                    )
                    booking_details.update(guest_user=guest, user_type="guest")
            booking = Booking.objects.create(**booking_details)
            booking = inventory.checkout_booking(
                booking,
                single_item=single_item if book_now else None,
                cart_item_ids=None if book_now else cart_item_ids,
                cart_user=cart_user,
            )
            transaction.on_commit(
                lambda booking_id=booking.id: send_booking_notification(booking_id)
            )
            return booking


class BookingItemSerializerForBookinDetails(serializers.ModelSerializer):
    time_slot = TimeSlotSerializer(read_only=True)
    tour_plan = TourPlanSerializer(read_only=True)

    class Meta:
        model = BookingItem
        fields = "__all__"
        read_only_fields = ["id", "booking", "tour_plan", "time_slot", "item_price", "status", "cancelled_reason", "cancelled_at"]


class BookingDetailsSerializer(serializers.ModelSerializer):
    status_logs = serializers.SerializerMethodField()

    def get_status_logs(self, obj):
        from tour_plan.status_history import logs_for
        return logs_for("booking", obj.pk)

    def validate(self, attrs):
        from tour_plan.status_history import validate_reason
        return validate_reason(attrs)

    items = serializers.SerializerMethodField()
    email = serializers.EmailField(required=False, max_length=254)
    whatsapp = PhoneNumberField(required=False)
    status = BookingStatusField(choices=Booking.STATUS_CHOICES, required=False)

    class Meta:
        model = Booking
        fields = "__all__"
        read_only_fields = [
            "id", "user", "guest_user", "user_type", "total_price", "booked_by_admin"
        ]

    def get_items(self, obj):
        return BookingItemSerializerForBookinDetails(
            obj.booking_items.order_by("id"), many=True, context=self.context
        ).data

    def validate_email(self, value):
        return value.lower()

    def update(self, instance, validated_data):
        return inventory.update_booking(instance, validated_data, actor=self.context["request"].user)
