from rest_framework import serializers

from tour_plan.models import Image, Location, TourPlan
from tour_plan.rest.serializers.image import ImageSerializer
from tour_plan.rest.serializers.location import LocationSerializer


class TourPlanSerializer(serializers.ModelSerializer):
    locations = LocationSerializer(many=True, read_only=True)
    images = ImageSerializer(many=True, read_only=True)
    image_ids = serializers.PrimaryKeyRelatedField(
        queryset=Image.objects.all(), many=True, write_only=True, source="images",
        required=False, allow_empty=True,
    )
    location_ids = serializers.PrimaryKeyRelatedField(
        queryset=Location.objects.all(), many=True, write_only=True, source="locations",
        required=False, allow_empty=True,
    )
    contact_person_email = serializers.EmailField(
        max_length=254, required=False, allow_blank=True
    )

    class Meta:
        model = TourPlan
        fields = "__all__"
        extra_kwargs = {
            field: {"required": False}
            for field in (
                "price_child", "child_age_min", "child_age_max",
                "price_infant", "infant_age_min", "infant_age_max",
                "price_youth", "youth_age_min", "youth_age_max",
                "price_student_eu", "student_eu_age_min", "student_eu_age_max",
                "max_student_eu",
            )
        }
