from django.core.management.base import BaseCommand

from tour_plan.inventory import expire_carts


class Command(BaseCommand):
    help = "Release ticket holds and remove cart items older than 30 minutes."

    def handle(self, *args, **options):
        count = expire_carts()
        self.stdout.write(self.style.SUCCESS(f"Expired {count} cart item(s)."))
