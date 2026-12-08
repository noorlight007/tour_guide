from datetime import datetime
from zoneinfo import ZoneInfo
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError, NotFound
from tour_plan import inventory
from tour_plan.models import Booking, BookingItem
from tour_plan.status_history import record_status


def cancel_item(booking_id, user, item_id, reason):
    from tour_plan.rest.serializers.booking import send_booking_notification
    with transaction.atomic():
        booking = Booking.objects.select_for_update().filter(pk=booking_id, user=user).first()
        if booking is None:
            raise NotFound()
        item = BookingItem.objects.filter(pk=item_id, booking=booking).select_related('tour_plan', 'time_slot__tour_date').first()
        if item is None:
            raise ValidationError({'item_id': ['Choose the tour to cancel.']})
        message = None
        if booking.status == 'cancelled' or item.status == 'cancelled':
            message = 'This tour is already cancelled.'
        elif booking.status == 'completed':
            message = 'A completed booking can no longer be cancelled.'
        elif not item.tour_plan.free_cancellation:
            message = 'This tour does not offer free cancellation.'
        else:
            start = datetime.combine(item.time_slot.tour_date.date, item.time_slot.start_time, tzinfo=ZoneInfo('Europe/Rome'))
            if start <= timezone.now():
                message = 'This tour has already started and can no longer be cancelled.'
        if message:
            raise ValidationError({'non_field_errors': [message]})
        slots = inventory._locked_slots([item.time_slot_id])
        deltas = inventory._deltas()
        inventory._add_delta(deltas, item, -1)
        inventory._adjust(slots, deltas)
        item.status = 'cancelled'
        item.cancelled_reason = reason
        item.cancelled_at = timezone.now()
        item.save()
        old = booking.status
        if not booking.booking_items.filter(status='active').exists():
            booking.status = 'cancelled'
            booking.cancelled_reason = reason
            booking.save()
        inventory._recalculate_total(booking)
        record_status('booking', booking.pk, old, 'cancelled', reason, user, 'customer')
        transaction.on_commit(lambda: send_booking_notification(booking.pk, cancellation=True))
        return booking
