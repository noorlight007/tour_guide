import django_filters

from tour_plan.models import TourPlan


class TourPlanFilter(django_filters.FilterSet):
    price_adult = django_filters.RangeFilter()
    duration_days = django_filters.RangeFilter()
    duration_hours_min = django_filters.NumberFilter(
        field_name="duration_hours_max", lookup_expr="gte"
    )
    duration_hours_max = django_filters.NumberFilter(
        field_name="duration_hours_min", lookup_expr="lte"
    )

    class Meta:
        model = TourPlan
        fields = [
            "price_adult",
            "duration_days",
            "duration_hours_min",
            "duration_hours_max",
        ]
