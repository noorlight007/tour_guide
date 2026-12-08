import re
from datetime import timedelta
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.views import APIView
from rest_framework.response import Response
from tour_plan.models import TourPlan, TourDate, TimeSlot
from tour_plan.permissions import TourPermission


class BulkDatesSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    weekdays = serializers.ListField(child=serializers.IntegerField(min_value=0, max_value=6), allow_empty=False)
    times = serializers.ListField(child=serializers.CharField(), allow_empty=False, max_length=48)
    available_adults = serializers.IntegerField(min_value=0, default=0)
    available_children = serializers.IntegerField(min_value=0, default=0)
    available_infants = serializers.IntegerField(min_value=0, default=0)
    available_youth = serializers.IntegerField(min_value=0, default=0)
    available_student_eu = serializers.IntegerField(min_value=0, default=0)
    overwrite = serializers.BooleanField(default=False)

    def validate_times(self, values):
        if any(not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', v) for v in values):
            raise serializers.ValidationError('Use HH:MM times.')
        return list(dict.fromkeys(values))

    def validate(self, attrs):
        length = (attrs['date_to'] - attrs['date_from']).days + 1
        if not 1 <= length <= 366:
            raise serializers.ValidationError({'date_to': ['Choose a range of 1 to 366 days.']})
        dates = [attrs['date_from'] + timedelta(days=i) for i in range(length)]
        attrs['dates'] = [d for d in dates if (d.weekday() + 1) % 7 in attrs['weekdays']]
        if not attrs['dates']:
            raise serializers.ValidationError({'weekdays': ['No dates in this range match the chosen weekdays.']})
        return attrs


class BulkDatesAPIView(APIView):
    permission_classes = [TourPermission]

    def post(self, request, tour_id):
        serializer = BulkDatesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        totals = dict(dates_total=len(data['dates']), dates_created=0, times_created=0, times_updated=0, times_skipped=0)
        with transaction.atomic():
            tour = get_object_or_404(TourPlan.objects.select_for_update(no_key=True), pk=tour_id)
            for date in data['dates']:
                day, created = TourDate.objects.get_or_create(tour_plan=tour, date=date)
                day = TourDate.objects.select_for_update().get(pk=day.pk)
                totals['dates_created'] += int(created)
                for start in data['times']:
                    slot = TimeSlot.objects.select_for_update().filter(tour_date=day, start_time=start).first()
                    inventory = {k: v for k, v in data.items() if k.startswith('available_')}
                    if slot is None:
                        TimeSlot.objects.create(tour_date=day, start_time=start, **inventory)
                        totals['times_created'] += 1
                    elif data['overwrite']:
                        for key, value in inventory.items():
                            setattr(slot, key, value)
                        slot.save()
                        totals['times_updated'] += 1
                    else:
                        totals['times_skipped'] += 1
        return Response(totals, status=201)
