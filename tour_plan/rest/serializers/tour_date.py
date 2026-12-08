from rest_framework import serializers

from tour_plan.models import TourDate


class TourDateSerializer(serializers.ModelSerializer):
    class Meta:
        model = TourDate
        fields = "__all__"
        read_only_fields = ("tour_plan",)

    def validate(self, attrs):
        if 'date' not in attrs:
            return attrs
        view = self.context['view']
        query = TourDate.objects.filter(tour_plan_id=view.kwargs['tour_id'], date=attrs['date'])
        if self.instance:
            query = query.exclude(pk=self.instance.pk)
        if query.exists():
            raise serializers.ValidationError({'date': ['This date already exists for this tour.']})
        return attrs
