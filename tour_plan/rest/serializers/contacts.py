from django.db import transaction
from rest_framework import serializers
from tour_plan.models import Contact
from tour_plan.status_history import logs_for, record_status, validate_reason


class ContactSerializer(serializers.ModelSerializer):
    status_logs = serializers.SerializerMethodField()

    class Meta:
        model = Contact
        fields = '__all__'

    def get_status_logs(self, obj):
        return logs_for('contact', obj.pk)

    def validate(self, attrs):
        return validate_reason(attrs)

    def update(self, instance, validated_data):
        with transaction.atomic():
            locked = Contact.objects.select_for_update().get(pk=instance.pk)
            old = locked.status
            result = super().update(locked, validated_data)
            record_status('contact', result.pk, old, result.status, validated_data.get('cancelled_reason'), self.context['request'].user)
            return result
