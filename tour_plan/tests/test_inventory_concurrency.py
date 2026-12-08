from concurrent.futures import ThreadPoolExecutor
from datetime import date, time, timedelta
from threading import Barrier
from unittest.mock import patch

from django.db import connections
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from tour_plan.inventory import delete_cart_item, expire_carts
from core.models import User
from tour_plan.models import Booking, CartItem, TimeSlot, TourDate, TourPlan


@skipUnlessDBFeature("has_select_for_update")
class InventoryConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.tour = TourPlan.objects.create(title="Rome", description="Walk", price_adult="10")
        day = TourDate.objects.create(tour_plan=self.tour, date=date(2030, 1, 1))
        self.slot = TimeSlot.objects.create(tour_date=day, start_time=time(9), available_adults=5)
        self.cart_payload = {"tour_plan": self.tour.pk, "time_slot": self.slot.pk, "num_adults": 4}

    def parallel(self, *operations):
        barrier = Barrier(len(operations))

        def run(operation):
            connections.close_all()
            try:
                barrier.wait(timeout=10)
                return operation()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(operations)) as executor:
            futures = [executor.submit(run, operation) for operation in operations]
            return [future.result(timeout=25) for future in futures]

    def test_competing_carts_cannot_reserve_the_same_tickets(self):
        def reserve():
            response = APIClient().post(reverse("cart-item-list-create"), self.cart_payload, format="json")
            return response.status_code

        results = self.parallel(reserve, reserve)
        self.assertEqual(sorted(results), [201, 400])
        self.assertEqual(CartItem.objects.count(), 1)
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 1)

    def test_cart_can_only_be_transferred_to_one_booking(self):
        cart_response = APIClient().post(reverse("cart-item-list-create"), self.cart_payload, format="json")
        self.assertEqual(cart_response.status_code, 201, cart_response.data)

        def checkout(email):
            return APIClient().post(reverse("booking-list-create"), {
                "full_name": "Guest Traveler", "email": email, "whatsapp": "+12025550123",
                "country": "Italy", "traveler_details": [],
                "cart_item_ids": [cart_response.data["id"]],
            }, format="json").status_code

        with patch("tour_plan.rest.serializers.booking.send_booking_notification"):
            results = self.parallel(lambda: checkout("one@example.com"), lambda: checkout("two@example.com"))
        self.assertEqual(sorted(results), [201, 400])
        self.assertEqual(Booking.objects.count(), 1)
        self.assertFalse(CartItem.objects.exists())
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 1)

    def test_expiry_and_explicit_delete_return_the_hold_once(self):
        response = APIClient().post(reverse("cart-item-list-create"), self.cart_payload, format="json")
        item = CartItem.objects.get(pk=response.data["id"])
        CartItem.objects.filter(pk=item.pk).update(created_at=timezone.now() - timedelta(minutes=31))
        self.parallel(lambda: delete_cart_item(item), expire_carts)
        self.slot.refresh_from_db()
        self.assertFalse(CartItem.objects.exists())
        self.assertEqual(self.slot.available_adults, 5)

    def test_competing_direct_bookings_cannot_oversell(self):
        def checkout(email):
            return APIClient().post(reverse("booking-list-create"), {
                "full_name": "Guest Traveler", "email": email, "whatsapp": "+12025550123",
                "country": "Italy", "traveler_details": [], "book_now": True,
                "single_item": self.cart_payload,
            }, format="json").status_code

        with patch("tour_plan.rest.serializers.booking.send_booking_notification"):
            results = self.parallel(lambda: checkout("one@example.com"), lambda: checkout("two@example.com"))
        self.assertEqual(sorted(results), [201, 400])
        self.assertEqual(Booking.objects.count(), 1)
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 1)

    def test_concurrent_cancellation_and_reopening_each_adjust_stock_once(self):
        admin = User.objects.create(username="admin@example.com", email="admin@example.com", role="ADMIN")
        with patch("tour_plan.rest.serializers.booking.send_booking_notification"):
            response = APIClient().post(reverse("booking-list-create"), {
                "full_name": "Guest Traveler", "email": "guest@example.com", "whatsapp": "+12025550123",
                "country": "Italy", "traveler_details": [], "book_now": True,
                "single_item": self.cart_payload,
            }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        url = reverse("booking-detail", args=[response.data["id"]])

        def set_status(status):
            client = APIClient()
            client.force_authenticate(admin)
            return client.patch(url, {"status": status, "cancelled_reason": "Requested" if status == "cancelled" else None}, format="json").status_code

        self.assertEqual(self.parallel(lambda: set_status("cancelled"), lambda: set_status("cancelled")), [200, 200])
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 5)
        self.assertEqual(self.parallel(lambda: set_status("confirmed"), lambda: set_status("confirmed")), [200, 200])
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 1)

    def test_simultaneous_customer_cancellations_return_tickets_once(self):
        customer=User.objects.create(username='cancel@example.com',email='cancel@example.com')
        client=APIClient();client.force_authenticate(customer)
        with patch('tour_plan.rest.serializers.booking.send_booking_notification'):
            response=client.post(reverse('booking-list-create'),{'email':customer.email,'whatsapp':'+12025550123','book_now':True,'single_item':self.cart_payload},format='json')
        self.assertEqual(response.status_code,201,response.data)
        booking=Booking.objects.get(pk=response.data['id'])
        item_id=booking.booking_items.get().pk
        def cancel():
            client=APIClient();client.force_authenticate(customer)
            return client.post(reverse('booking-cancel',args=[booking.pk]),{'item_id':item_id,'reason':'Plans changed'},format='json').status_code
        with patch('tour_plan.rest.serializers.booking.send_booking_notification'):
            results=self.parallel(cancel,cancel)
        self.assertEqual(sorted(results),[200,400])
        self.slot.refresh_from_db();self.assertEqual(self.slot.available_adults,5)
