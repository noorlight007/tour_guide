from tour_plan.permissions import TourPermission
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated

from tour_plan.models import Notice
from tour_plan.permissions import IsAdmin
from tour_plan.rest.serializers.notice import NoticeSerializer


class NoticeListCreateAPIView(ListCreateAPIView):
    serializer_class = NoticeSerializer
    queryset = Notice.objects.filter()

    def get_permissions(self):
        return [TourPermission()]


class NoticeDetailAPIView(RetrieveUpdateDestroyAPIView):
    serializer_class = NoticeSerializer
    queryset = Notice.objects.all()
    lookup_field = "id"

    def get_permissions(self):
        return [TourPermission()]
