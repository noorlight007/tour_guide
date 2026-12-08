from tour_plan.permissions import TourPermission
from rest_framework.permissions import IsAuthenticated
from rest_framework.generics import ListCreateAPIView,RetrieveUpdateDestroyAPIView

from tour_plan.models import Image
from tour_plan.rest.serializers.image import ImageSerializer


class ImageListCreateView(ListCreateAPIView):
    permission_classes = [IsAuthenticated, TourPermission]
    serializer_class = ImageSerializer
    queryset = Image.objects.filter()


class ImageDetailsView(RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated, TourPermission]
    serializer_class = ImageSerializer
    queryset = Image.objects.filter()
    lookup_field = "id"
