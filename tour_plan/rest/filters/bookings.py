import django_filters

from tour_plan.models import Booking


class BookingFilter(django_filters.FilterSet):
    legacy_statuses = {
        "open": "processing",
        "in_review": "processing",
        "accepted": "confirmed",
        "completed": "confirmed",
    }
    status = django_filters.ChoiceFilter(
        choices=[*Booking.STATUS_CHOICES, *((name, name) for name in legacy_statuses)],
        method="filter_status",
    )
    id = django_filters.CharFilter(field_name="id", lookup_expr="icontains")
    created_at_from = django_filters.DateTimeFilter(field_name="created_at", lookup_expr="gte")
    created_at_to = django_filters.DateTimeFilter(field_name="created_at", lookup_expr="lte")

    class Meta:
        model = Booking
        fields = ["status", "id", "created_at_from", "created_at_to"]

    def filter_status(self, queryset, name, value):
        return queryset.filter(status=self.legacy_statuses.get(value, value))
