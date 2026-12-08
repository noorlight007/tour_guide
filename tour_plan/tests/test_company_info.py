from django.urls import reverse
from rest_framework.test import APITestCase

from core.models import User
from tour_plan.models import CompanyInfo


class CompanyInfoTests(APITestCase):
    contact_fields = ("email", "phone", "facebook", "instagram", "tiktok")

    def setUp(self):
        self.url = reverse("company-info")
        self.super_admin = User.objects.create(
            username="settings@example.com",
            email="settings@example.com",
            role="SUPER_ADMIN",
        )
        self.payload = {
            "email": "cityrometickets@gmail.com",
            "phone": "+33 771 104 8902",
            "facebook": "https://facebook.com/cityrome",
            "instagram": "https://instagram.com/cityrome",
            "tiktok": "https://www.tiktok.com/@cityrome",
        }

    def patch(self, values):
        self.client.force_authenticate(self.super_admin)
        return self.client.patch(self.url, values, format="json")

    def test_public_get_returns_empty_object_without_creating_a_row(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {field: response.data[field] for field in self.contact_fields},
            dict.fromkeys(self.contact_fields, ""),
        )
        self.assertIsNone(response.data["updated_at"])
        self.assertNotIn("results", response.data)
        self.assertNotIn("id", response.data)
        self.assertFalse(CompanyInfo.objects.exists())

    def test_public_get_returns_saved_values_as_one_object(self):
        CompanyInfo.objects.create(pk=1, **self.payload)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {field: response.data[field] for field in self.contact_fields}, self.payload
        )
        self.assertTrue(response.data["updated_at"])
        self.assertNotIn("results", response.data)

    def test_patch_requires_exact_settings_super_admin_permission(self):
        customer = User.objects.create(
            username="customer@example.com", email="customer@example.com", role="CUSTOMER"
        )
        admin = User.objects.create(
            username="admin@example.com", email="admin@example.com", role="ADMIN", scopes={}
        )
        staff = User.objects.create(
            username="staff@example.com", email="staff@example.com", is_staff=True, scopes={}
        )
        django_superuser = User.objects.create(
            username="django-superuser@example.com",
            email="django-superuser@example.com",
            is_staff=True, scopes={},
            is_superuser=True,
        )
        for actor in (None, customer, admin, staff, django_superuser):
            with self.subTest(actor=actor):
                self.client.force_authenticate(actor)
                response = self.client.patch(self.url, self.payload, format="json")
                self.assertIn(response.status_code, (401, 403))
                self.assertFalse(CompanyInfo.objects.exists())

        response = self.patch(self.payload)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(CompanyInfo.objects.count(), 1)
        self.assertEqual(CompanyInfo.objects.get().pk, 1)

    def test_partial_patch_creates_then_updates_only_supplied_fields(self):
        response = self.patch({"email": self.payload["email"]})

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["email"], self.payload["email"])
        self.assertEqual(response.data["phone"], "")
        self.assertEqual(response.data["facebook"], "")

        response = self.patch({"phone": self.payload["phone"], "facebook": self.payload["facebook"]})

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["email"], self.payload["email"])
        self.assertEqual(response.data["phone"], self.payload["phone"])
        self.assertEqual(response.data["facebook"], self.payload["facebook"])
        self.assertEqual(response.data["instagram"], "")
        self.assertEqual(CompanyInfo.objects.count(), 1)

    def test_blank_strings_clear_each_value_and_public_read_reflects_save(self):
        CompanyInfo.objects.create(pk=1, **self.payload)

        response = self.patch(dict.fromkeys(self.contact_fields, ""))

        self.assertEqual(response.status_code, 200, response.data)
        self.client.force_authenticate(None)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {field: response.data[field] for field in self.contact_fields},
            dict.fromkeys(self.contact_fields, ""),
        )
        self.assertEqual(CompanyInfo.objects.count(), 1)

    def test_null_is_invalid_for_every_contact_field(self):
        for field in self.contact_fields:
            with self.subTest(field=field):
                response = self.patch({field: None})
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(field, response.data)
                self.assertFalse(CompanyInfo.objects.exists())

    def test_invalid_email_and_long_contact_values_return_field_errors(self):
        invalid_values = {
            "email": ("invalid-email", "a" * 255 + "@example.com"),
            "phone": ("x" * 33,),
            "facebook": ("https://example.com/" + "x" * 500,),
            "instagram": ("https://example.com/" + "x" * 500,),
            "tiktok": ("https://example.com/" + "x" * 500,),
        }
        for field, values in invalid_values.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    response = self.patch({field: value})
                    self.assertEqual(response.status_code, 400, response.data)
                    self.assertIn(field, response.data)
                    self.assertFalse(CompanyInfo.objects.exists())

    def test_social_links_accept_only_http_and_https_urls(self):
        for field in ("facebook", "instagram", "tiktok"):
            for value in (
                "ftp://example.com/profile",
                "javascript:alert(1)",
                "example.com/profile",
                "not a URL",
            ):
                with self.subTest(field=field, value=value):
                    response = self.patch({field: value})
                    self.assertEqual(response.status_code, 400, response.data)
                    self.assertIn(field, response.data)
                    self.assertFalse(CompanyInfo.objects.exists())

        response = self.patch(
            {
                "facebook": "http://facebook.com/cityrome",
                "instagram": "https://instagram.com/cityrome",
                "tiktok": "https://www.tiktok.com/@cityrome",
            }
        )

        self.assertEqual(response.status_code, 200, response.data)

    def test_phone_is_free_text_and_does_not_require_an_international_number(self):
        response = self.patch({"phone": "Call us weekdays: +33 123"})

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["phone"], "Call us weekdays: +33 123")

    def test_failed_patch_preserves_all_existing_values(self):
        CompanyInfo.objects.create(pk=1, **self.payload)

        response = self.patch({"email": "invalid", "phone": "Replacement"})

        self.assertEqual(response.status_code, 400, response.data)
        company = CompanyInfo.objects.get()
        self.assertEqual(company.phone, self.payload["phone"])
        self.assertEqual(company.email, self.payload["email"])

    def test_post_put_and_delete_are_not_allowed(self):
        self.client.force_authenticate(self.super_admin)
        for method in (self.client.post, self.client.put, self.client.delete):
            with self.subTest(method=method.__name__):
                response = method(self.url, self.payload, format="json")
                self.assertEqual(response.status_code, 405, response.data)
                self.assertFalse(CompanyInfo.objects.exists())
