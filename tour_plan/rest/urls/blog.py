from django.urls import path

from tour_plan.rest.views.blog import BlogDetailAPIView, BlogListCreateAPIView

urlpatterns = [
    path("", BlogListCreateAPIView.as_view(), name="blog-list-create"),
    path("<str:lookup>", BlogDetailAPIView.as_view(), name="blog-detail"),
]
