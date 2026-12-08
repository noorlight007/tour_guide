"""Atomic inventory operations shared by carts, checkout, and admin edits.

Lock bookings first (when present), then slots in primary-key order, then cart
rows. All availability changes happen while holding the corresponding slot lock.
"""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from tour_plan.models import Booking, BookingItem, CartItem, TimeSlot, TourDate

TICKET_CATEGORIES = ("adults", "children", "infants", "youth")
TICKET_LABELS = {"adults": "adult", "children": "child", "infants": "infant", "youth": "youth"}
CART_HOLD_DURATION = timedelta(minutes=30)


def _counts(data, instance=None):
    return {
        category: data.get(f"num_{category}", getattr(instance, f"num_{category}", 0))
        for category in TICKET_CATEGORIES
    }


def validate_counts(data, instance=None):
    counts = _counts(data, instance)
    errors = {
        f"num_{category}": ["Must be an integer between 0 and 5."]
        for category, count in counts.items()
        if not isinstance(count, int) or isinstance(count, bool) or not 0 <= count <= 5
    }
    if errors:
        raise ValidationError(errors)
    if not any(counts.values()):
        raise ValidationError({"non_field_errors": ["Select at least one ticket."]})
    return data


def _locked_slots(ids):
    ids = set(ids)
    date_ids = TimeSlot.objects.filter(pk__in=ids).values_list("tour_date_id", flat=True)
    list(TourDate.objects.select_for_update().filter(pk__in=date_ids).order_by("pk"))
    slots = {
        slot.pk: slot
        for slot in TimeSlot.objects.select_for_update(of=("self",)).select_related("tour_date").filter(
            pk__in=ids
        ).order_by("pk")
    }
    if len(slots) != len(ids):
        raise ValidationError({"time_slot": ["Selected time slot no longer exists."]})
    return slots


def _adjust(slots, deltas):
    """Positive deltas reserve tickets; negative deltas return them."""
    for slot_id in sorted(deltas):
        slot = slots[slot_id]
        if any(count > 0 for count in deltas[slot_id].values()):
            check_available(slot)
        for category, count in deltas[slot_id].items():
            available = getattr(slot, f"available_{category}")
            if count > available:
                raise ValidationError({
                    "non_field_errors": [
                        f"Only {available} {TICKET_LABELS[category]} tickets left for this time"
                    ]
                })
            setattr(slot, f"available_{category}", available - count)
        slot.save(update_fields=[*(f"available_{category}" for category in TICKET_CATEGORIES), "updated_at"])


def _deltas():
    return defaultdict(lambda: defaultdict(int))


def _add_delta(deltas, item, multiplier=1):
    for category in TICKET_CATEGORIES:
        deltas[item.time_slot_id][category] += getattr(item, f"num_{category}") * multiplier


def check_available(slot):
    if not slot.is_active or not slot.tour_date.is_active or slot.sold_out:
        raise ValidationError({"time_slot": ["This time is no longer available."]})


def _check_tour(data, slot):
    check_available(slot)
    if data["tour_plan"].pk != slot.tour_date.tour_plan_id:
        raise ValidationError({"time_slot": ["This time slot belongs to a different tour."]})


def _delete_cart_id(cart_id, *, expired_before=None):
    initial = CartItem.objects.filter(pk=cart_id).values("time_slot_id").first()
    if initial is None:
        return False
    with transaction.atomic():
        slots = _locked_slots([initial["time_slot_id"]])
        item = CartItem.objects.select_for_update().filter(pk=cart_id).first()
        if item is None or (expired_before is not None and item.created_at > expired_before):
            return False
        if item.inventory_reserved:
            deltas = _deltas()
            _add_delta(deltas, item, -1)
            _adjust(slots, deltas)
        item.delete()
        return True


def expire_carts(now=None):
    cutoff = (now or timezone.now()) - CART_HOLD_DURATION
    ids = list(CartItem.objects.filter(created_at__lte=cutoff).values_list("pk", flat=True))
    return sum(_delete_cart_id(cart_id, expired_before=cutoff) for cart_id in ids)


def create_cart_item(data, *, user=None):
    expire_carts()
    data = dict(data)
    data.pop("inventory_reserved", None)
    validate_counts(data)
    with transaction.atomic():
        slots = _locked_slots([data["time_slot"].pk])
        slot = slots[data["time_slot"].pk]
        _check_tour(data, slot)
        if user is not None and CartItem.objects.filter(
            user=user, tour_plan=data["tour_plan"], time_slot=slot
        ).exists():
            raise ValidationError({"non_field_errors": ["This tour and time are already in your cart."]})
        item = CartItem(user=user, **data)
        deltas = _deltas()
        _add_delta(deltas, item)
        _adjust(slots, deltas)
        item.inventory_reserved = True
        item.save()
        return item


def update_cart_item(instance, data):
    expire_carts()
    with transaction.atomic():
        slots = _locked_slots([instance.time_slot_id])
        item = CartItem.objects.select_for_update().filter(pk=instance.pk).first()
        if item is None:
            raise NotFound("Cart item has expired or was removed.")
        for field in ("tour_plan", "time_slot"):
            if field in data and data[field].pk != getattr(item, f"{field}_id"):
                raise ValidationError({field: ["Remove the cart item before choosing a different tour or time."]})
        check_available(slots[item.time_slot_id])
        validate_counts(data, item)
        old_counts = _counts({}, item) if item.inventory_reserved else dict.fromkeys(TICKET_CATEGORIES, 0)
        new_counts = _counts(data, item)
        deltas = {item.time_slot_id: {
            category: new_counts[category] - old_counts[category]
            for category in TICKET_CATEGORIES
        }}
        _adjust(slots, deltas)
        for field, value in data.items():
            if field not in ("user", "inventory_reserved", "item_price"):
                setattr(item, field, value)
        item.inventory_reserved = True
        item.save()
        return item


def delete_cart_item(instance):
    _delete_cart_id(instance.pk)


def _recalculate_total(booking):
    booking.total_price = booking.booking_items.filter(status="active").aggregate(total=Sum("item_price"))["total"] or Decimal("0")
    booking.save(update_fields=["total_price", "updated_at"])
    return booking


def checkout_booking(booking, *, single_item=None, cart_item_ids=None, cart_user=None):
    with transaction.atomic():
        if single_item is not None:
            data = dict(single_item)
            data.pop("item_price", None)
            data.pop("booking", None)
            validate_counts(data)
            slots = _locked_slots([data["time_slot"].pk])
            _check_tour(data, slots[data["time_slot"].pk])
            item = BookingItem(booking=booking, **data)
            if booking.status != "cancelled":
                deltas = _deltas()
                _add_delta(deltas, item)
                _adjust(slots, deltas)
            item.save()
        else:
            if cart_item_ids is None:
                if cart_user is None:
                    raise ValidationError({"cart_item_ids": ["Select cart items to book."]})
                cart_item_ids = list(CartItem.objects.filter(user=cart_user).order_by("pk").values_list("pk", flat=True))
            if not cart_item_ids or len(set(cart_item_ids)) != len(cart_item_ids):
                raise ValidationError({"cart_item_ids": ["Select one or more distinct cart items."]})
            initial = list(CartItem.objects.filter(pk__in=cart_item_ids).values("pk", "time_slot_id"))
            slots = _locked_slots([row["time_slot_id"] for row in initial])
            carts = {item.pk: item for item in CartItem.objects.select_for_update(of=("self",)).select_related("tour_plan", "time_slot__tour_date").filter(pk__in=cart_item_ids).order_by("pk")}
            if set(carts) != set(cart_item_ids):
                raise ValidationError({"cart_item_ids": ["A cart item has expired or was removed. Refresh your cart."]})
            deltas = _deltas()
            items = []
            for cart_id in cart_item_ids:
                cart = carts[cart_id]
                if cart.expires_at <= timezone.now():
                    raise ValidationError({"cart_item_ids": ["A cart item has expired. Refresh your cart."]})
                if cart.user_id is not None and cart.user_id != (cart_user.pk if cart_user else None):
                    raise ValidationError({"cart_item_ids": ["A selected cart item does not belong to this customer."]})
                validate_counts({}, cart)
                _check_tour({"tour_plan": cart.tour_plan}, slots[cart.time_slot_id])
                if not cart.inventory_reserved and booking.status != "cancelled":
                    _add_delta(deltas, cart)
                elif cart.inventory_reserved and booking.status == "cancelled":
                    _add_delta(deltas, cart, -1)
                item = BookingItem(
                    booking=booking, tour_plan=cart.tour_plan, time_slot=cart.time_slot,
                    **{f"num_{category}": getattr(cart, f"num_{category}") for category in (*TICKET_CATEGORIES, "student_eu")},
                )
                item.item_price = item.calculate_item_price()
                items.append(item)
            _adjust(slots, deltas)
            BookingItem.objects.bulk_create(items)
            # Ownership transfers to the booking; deliberately bypass restocking.
            CartItem.objects.filter(pk__in=cart_item_ids).delete()
        return _recalculate_total(booking)


def create_booking_item(booking, data):
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        data = {key: value for key, value in data.items() if key not in ("booking", "item_price")}
        validate_counts(data)
        slots = _locked_slots([data["time_slot"].pk])
        _check_tour(data, slots[data["time_slot"].pk])
        item = BookingItem(booking=booking, **data)
        if booking.status != "cancelled":
            deltas = _deltas()
            _add_delta(deltas, item)
            _adjust(slots, deltas)
        item.save()
        _recalculate_total(booking)
        return item


def update_booking_item(instance, data):
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=instance.booking_id)
        slots = _locked_slots([instance.time_slot_id])
        item = BookingItem.objects.select_for_update(of=("self",)).select_related("tour_plan").filter(pk=instance.pk).first()
        if item is None:
            raise NotFound("Booking item was removed.")
        for field in ("tour_plan", "time_slot", "booking"):
            if field in data and data[field].pk != getattr(item, f"{field}_id"):
                raise ValidationError({field: ["An existing booking item cannot be moved."]})
        validate_counts(data, item)
        if booking.status != "cancelled" and item.status == "active":
            new_counts, old_counts = _counts(data, item), _counts({}, item)
            _adjust(slots, {item.time_slot_id: {
                category: new_counts[category] - old_counts[category]
                for category in TICKET_CATEGORIES
            }})
        for field, value in data.items():
            if field not in ("booking", "item_price"):
                setattr(item, field, value)
        item.save()
        _recalculate_total(booking)
        return item


def delete_booking_item(instance):
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=instance.booking_id)
        slots = _locked_slots([instance.time_slot_id])
        item = BookingItem.objects.select_for_update().filter(pk=instance.pk).first()
        if item is None:
            return
        if booking.status != "cancelled" and item.status == "active":
            deltas = _deltas()
            _add_delta(deltas, item, -1)
            _adjust(slots, deltas)
        item.delete()
        _recalculate_total(booking)


def update_booking(instance, data, actor=None):
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=instance.pk)
        old_status = booking.status
        new_status = data.get("status", booking.status)
        if (new_status == "cancelled") != (booking.status == "cancelled"):
            initial = list(booking.booking_items.values_list("time_slot_id", flat=True))
            slots = _locked_slots(initial)
            deltas = _deltas()
            for item in booking.booking_items.select_for_update().filter(status="active").order_by("pk"):
                _add_delta(deltas, item, -1 if new_status == "cancelled" else 1)
            _adjust(slots, deltas)
        for field, value in data.items():
            if field not in ("total_price", "user", "guest_user"):
                setattr(booking, field, value)
        booking.save()
        if new_status != old_status:
            from tour_plan.status_history import record_status
            record_status('booking', booking.pk, old_status, new_status, data.get('cancelled_reason'), actor)
        return booking


def delete_booking(instance):
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=instance.pk)
        slots = _locked_slots(booking.booking_items.values_list("time_slot_id", flat=True))
        if booking.status != "cancelled":
            deltas = _deltas()
            for item in booking.booking_items.select_for_update().filter(status="active").order_by("pk"):
                _add_delta(deltas, item, -1)
            _adjust(slots, deltas)
        from tour_plan.models import StatusLog
        StatusLog.objects.filter(entity_type="booking", entity_id=booking.pk).delete()
        booking.delete()
