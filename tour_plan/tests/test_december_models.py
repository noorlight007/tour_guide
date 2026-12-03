from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import IntegrityError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import User
from tour_plan.models import CompanyInfo


class CompanyInfoSingletonTests(TestCase):
    def test_database_rejects_any_company_row_other_than_the_singleton(self):
        CompanyInfo.objects.create(email="company@example.com")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CompanyInfo.objects.create(pk=2, email="other@example.com")
        self.assertEqual(CompanyInfo.objects.count(), 1)
        self.assertEqual(CompanyInfo.objects.get().email, "company@example.com")


@skipUnlessDBFeature("has_select_for_update")
class CompanyInfoConcurrencyTests(TransactionTestCase):
    def test_concurrent_first_partial_saves_preserve_both_fields_and_one_row(self):
        actor = User.objects.create(
            username="settings@example.com", email="settings@example.com", role="SUPER_ADMIN"
        )
        barrier = Barrier(2)

        def save(values):
            connections.close_all()
            try:
                client = APIClient()
                client.force_authenticate(actor)
                barrier.wait(timeout=10)
                return client.patch(reverse("company-info"), values, format="json").status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            email_save = executor.submit(save, {"email": "company@example.com"})
            phone_save = executor.submit(save, {"phone": "+33 771 104 8902"})
            self.assertEqual(email_save.result(timeout=25), 200)
            self.assertEqual(phone_save.result(timeout=25), 200)
        self.assertEqual(CompanyInfo.objects.count(), 1)
        info = CompanyInfo.objects.get()
        self.assertEqual(info.pk, 1)
        self.assertEqual(info.email, "company@example.com")
        self.assertEqual(info.phone, "+33 771 104 8902")


class DecemberMigrationTests(TransactionTestCase):
    def test_old_duration_days_are_not_converted_and_company_starts_empty(self):
        before = [("tour_plan", "0016_booking_inventory_blogs_and_tour_contacts")]
        after = [("tour_plan", "0017_duration_hours_and_company_info")]
        executor = MigrationExecutor(connection)
        executor.migrate(before)
        try:
            old_apps = executor.loader.project_state(before).apps
            Tour = old_apps.get_model("tour_plan", "TourPlan")
            tour = Tour.objects.create(
                title="Legacy day tour", description="Rome", price_adult=10, duration_days=1
            )
            executor = MigrationExecutor(connection)
            executor.migrate(after)
            new_apps = executor.loader.project_state(after).apps
            Tour = new_apps.get_model("tour_plan", "TourPlan")
            info = new_apps.get_model("tour_plan", "CompanyInfo")
            migrated = Tour.objects.get(pk=tour.pk)
            self.assertEqual(migrated.duration_days, 1)
            self.assertIsNone(migrated.duration_hours_min)
            self.assertIsNone(migrated.duration_hours_max)
            self.assertTrue(migrated.free_cancellation)
            self.assertFalse(info.objects.exists())
        finally:
            latest_executor = MigrationExecutor(connection)
            latest_executor.migrate(latest_executor.loader.graph.leaf_nodes())
