from tour_plan.permissions import TourPermission
from rest_framework.permissions import IsAuthenticated
from rest_framework.generics import ListCreateAPIView,RetrieveUpdateDestroyAPIView

from tour_plan.models import Location
from tour_plan.rest.serializers.location import LocationSerializer


class LocationListCreateAPIView(ListCreateAPIView):
    permission_classes = [IsAuthenticated, TourPermission]
    serializer_class = LocationSerializer
    queryset = Location.objects.filter()


class LocationDetailsView(RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated, TourPermission]
    serializer_class = LocationSerializer
    queryset = Location.objects.filter()
    lookup_field = "id"
