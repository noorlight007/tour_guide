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
    duration_hours_min = serializers.DecimalField(
        max_digits=4, decimal_places=1, required=False, allow_null=True
    )
    duration_hours_max = serializers.DecimalField(
        max_digits=4, decimal_places=1, required=False, allow_null=True
    )
    duration_label = serializers.SerializerMethodField()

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
        } | {"duration_days": {"required": False, "allow_null": True}}

    def validate_contact_person_whatsapp(self, value):
        if value:
            from phonenumber_field.phonenumber import PhoneNumber
            from phonenumbers import NumberParseException
            try:
                number = PhoneNumber.from_string(value)
            except NumberParseException:
                raise serializers.ValidationError('Enter a valid international phone number.')
            if not number.is_valid():
                raise serializers.ValidationError('Enter a valid international phone number.')
        return value

    def validate(self, attrs):
        errors = {}
        for field in ("duration_hours_min", "duration_hours_max"):
            value = attrs.get(field)
            if value is not None and value <= 0:
                errors[field] = ["Duration hours must be greater than zero."]
        minimum = attrs.get(
            "duration_hours_min", getattr(self.instance, "duration_hours_min", None)
        )
        maximum = attrs.get(
            "duration_hours_max", getattr(self.instance, "duration_hours_max", None)
        )
        if minimum is not None and maximum is not None and minimum > maximum:
            errors.setdefault("duration_hours_min", []).append(
                "Minimum hours cannot be more than maximum."
            )
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def get_duration_label(self, obj):
        minimum, maximum = obj.duration_hours_min, obj.duration_hours_max
        if minimum is None or maximum is None:
            return None

        def format_hours(value):
            text = format(value, "f")
            return text.rstrip("0").rstrip(".") if "." in text else text

        if minimum == maximum:
            unit = "hour" if minimum == 1 else "hours"
            return f"{format_hours(minimum)} {unit}"
        return f"{format_hours(minimum)} - {format_hours(maximum)} hours"
