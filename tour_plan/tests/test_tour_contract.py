from datetime import date, time
from decimal import Decimal
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from core.models import User
from tour_plan.models import (
    Booking, BookingItem, CartItem, Contact, Location, TimeSlot, TourDate, TourPlan,
)


class TourContractTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create(
            username="tour-admin@example.com", email="tour-admin@example.com",
            is_staff=True, role="ADMIN",
        )
        self.client.force_authenticate(self.admin)
        self.payload = {
            "title": "Rome walking tour", "description": "Meet in central Rome",
            "price_adult": "25.00",
        }

    def create_tour(self, **overrides):
        response = self.client.post(
            reverse("tour-plan-list-create"), {**self.payload, **overrides}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response

    def create_slot(self, tour):
        tour_date = TourDate.objects.create(tour_plan=tour, date=date(2030, 1, 1))
        return TimeSlot.objects.create(
            tour_date=tour_date, start_time=time(9), available_adults=10,
            available_children=10, available_infants=10, available_youth=10,
        )

    def test_only_adult_pricing_is_required_and_optional_numbers_default_to_zero(self):
        response = self.create_tour()
        for category in ("child", "infant", "youth", "student_eu"):
            self.assertEqual(Decimal(response.data[f"price_{category}"]), 0)
            self.assertEqual(response.data[f"{category}_age_min"], 0)
            self.assertEqual(response.data[f"{category}_age_max"], 0)
        self.assertEqual(response.data["max_student_eu"], 0)
        self.assertEqual(response.data["locations"], [])
        self.assertEqual(response.data["images"], [])
        self.assertEqual(response.data["contact_person_name"], "")
        self.assertEqual(response.data["contact_person_whatsapp"], "")
        self.assertEqual(response.data["contact_person_email"], "")

    def test_adult_price_is_still_required(self):
        payload = {key: value for key, value in self.payload.items() if key != "price_adult"}
        response = self.client.post(reverse("tour-plan-list-create"), payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("price_adult", response.data)
        self.assertFalse(TourPlan.objects.exists())

    def test_meeting_point_can_be_omitted_preserved_or_explicitly_cleared(self):
        location = Location.objects.create(name="Piazza Venezia", description="By the steps")
        response = self.create_tour(location_ids=[location.pk])
        self.assertEqual(response.data["locations"][0]["name"], location.name)
        self.assertEqual(response.data["locations"][0]["description"], location.description)
        url = reverse("tour-plan-detail", args=[response.data["id"]])

        response = self.client.patch(url, {"title": "Updated tour"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["locations"][0]["id"], location.pk)

        response = self.client.patch(url, {"location_ids": []}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["locations"], [])
        self.create_tour(location_ids=[])

    def test_tour_contact_details_are_readable_and_writable(self):
        contacts = {
            "contact_person_name": "Tour coordinator",
            "contact_person_whatsapp": "+390669821",
            "contact_person_email": "coordinator@example.com",
        }
        response = self.create_tour(**contacts)
        url = reverse("tour-plan-detail", args=[response.data["id"]])
        self.client.force_authenticate(None)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.data)
        for field, value in contacts.items():
            self.assertEqual(response.data[field], value)

    def test_invalid_contact_email_is_rejected_and_legacy_blank_contacts_are_valid(self):
        response = self.client.post(
            reverse("tour-plan-list-create"),
            {**self.payload, "contact_person_email": "not-an-email"}, format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("contact_person_email", response.data)
        self.assertFalse(TourPlan.objects.exists())
        self.create_tour(contact_person_email="")

    def test_time_slot_does_not_require_deprecated_student_capacity(self):
        tour = TourPlan.objects.create(**self.payload)
        tour_date = TourDate.objects.create(tour_plan=tour, date=date(2030, 1, 1))
        response = self.client.post(
            reverse("time-slot-list-create", args=[tour_date.pk]),
            {"start_time": "09:00:00", "available_adults": 20,
             "available_children": 10, "available_infants": 10, "available_youth": 10},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["available_student_eu"], 0)

    def test_legacy_student_values_do_not_affect_prices_or_capacity(self):
        tour = TourPlan.objects.create(
            **self.payload, price_student_eu=Decimal("100"), max_student_eu=5,
        )
        tour.refresh_from_db()
        slot = self.create_slot(tour)
        self.assertTrue(slot.has_availability(adults=1, children=0, infants=0, student_eu=4))
        for model in (CartItem, BookingItem):
            item = model(tour_plan=tour, time_slot=slot, num_adults=1, num_student_eu=4)
            self.assertEqual(item.calculate_item_price(), Decimal("25.00"))

    def test_image_upload_and_nested_tour_image_urls_use_forwarded_https(self):
        with TemporaryDirectory() as media_directory, override_settings(MEDIA_ROOT=media_directory):
            response = self.client.post(
                reverse("image-list-create"),
                {"file": SimpleUploadedFile("tour.jpg", b"tour image", content_type="image/jpeg")},
                format="multipart", HTTP_HOST="api.cityrometickets.com",
                HTTP_X_FORWARDED_PROTO="https",
            )
            self.assertEqual(response.status_code, 201, response.data)
            self.assertTrue(response.data["file"].startswith("https://api.cityrometickets.com/media/"))
            image_id, image_url = response.data["id"], response.data["file"]
            tour_response = self.create_tour(image_ids=[image_id])
            response = self.client.get(
                reverse("tour-plan-detail", args=[tour_response.data["id"]]),
                HTTP_HOST="api.cityrometickets.com", HTTP_X_FORWARDED_PROTO="https",
            )
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["images"][0]["file"], image_url)


class DashboardStatusContractTests(APITestCase):
    def setUp(self):
        admin = User.objects.create(
            username="stats-admin@example.com", email="stats-admin@example.com",
            is_staff=True, role="ADMIN",
        )
        self.client.force_authenticate(admin)
        tour = TourPlan.objects.create(title="Stats tour", description="Tour", price_adult="25.00")
        tour_date = TourDate.objects.create(tour_plan=tour, date=date(2030, 1, 1))
        slot = TimeSlot.objects.create(
            tour_date=tour_date, start_time=time(9), available_adults=10,
            available_children=0, available_infants=0,
        )
        tour.refresh_from_db()
        for booking_status, count in (
            ("completed", 2), ("completed", 1),
            ("processing", 4), ("cancelled", 5),
        ):
            booking = Booking.objects.create(status=booking_status)
            BookingItem.objects.create(
                booking=booking, tour_plan=tour, time_slot=slot,
                num_adults=count,
            )
        Contact.objects.create(first_name="Test", last_name="Contact", email="a@example.com",
                               subject="Question", message="Message", status="completed")

    def test_income_and_completion_stats_count_confirmed_bookings(self):
        response = self.client.get("/api/v1/dashboard")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["total_bookings"], 4)
        self.assertEqual(response.data["completed_bookings"], 2)
        self.assertEqual(response.data["completion_rate"], "50.0%")
        self.assertEqual(response.data["total_income"], Decimal("75.00"))
        self.assertEqual(response.data["total_client_request"], 1)

    def test_status_breakdown_exposes_new_names_and_retains_existing_keys(self):
        response = self.client.get("/api/v1/tour/dashboard/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["bookings"], {
            "processing": 1, "confirmed": 0, "cancelled": 1, "total": 4,
            "pending": 1, "accepted": 0, "completed": 2,
        })
        self.assertEqual(response.data["contacts"]["completed"], 1)
