from tour_plan.permissions import PanelScope
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.filters import SearchFilter
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated

from tour_plan.models import Contact
from tour_plan.permissions import IsAdmin
from tour_plan.rest.filters.contacts import ContactFilter
from tour_plan.rest.serializers.contacts import ContactSerializer


class ContactListCreateAPIView(ListCreateAPIView):
    serializer_class = ContactSerializer
    queryset = Contact.objects.filter().order_by("-created_at")
    filter_backends = [DjangoFilterBackend, SearchFilter]
    search_fields = ["first_name", "last_name", "email", "phone"]
    filterset_class = ContactFilter

    def get_permissions(self):
        if self.request.method == "POST":
            return [AllowAny(), PanelScope()]
        return [IsAuthenticated(), IsAdmin()]


class ContactDetailsView(RetrieveUpdateDestroyAPIView):
    serializer_class = ContactSerializer
    queryset = Contact.objects.filter()
    permission_classes = [IsAdmin, IsAuthenticated]
    lookup_field = "id"

    def perform_destroy(self, instance):
        from django.db import transaction
        from tour_plan.models import StatusLog
        with transaction.atomic():
            StatusLog.objects.filter(entity_type='contact', entity_id=instance.pk).delete()
            instance.delete()
