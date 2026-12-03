from datetime import date, time, timedelta

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


class InventoryMigrationTests(TransactionTestCase):
    def test_old_statuses_and_live_unreserved_carts_are_migrated_once(self):
        before = [("tour_plan", "0015_booking_contact_details")]
        after = [("tour_plan", "0016_booking_inventory_blogs_and_tour_contacts")]
        executor = MigrationExecutor(connection)
        executor.migrate(before)
        try:
            apps = executor.loader.project_state(before).apps
            Tour = apps.get_model("tour_plan", "TourPlan")
            Day = apps.get_model("tour_plan", "TourDate")
            Slot = apps.get_model("tour_plan", "TimeSlot")
            Cart = apps.get_model("tour_plan", "CartItem")
            Booking = apps.get_model("tour_plan", "Booking")
            tour = Tour.objects.create(title="Migration tour", description="Rome", price_adult=10, price_student_eu=100)
            day = Day.objects.create(tour_plan=tour, date=date(2030, 1, 1))
            slot = Slot.objects.create(tour_date=day, start_time=time(9), available_adults=10, available_children=0, available_infants=0)
            carts = [Cart.objects.create(tour_plan=tour, time_slot=slot, num_adults=count, item_price=count * 10) for count in (2, 5, 4, 1)]
            Cart.objects.filter(pk=carts[0].pk).update(num_student_eu=2, item_price=220)
            other_tour = Tour.objects.create(title="Other tour", description="Other", price_adult=10)
            Cart.objects.create(tour_plan=other_tour, time_slot=slot, num_adults=1, item_price=10)
            Cart.objects.filter(pk=carts[-1].pk).update(created_at=timezone.now() - timedelta(minutes=31))
            for status in ("open", "in_review", "accepted", "completed", "cancelled"):
                Booking.objects.create(status=status)
            executor = MigrationExecutor(connection)
            executor.migrate(after)
            new_apps = executor.loader.project_state(after).apps
            Cart = new_apps.get_model("tour_plan", "CartItem")
            Slot = new_apps.get_model("tour_plan", "TimeSlot")
            Booking = new_apps.get_model("tour_plan", "Booking")
            self.assertEqual(list(Booking.objects.order_by("pk").values_list("status", flat=True)), ["processing", "processing", "confirmed", "confirmed", "cancelled"])
            self.assertEqual(list(Cart.objects.order_by("pk").values_list("pk", "inventory_reserved")), [(carts[0].pk, True), (carts[1].pk, True)])
            self.assertEqual(Slot.objects.get(pk=slot.pk).available_adults, 3)
            self.assertEqual(Cart.objects.get(pk=carts[0].pk).item_price, 20)
        finally:
            latest_executor = MigrationExecutor(connection)
            latest_executor.migrate(latest_executor.loader.graph.leaf_nodes())
