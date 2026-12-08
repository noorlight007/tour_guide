from datetime import date, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import GuestUser, User
from tour_plan.models import Booking, BookingItem, CartItem, TimeSlot, TourDate, TourPlan


class BookingInventoryTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create(
            username="admin@example.com", email="admin@example.com", role="ADMIN"
        )
        self.customer = User.objects.create(
            username="member@example.com", email="member@example.com"
        )
        self.tour = TourPlan.objects.create(
            title="Rome tour",
            description="Booking inventory regression tests",
            price_adult=Decimal("10"),
            price_child=Decimal("5"),
            price_infant=Decimal("0"),
            price_youth=Decimal("8"),
            price_student_eu=Decimal("100"),
        )
        self.tour_date = TourDate.objects.create(
            tour_plan=self.tour, date=date(2030, 1, 1)
        )
        self.slot = self.create_slot(time(9))

    def create_slot(self, start_time):
        return TimeSlot.objects.create(
            tour_date=self.tour_date,
            start_time=start_time,
            available_adults=20,
            available_children=20,
            available_infants=20,
            available_youth=20,
            available_student_eu=0,
        )

    def booking_payload(self, **updates):
        payload = {
            "full_name": "Booking Traveler",
            "email": "booking@example.com",
            "whatsapp": "+12025550123",
            "country": "Italy",
            "traveler_details": [],
            "book_now": True,
            "single_item": {
                "tour_plan": self.tour.pk,
                "time_slot": self.slot.pk,
                "num_adults": 2,
            },
        }
        payload.update(updates)
        return payload

    def post_booking(self, payload):
        return self.client.post(reverse("booking-list-create"), payload, format="json")

    def create_booking(self, **counts):
        payload = self.booking_payload()
        payload["single_item"].update(counts)
        response = self.post_booking(payload)
        self.assertEqual(response.status_code, 201, response.data)
        return Booking.objects.get(pk=response.data["id"])

    def create_cart(self, slot=None, **counts):
        response = self.client.post(
            reverse("cart-item-list-create"),
            {
                "tour_plan": self.tour.pk,
                "time_slot": (slot or self.slot).pk,
                "num_adults": 1,
                **counts,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return CartItem.objects.get(pk=response.data["id"])

    def checkout_payload(self, cart_ids, **updates):
        payload = self.booking_payload(book_now=False, cart_item_ids=cart_ids, **updates)
        payload.pop("single_item")
        return payload

    def patch_booking(self, booking, **data):
        return self.client.patch(
            reverse("booking-detail", args=[booking.pk]), data, format="json"
        )

    def assert_available(self, **counts):
        self.slot.refresh_from_db()
        for category, expected in counts.items():
            self.assertEqual(getattr(self.slot, f"available_{category}"), expected)

    def test_book_now_reserves_each_category_and_ignores_client_price_and_student(self):
        booking = self.create_booking(
            num_adults=4,
            num_children=1,
            num_infants=1,
            num_youth=2,
            num_student_eu=2,
            item_price="0.01",
        )

        self.assertEqual(booking.status, "processing")
        self.assertEqual(booking.total_price, Decimal("61"))
        self.assertEqual(booking.booking_items.get().item_price, Decimal("61"))
        self.assert_available(adults=16, children=19, infants=19, youth=18, student_eu=0)

    def test_new_booking_status_is_processing_even_when_client_sends_cancelled(self):
        response = self.post_booking(self.booking_payload(status="cancelled", cancelled_reason="Requested cancellation"))

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], "processing")
        self.assert_available(adults=18)

    def test_book_now_rejects_insufficient_tickets_without_partial_writes(self):
        TimeSlot.objects.filter(pk=self.slot.pk).update(available_adults=1)

        response = self.post_booking(self.booking_payload())

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("Only 1 adult tickets left for this time", str(response.data))
        self.assertEqual(Booking.objects.count(), 0)
        self.assertEqual(BookingItem.objects.count(), 0)
        self.assertEqual(GuestUser.objects.count(), 0)
        self.assert_available(adults=1)

    def test_single_item_categories_are_capped_at_five(self):
        for category in ("adults", "children", "infants", "youth"):
            for count in (-1, 6):
                with self.subTest(category=category, count=count):
                    payload = self.booking_payload()
                    payload["single_item"][f"num_{category}"] = count

                    response = self.post_booking(payload)

                    self.assertEqual(response.status_code, 400, response.data)
                    self.assertEqual(Booking.objects.count(), 0)
                    self.assertEqual(GuestUser.objects.count(), 0)
                    self.assert_available(adults=20, children=20, infants=20, youth=20)

    def test_child_only_booking_is_allowed_and_empty_booking_is_rejected(self):
        booking = self.create_booking(num_adults=0, num_children=2)

        self.assertEqual(booking.total_price, Decimal("10"))
        self.assert_available(adults=20, children=18)
        payload = self.booking_payload()
        payload["single_item"].update(num_adults=0, num_student_eu=2)

        response = self.post_booking(payload)

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(Booking.objects.count(), 1)

    def test_checkout_transfers_cart_holds_without_subtracting_again(self):
        item = self.create_cart(num_adults=4)
        self.assert_available(adults=16)

        response = self.post_booking(self.checkout_payload([item.pk]))

        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(CartItem.objects.filter(pk=item.pk).exists())
        self.assert_available(adults=16)
        booking = Booking.objects.get(pk=response.data["id"])
        self.assertEqual(booking.booking_items.get().num_adults, 4)

    def test_checkout_preserves_cart_item_and_traveler_order(self):
        first = self.create_cart(num_adults=1, num_youth=1, num_children=1, num_infants=1)
        second_slot = self.create_slot(time(11))
        second = self.create_cart(slot=second_slot, num_adults=2)
        travelers = [
            {"name": name}
            for name in (
                "Second adult one", "Second adult two", "First adult", "First youth",
                "First child", "First infant",
            )
        ]

        response = self.post_booking(
            self.checkout_payload([second.pk, first.pk], traveler_details=travelers)
        )

        self.assertEqual(response.status_code, 201, response.data)
        booking = Booking.objects.get(pk=response.data["id"])
        self.assertEqual(booking.traveler_details, travelers)
        self.assertEqual(response.data["traveler_details"], travelers)
        self.assertEqual(
            list(booking.booking_items.order_by("id").values_list("time_slot_id", flat=True)),
            [second_slot.pk, self.slot.pk],
        )
        self.assertEqual(
            [item["time_slot"]["id"] for item in response.data["items"]],
            [second_slot.pk, self.slot.pk],
        )

    def test_checkout_rejects_duplicate_or_missing_cart_ids_atomically(self):
        item = self.create_cart(num_adults=2)
        for cart_ids in ([item.pk, item.pk], [item.pk, item.pk + 100]):
            with self.subTest(cart_ids=cart_ids):
                response = self.post_booking(self.checkout_payload(cart_ids))

                self.assertEqual(response.status_code, 400, response.data)
                self.assertEqual(Booking.objects.count(), 0)
                self.assertEqual(GuestUser.objects.count(), 0)
                self.assertTrue(CartItem.objects.filter(pk=item.pk).exists())
                self.assert_available(adults=18)

    def test_cart_cannot_be_checked_out_twice(self):
        item = self.create_cart(num_adults=2)
        payload = self.checkout_payload([item.pk])
        first = self.post_booking(payload)
        self.assertEqual(first.status_code, 201, first.data)

        response = self.post_booking(payload)

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(Booking.objects.count(), 1)
        self.assert_available(adults=18)

    def test_expired_cart_checkout_releases_hold_and_rejects_booking(self):
        item = self.create_cart(num_adults=2)
        CartItem.objects.filter(pk=item.pk).update(
            created_at=timezone.now() - timedelta(minutes=31)
        )

        response = self.post_booking(self.checkout_payload([item.pk]))

        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(CartItem.objects.filter(pk=item.pk).exists())
        self.assertEqual(Booking.objects.count(), 0)
        self.assertEqual(GuestUser.objects.count(), 0)
        self.assert_available(adults=20)

    def test_guest_email_matching_account_cannot_checkout_that_accounts_cart(self):
        self.client.force_authenticate(user=self.customer)
        item = self.create_cart(num_adults=2)
        self.client.force_authenticate(user=None)

        response = self.post_booking(
            self.checkout_payload([item.pk], email=self.customer.email)
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(Booking.objects.count(), 0)
        self.assertTrue(CartItem.objects.filter(pk=item.pk).exists())
        self.assert_available(adults=18)

    def test_cancel_and_reopen_adjust_inventory_only_once(self):
        booking = self.create_booking(num_adults=4, num_youth=1)
        self.client.force_authenticate(user=self.admin)
        for _ in range(2):
            response = self.patch_booking(booking, status="cancelled", cancelled_reason="Requested cancellation")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["status"], "cancelled")
            self.assert_available(adults=20, youth=20)
        for status in ("processing", "processing", "confirmed"):
            response = self.patch_booking(booking, status=status)
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["status"], status)
            self.assert_available(adults=16, youth=19)

    def test_reopening_without_capacity_keeps_booking_cancelled(self):
        booking = self.create_booking(num_adults=4)
        self.client.force_authenticate(user=self.admin)
        response = self.patch_booking(booking, status="cancelled", cancelled_reason="Requested cancellation")
        self.assertEqual(response.status_code, 200, response.data)
        TimeSlot.objects.filter(pk=self.slot.pk).update(available_adults=1)

        response = self.patch_booking(booking, status="confirmed")

        self.assertEqual(response.status_code, 400, response.data)
        booking.refresh_from_db()
        self.assertEqual(booking.status, "cancelled")
        self.assert_available(adults=1)

    def test_previous_dashboard_statuses_are_normalized(self):
        booking = self.create_booking()
        self.client.force_authenticate(user=self.admin)
        for old, canonical in (
            ("accepted", "confirmed"), ("open", "processing"),
            ("completed", "completed"), ("in_review", "processing"),
        ):
            response = self.patch_booking(booking, status=old)
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["status"], canonical)
            self.assert_available(adults=18)

    def test_status_filters_accept_canonical_and_previous_dashboard_values(self):
        bookings = {
            status: Booking.objects.create(status=status)
            for status in ("processing", "confirmed", "completed", "cancelled")
        }
        self.client.force_authenticate(user=self.admin)
        for value, canonical in (
            ("processing", "processing"), ("confirmed", "confirmed"),
            ("cancelled", "cancelled"), ("open", "processing"),
            ("in_review", "processing"), ("accepted", "confirmed"),
            ("completed", "completed"),
        ):
            with self.subTest(status=value):
                response = self.client.get(reverse("booking-list-create"), {"status": value})

                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual(
                    [booking["id"] for booking in response.data["results"]],
                    [bookings[canonical].pk],
                )
        response = self.client.get(reverse("booking-list-create"), {"status": "invalid"})
        self.assertEqual(response.status_code, 400, response.data)

    def test_admin_item_create_and_delete_recalculate_booking_total(self):
        booking = self.create_booking()
        first = booking.booking_items.get()
        self.client.force_authenticate(user=self.admin)
        response = self.client.post(
            reverse("booking-item-list-create"),
            {
                "booking": booking.pk,
                "tour_plan": self.tour.pk,
                "time_slot": self.slot.pk,
                "num_adults": 0,
                "num_children": 2,
                "item_price": "999.00",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        second_id = response.data["id"]
        self.assertEqual(Decimal(response.data["item_price"]), Decimal("10"))
        booking.refresh_from_db()
        self.assertEqual(booking.total_price, Decimal("30"))
        self.assert_available(adults=18, children=18)

        response = self.client.delete(reverse("booking-item-details", args=[first.pk]))

        self.assertEqual(response.status_code, 204)
        booking.refresh_from_db()
        self.assertEqual(booking.total_price, Decimal("10"))
        self.assert_available(adults=20, children=18)

        response = self.client.delete(reverse("booking-item-details", args=[second_id]))

        self.assertEqual(response.status_code, 204)
        booking.refresh_from_db()
        self.assertEqual(booking.total_price, Decimal("0"))
        self.assert_available(adults=20, children=20)

    def test_admin_count_edit_returns_difference_and_ignores_client_price(self):
        booking = self.create_booking(num_adults=3, num_children=2, num_youth=2, num_infants=1)
        item = booking.booking_items.get()
        self.client.force_authenticate(user=self.admin)

        response = self.client.patch(
            reverse("booking-item-details", args=[item.pk]),
            {"num_adults": 1, "num_children": 1, "num_youth": 1, "num_infants": 0, "item_price": "0.01"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        item.refresh_from_db()
        booking.refresh_from_db()
        self.assertEqual(item.item_price, Decimal("23"))
        self.assertEqual(booking.total_price, Decimal("23"))
        self.assert_available(adults=19, children=19, youth=19, infants=20)

    def test_admin_item_create_and_update_enforce_category_limit(self):
        booking = self.create_booking()
        item = booking.booking_items.get()
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            reverse("booking-item-list-create"),
            {"booking": booking.pk, "tour_plan": self.tour.pk, "time_slot": self.slot.pk, "num_adults": 6},
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        response = self.client.patch(
            reverse("booking-item-details", args=[item.pk]), {"num_youth": 6}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(BookingItem.objects.count(), 1)
        self.assert_available(adults=18, youth=20)

    def test_editing_and_deleting_cancelled_items_does_not_release_twice(self):
        booking = self.create_booking(num_adults=3)
        item = booking.booking_items.get()
        self.client.force_authenticate(user=self.admin)
        response = self.patch_booking(booking, status="cancelled", cancelled_reason="Requested cancellation")
        self.assertEqual(response.status_code, 200, response.data)

        response = self.client.patch(
            reverse("booking-item-details", args=[item.pk]), {"num_adults": 1}, format="json"
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assert_available(adults=20)
        response = self.client.delete(reverse("booking-item-details", args=[item.pk]))
        self.assertEqual(response.status_code, 204)
        booking.refresh_from_db()
        self.assertEqual(booking.total_price, Decimal("0"))
        self.assert_available(adults=20)

    def test_deleting_booking_returns_all_held_tickets(self):
        booking = self.create_booking(num_adults=3, num_youth=2)
        self.client.force_authenticate(user=self.admin)

        response = self.client.delete(reverse("booking-detail", args=[booking.pk]))

        self.assertEqual(response.status_code, 204)
        self.assertEqual(Booking.objects.count(), 0)
        self.assertEqual(BookingItem.objects.count(), 0)
        self.assert_available(adults=20, youth=20)

    def test_customers_cannot_mutate_bookings_or_booking_items(self):
        self.client.force_authenticate(user=self.customer)
        booking = self.create_booking()
        item = booking.booking_items.get()
        booking_url = reverse("booking-detail", args=[booking.pk])
        item_url = reverse("booking-item-details", args=[item.pk])

        for response in (
            self.client.patch(booking_url, {"status": "cancelled"}, format="json"),
            self.client.delete(booking_url),
            self.client.patch(item_url, {"num_adults": 1}, format="json"),
            self.client.delete(item_url),
            self.client.post(reverse("booking-item-list-create"), {}, format="json"),
        ):
            self.assertEqual(response.status_code, 403, response.data)
        self.assert_available(adults=18)
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())
        self.assertTrue(BookingItem.objects.filter(pk=item.pk).exists())

    def test_anonymous_booking_edits_are_denied(self):
        booking = self.create_booking()
        response = self.patch_booking(booking, status="cancelled", cancelled_reason="Requested cancellation")

        self.assertIn(response.status_code, (401, 403), response.data)
        self.assert_available(adults=18)

    def test_staff_member_can_update_travelers_without_changing_inventory(self):
        booking = self.create_booking()
        staff = User.objects.create(
            username="staff@example.com", email="staff@example.com", is_staff=True
        )
        self.client.force_authenticate(user=staff)
        travelers = [{"name": "Remaining traveler"}]

        response = self.patch_booking(booking, traveler_details=travelers)

        self.assertEqual(response.status_code, 200, response.data)
        booking.refresh_from_db()
        self.assertEqual(booking.traveler_details, travelers)
        self.assert_available(adults=18)

    def test_booking_notification_is_registered_only_after_successful_commit(self):
        with patch("tour_plan.rest.serializers.booking.send_booking_notification") as notify:
            with self.captureOnCommitCallbacks(execute=True):
                booking = self.create_booking()
            notify.assert_called_once_with(booking.pk)
            notify.reset_mock()
            TimeSlot.objects.filter(pk=self.slot.pk).update(available_adults=0)
            with self.captureOnCommitCallbacks(execute=True):
                response = self.post_booking(self.booking_payload())
            self.assertEqual(response.status_code, 400, response.data)
            notify.assert_not_called()
