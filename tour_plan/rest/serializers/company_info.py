from django.core.validators import URLValidator
from rest_framework import serializers

from tour_plan.models import CompanyInfo


class CompanyInfoSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(max_length=254, required=False, allow_blank=True)
    phone = serializers.CharField(max_length=32, required=False, allow_blank=True)
    facebook = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        validators=[URLValidator(schemes=["http", "https"])],
    )
    instagram = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        validators=[URLValidator(schemes=["http", "https"])],
    )
    tiktok = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        validators=[URLValidator(schemes=["http", "https"])],
    )

    class Meta:
        model = CompanyInfo
        fields = ["email", "phone", "facebook", "instagram", "tiktok", "updated_at"]
        read_only_fields = ["updated_at"]
