from datetime import date, time, timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import User
from tour_plan.models import Booking, CartItem, TimeSlot, TourDate, TourPlan


class CartInventoryTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tour = TourPlan.objects.create(title="Rome", description="Walk", price_adult="10", price_child="5", price_infant="2", price_youth="8", price_student_eu="100")
        day = TourDate.objects.create(tour_plan=self.tour, date=date(2030, 1, 1))
        self.slot = TimeSlot.objects.create(tour_date=day, start_time=time(9), available_adults=10, available_children=10, available_infants=10, available_youth=10)
        self.url = reverse("cart-item-list-create")

    def post_cart(self, **counts):
        return self.client.post(self.url, {"tour_plan": self.tour.pk, "time_slot": self.slot.pk, "num_adults": 2, **counts}, format="json")

    def detail(self, pk):
        return reverse("cart-item-detail", args=[pk])

    def test_add_to_cart_reserves_each_category_and_returns_expiration(self):
        response = self.post_cart(num_children=1, num_infants=1, num_youth=3, num_student_eu=4)
        self.assertEqual(response.status_code, 201, response.data)
        item = CartItem.objects.get(pk=response.data["id"])
        self.assertTrue(item.inventory_reserved)
        self.assertEqual(item.expires_at, item.created_at + timedelta(minutes=30))
        self.assertIn("expires_at", response.data)
        self.assertNotIn("inventory_reserved", response.data)
        self.assertEqual(response.data["item_price"], "51.00")
        self.slot.refresh_from_db()
        self.assertEqual((self.slot.available_adults, self.slot.available_children, self.slot.available_infants, self.slot.available_youth, self.slot.available_student_eu), (8, 9, 9, 7, 0))

    def test_cart_updates_apply_differences_and_deletes_return_tickets_once(self):
        response = self.post_cart()
        url = self.detail(response.data["id"])
        response = self.client.patch(url, {"num_adults": 5, "num_children": 2}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.slot.refresh_from_db()
        self.assertEqual((self.slot.available_adults, self.slot.available_children), (5, 8))
        response = self.client.patch(url, {"num_adults": 1}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.slot.refresh_from_db()
        self.assertEqual((self.slot.available_adults, self.slot.available_children), (9, 8))
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.delete(url).status_code, 404)
        self.slot.refresh_from_db()
        self.assertEqual((self.slot.available_adults, self.slot.available_children), (10, 10))

    def test_insufficient_stock_returns_requested_error_and_rolls_back(self):
        TimeSlot.objects.filter(pk=self.slot.pk).update(available_adults=1)
        response = self.post_cart()
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data, {"non_field_errors": ["Only 1 adult tickets left for this time"]})
        self.assertFalse(CartItem.objects.exists())
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 1)

    def test_failed_increase_keeps_the_existing_hold_and_price(self):
        response = self.post_cart()
        item = CartItem.objects.get(pk=response.data["id"])
        TimeSlot.objects.filter(pk=self.slot.pk).update(available_adults=1)
        response = self.client.patch(self.detail(item.pk), {"num_adults": 4}, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        item.refresh_from_db()
        self.slot.refresh_from_db()
        self.assertEqual(item.num_adults, 2)
        self.assertEqual(item.item_price, 20)
        self.assertEqual(self.slot.available_adults, 1)

    def test_ticket_limits_apply_to_all_categories(self):
        for field in ("num_adults", "num_children", "num_infants", "num_youth"):
            for count in (-1, 6):
                with self.subTest(field=field, count=count):
                    response = self.post_cart(**{field: count})
                    self.assertEqual(response.status_code, 400, response.data)
                    self.assertIn(field, response.data)
        self.assertFalse(CartItem.objects.exists())

    def test_child_only_reservation_is_allowed_but_zero_tickets_are_not(self):
        response = self.post_cart(num_adults=0, num_children=1)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["item_price"], "5.00")
        response = self.post_cart(num_adults=0, num_student_eu=2)
        self.assertEqual(response.status_code, 400, response.data)

    def test_expiry_command_releases_once_and_leaves_unexpired_holds(self):
        old = self.post_cart().data["id"]
        live = self.post_cart(num_adults=3).data["id"]
        CartItem.objects.filter(pk=old).update(created_at=timezone.now() - timedelta(minutes=31))
        output = StringIO()
        call_command("expire_carts", stdout=output)
        call_command("expire_carts", stdout=output)
        self.assertIn("Expired 1 cart item(s).", output.getvalue())
        self.assertIn("Expired 0 cart item(s).", output.getvalue())
        self.assertFalse(CartItem.objects.filter(pk=old).exists())
        self.assertTrue(CartItem.objects.filter(pk=live).exists())
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 7)

    def test_cart_get_omits_expired_and_deleted_ids_and_accepts_empty_ids(self):
        old = self.post_cart().data["id"]
        live = self.post_cart(num_adults=3).data["id"]
        CartItem.objects.filter(pk=old).update(created_at=timezone.now() - timedelta(minutes=31))
        response = self.client.get(self.url, {"cart_ids": f"{old},{live},999999"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([item["id"] for item in response.data["results"]], [live])
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 7)
        response = self.client.get(self.url, {"cart_ids": ""})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 0)

    def test_expired_cart_cannot_be_updated_or_restocked_twice(self):
        old = self.post_cart().data["id"]
        CartItem.objects.filter(pk=old).update(created_at=timezone.now() - timedelta(minutes=30))
        self.assertEqual(self.client.patch(self.detail(old), {"num_adults": 1}, format="json").status_code, 404)
        self.assertEqual(self.client.delete(self.detail(old)).status_code, 404)
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 10)

    def test_expiring_unreserved_legacy_cart_does_not_create_inventory(self):
        old = CartItem.objects.create(tour_plan=self.tour, time_slot=self.slot, num_adults=2)
        CartItem.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(minutes=31))
        call_command("expire_carts", stdout=StringIO())
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 10)

    def test_cannot_reserve_a_time_from_another_tour(self):
        other = TourPlan.objects.create(title="Other", description="Other tour", price_adult="10")
        response = self.client.post(self.url, {"tour_plan": other.pk, "time_slot": self.slot.pk, "num_adults": 1}, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(CartItem.objects.exists())

    def test_registered_carts_are_not_visible_or_editable_by_another_user(self):
        user = User.objects.create_user(email="owner@example.com")
        self.client.force_authenticate(user)
        response = self.post_cart()
        item_id = response.data["id"]
        self.client.force_authenticate(User.objects.create_user(email="other@example.com"))
        self.assertEqual(self.client.patch(self.detail(item_id), {"num_adults": 1}, format="json").status_code, 404)
        self.assertEqual(self.client.delete(self.detail(item_id)).status_code, 404)
        response = self.client.get(self.url, {"cart_ids": item_id})
        self.assertEqual(response.data["count"], 0)

    def test_guest_cart_remains_visible_and_editable_after_signing_in(self):
        response = self.post_cart()
        cart_id = response.data["id"]
        self.client.force_authenticate(User.objects.create_user(email="member@example.com"))
        response = self.client.get(self.url, {"cart_ids": cart_id})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        response = self.client.patch(self.detail(cart_id), {"num_adults": 3}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 7)

    def test_guest_hold_can_be_booked_after_signing_in_without_double_deduction(self):
        cart_id = self.post_cart().data["id"]
        user = User.objects.create_user(email="member@example.com")
        self.client.force_authenticate(user)
        response = self.client.post(reverse("booking-list-create"), {
            "email": user.email, "whatsapp": "+12025550123",
            "cart_item_ids": [cart_id], "traveler_details": [],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(CartItem.objects.filter(pk=cart_id).exists())
        self.assertEqual(Booking.objects.get(pk=response.data["id"]).user_id, user.pk)
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 8)

    def test_moving_a_cart_hold_requires_removing_it_first(self):
        response = self.post_cart()
        new_slot = TimeSlot.objects.create(tour_date=self.slot.tour_date, start_time=time(12), available_adults=10)
        response = self.client.patch(self.detail(response.data["id"]), {"time_slot": new_slot.pk}, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.slot.refresh_from_db()
        new_slot.refresh_from_db()
        self.assertEqual(self.slot.available_adults, 8)
        self.assertEqual(new_slot.available_adults, 10)
