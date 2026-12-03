from django.db import transaction
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from core.permissions import IsSuperUser
from tour_plan.models import CompanyInfo
from tour_plan.rest.serializers.company_info import CompanyInfoSerializer


class CompanyInfoAPIView(GenericAPIView):
    serializer_class = CompanyInfoSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_permissions(self):
        if self.request.method == "PATCH":
            return [IsSuperUser()]
        return [AllowAny()]

    def get(self, request, *args, **kwargs):
        company_info = CompanyInfo.objects.filter(pk=1).first() or CompanyInfo(pk=1)
        return Response(self.get_serializer(company_info).data)

    def patch(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            company_info, _ = CompanyInfo.objects.update_or_create(
                pk=1, defaults=serializer.validated_data
            )
        return Response(self.get_serializer(company_info).data)
