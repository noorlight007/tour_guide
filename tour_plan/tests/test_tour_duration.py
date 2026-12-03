from decimal import Decimal

from django.urls import reverse
from rest_framework.test import APITestCase

from core.models import User
from tour_plan.models import TourPlan


class TourDurationValidationTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create(
            username="duration-admin@example.com", email="duration-admin@example.com",
            is_staff=True,
        )
        self.client.force_authenticate(self.admin)
        self.payload = {"title": "Rome tour", "description": "Walking tour", "price_adult": "25.00"}

    def create_tour(self, **duration):
        response = self.client.post(
            reverse("tour-plan-list-create"), {**self.payload, **duration}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response

    def test_hours_and_legacy_days_are_optional_and_unset_by_default(self):
        response = self.create_tour()

        self.assertIsNone(response.data["duration_hours_min"])
        self.assertIsNone(response.data["duration_hours_max"])
        self.assertIsNone(response.data["duration_days"])
        self.assertIsNone(response.data["duration_label"])

    def test_legacy_days_are_not_converted_to_hours(self):
        response = self.create_tour(duration_days=1)
        tour = TourPlan.objects.get(pk=response.data["id"])

        self.assertEqual(tour.duration_days, 1)
        self.assertIsNone(tour.duration_hours_min)
        self.assertIsNone(tour.duration_hours_max)
        self.assertIsNone(response.data["duration_label"])

    def test_hours_are_persisted_and_readable_on_public_list_and_detail(self):
        created = self.create_tour(duration_hours_min="1.5", duration_hours_max="3.0")
        tour = TourPlan.objects.get(pk=created.data["id"])
        self.assertEqual(tour.duration_hours_min, Decimal("1.5"))
        self.assertEqual(tour.duration_hours_max, Decimal("3.0"))
        self.client.force_authenticate(None)
        for url, is_list in (
            (reverse("tour-plan-list-create"), True),
            (reverse("tour-plan-detail", args=[tour.pk]), False),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200, response.data)
                data = response.data["results"][0] if is_list else response.data
                self.assertEqual(Decimal(data["duration_hours_min"]), Decimal("1.5"))
                self.assertEqual(Decimal(data["duration_hours_max"]), Decimal("3"))
                self.assertEqual(data["duration_label"], "1.5 - 3 hours")

    def test_either_or_both_hours_can_be_null_or_omitted_independently(self):
        for duration in (
            {"duration_hours_min": "2.0"},
            {"duration_hours_max": "4.0"},
            {"duration_hours_min": None, "duration_hours_max": "4.0"},
            {"duration_hours_min": "2.0", "duration_hours_max": None},
            {"duration_hours_min": None, "duration_hours_max": None},
        ):
            with self.subTest(duration=duration):
                response = self.create_tour(**duration)
                self.assertIsNone(response.data["duration_label"])

    def test_nonpositive_hours_have_field_specific_errors_without_writes(self):
        for field in ("duration_hours_min", "duration_hours_max"):
            for value in ("0", "-0.1", "-2.0"):
                with self.subTest(field=field, value=value):
                    response = self.client.post(
                        reverse("tour-plan-list-create"),
                        {**self.payload, field: value}, format="json",
                    )

                    self.assertEqual(response.status_code, 400, response.data)
                    self.assertIn(field, response.data)
                    self.assertIsInstance(response.data[field], list)
                    self.assertFalse(TourPlan.objects.exists())

    def test_decimal_precision_and_bounds_are_enforced_without_rounding(self):
        for field in ("duration_hours_min", "duration_hours_max"):
            for value in ("0.01", "1.25", "1000.0", "NaN", "Infinity", "invalid"):
                with self.subTest(field=field, value=value):
                    response = self.client.post(
                        reverse("tour-plan-list-create"),
                        {**self.payload, field: value}, format="json",
                    )

                    self.assertEqual(response.status_code, 400, response.data)
                    self.assertIn(field, response.data)
                    self.assertFalse(TourPlan.objects.exists())
        response = self.create_tour(duration_hours_min="0.1", duration_hours_max="999.9")
        self.assertEqual(Decimal(response.data["duration_hours_min"]), Decimal("0.1"))
        self.assertEqual(Decimal(response.data["duration_hours_max"]), Decimal("999.9"))

    def test_inverted_range_is_rejected_on_creation(self):
        response = self.client.post(
            reverse("tour-plan-list-create"),
            {**self.payload, "duration_hours_min": "4.0", "duration_hours_max": "2.0"},
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("duration_hours_min", response.data)
        self.assertFalse(TourPlan.objects.exists())

    def test_patch_validates_each_bound_against_the_persisted_other_bound(self):
        created = self.create_tour(duration_hours_min="2.0", duration_hours_max="4.0")
        url = reverse("tour-plan-detail", args=[created.data["id"]])
        for update in ({"duration_hours_min": "5.0"}, {"duration_hours_max": "1.5"}):
            with self.subTest(update=update):
                response = self.client.patch(url, update, format="json")
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn("duration_hours_min", response.data)
                tour = TourPlan.objects.get(pk=created.data["id"])
                self.assertEqual(tour.duration_hours_min, Decimal("2"))
                self.assertEqual(tour.duration_hours_max, Decimal("4"))

        response = self.client.patch(url, {"duration_hours_min": "3.5"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["duration_label"], "3.5 - 4 hours")
        response = self.client.patch(url, {"duration_hours_max": "3.5"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["duration_label"], "3.5 hours")

    def test_patch_can_clear_one_or_both_bounds_and_preserves_unspecified_values(self):
        created = self.create_tour(duration_hours_min="2.0", duration_hours_max="4.0")
        url = reverse("tour-plan-detail", args=[created.data["id"]])

        response = self.client.patch(url, {"title": "Updated tour"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Decimal(response.data["duration_hours_min"]), Decimal("2"))
        self.assertEqual(Decimal(response.data["duration_hours_max"]), Decimal("4"))

        response = self.client.patch(url, {"duration_hours_min": None}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["duration_hours_min"])
        self.assertEqual(Decimal(response.data["duration_hours_max"]), Decimal("4"))
        response = self.client.patch(url, {"duration_hours_max": None}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["duration_hours_max"])
        self.assertIsNone(response.data["duration_label"])
        response = self.client.patch(url, {"duration_hours_min": "1.0"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["duration_hours_max"])

    def test_duration_labels_are_read_only_and_format_decimals_and_singular_hours(self):
        for minimum, maximum, label in (
            ("1.0", "1.0", "1 hour"),
            ("2.0", "2.0", "2 hours"),
            ("1.5", "1.5", "1.5 hours"),
            ("2.0", "3.0", "2 - 3 hours"),
            ("10.0", "12.0", "10 - 12 hours"),
            ("0.1", "0.1", "0.1 hours"),
        ):
            with self.subTest(minimum=minimum, maximum=maximum):
                response = self.create_tour(
                    duration_hours_min=minimum, duration_hours_max=maximum,
                    duration_label="Client supplied label",
                )
                self.assertEqual(response.data["duration_label"], label)


class TourDurationFilterTests(APITestCase):
    def setUp(self):
        self.tours = {}
        for name, minimum, maximum in (
            ("one", "1.0", "1.0"),
            ("short", "2.0", "3.0"),
            ("spanning", "2.0", "8.0"),
            ("middle", "3.0", "6.0"),
            ("long", "6.0", "10.0"),
            ("decimal", "3.1", "3.5"),
            ("six", "6.0", "6.0"),
            ("max_only", None, "8.0"),
            ("min_only", "2.0", None),
            ("unset", None, None),
        ):
            self.tours[name] = TourPlan.objects.create(
                title=name, description="Duration filter fixture", price_adult="25.00",
                duration_days=1, duration_hours_min=minimum, duration_hours_max=maximum,
            )

    def assert_matches(self, query, names):
        response = self.client.get(reverse("tour-plan-list-create"), query)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {tour["id"] for tour in response.data["results"]},
            {self.tours[name].pk for name in names},
        )

    def test_up_to_three_hours_matches_overlapping_ranges_and_inclusive_boundary(self):
        self.assert_matches(
            {"duration_hours_min": "0", "duration_hours_max": "3"},
            ("one", "short", "spanning", "middle"),
        )

    def test_three_to_six_hours_matches_overlap_at_both_boundaries(self):
        self.assert_matches(
            {"duration_hours_min": "3", "duration_hours_max": "6"},
            ("short", "spanning", "middle", "long", "decimal", "six"),
        )

    def test_six_plus_hours_uses_maximum_and_can_match_a_maximum_only_tour(self):
        self.assert_matches(
            {"duration_hours_min": "6"}, ("spanning", "middle", "long", "six", "max_only")
        )

    def test_upper_bound_only_uses_minimum_and_can_match_a_minimum_only_tour(self):
        self.assert_matches(
            {"duration_hours_max": "3"}, ("one", "short", "spanning", "middle", "min_only")
        )

    def test_zero_lower_threshold_is_applied_and_excludes_missing_maximum(self):
        self.assert_matches(
            {"duration_hours_min": "0"},
            ("one", "short", "spanning", "middle", "long", "decimal", "six", "max_only"),
        )
        self.assert_matches({"duration_hours_max": "0"}, ())

    def test_filter_decimal_thresholds_are_not_rounded_to_model_precision(self):
        self.assert_matches(
            {"duration_hours_min": "3.01", "duration_hours_max": "3.09"},
            ("spanning", "middle"),
        )

    def test_unfiltered_listing_includes_unset_and_partial_ranges(self):
        self.assert_matches({}, self.tours)

    def test_legacy_duration_days_filter_remains_available(self):
        TourPlan.objects.filter(pk=self.tours["long"].pk).update(duration_days=3)
        self.assert_matches({"duration_days_min": "2", "duration_days_max": "4"}, ("long",))

    def test_invalid_duration_filter_is_a_field_specific_bad_request(self):
        for field in ("duration_hours_min", "duration_hours_max"):
            with self.subTest(field=field):
                response = self.client.get(reverse("tour-plan-list-create"), {field: "invalid"})
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(field, response.data)
