from rest_framework import serializers
from tour_plan.models import StatusLog


def record_status(kind, pk, old, new, reason, actor=None, actor_type='admin'):
    if old != new or actor_type == 'customer':
        name = actor.get_full_name() or actor.email if actor is not None else ''
        StatusLog.objects.create(entity_type=kind, entity_id=pk, from_status=old,
            to_status=new, reason=reason, actor_type=actor_type, actor_name=name[:255])


class StatusLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = StatusLog
        fields = ['id', 'from_status', 'to_status', 'reason', 'actor_type', 'actor_name', 'created_at']


def logs_for(kind, pk):
    return StatusLogSerializer(StatusLog.objects.filter(entity_type=kind, entity_id=pk), many=True).data


def validate_reason(attrs):
    if attrs.get('status') == 'cancelled' and not str(attrs.get('cancelled_reason') or '').strip():
        raise serializers.ValidationError({'cancelled_reason': ['A cancellation reason is required.']})
    return attrs
