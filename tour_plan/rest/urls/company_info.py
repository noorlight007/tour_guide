from django.urls import path

from tour_plan.rest.views.company_info import CompanyInfoAPIView

urlpatterns = [
    path("", CompanyInfoAPIView.as_view(), name="company-info"),
]
