from tour_plan.permissions import PanelScope
from django.shortcuts import get_object_or_404
from rest_framework import filters
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.permissions import AllowAny, SAFE_METHODS

from tour_plan.blog_models import Blog
from tour_plan.permissions import IsAdmin
from tour_plan.rest.serializers.blog import BlogSerializer


class BlogAccessMixin:
    serializer_class = BlogSerializer

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [AllowAny(), PanelScope()]
        return [IsAdmin()]

    def get_queryset(self):
        queryset = Blog.objects.all()
        if IsAdmin().has_permission(self.request, self):
            return queryset
        return queryset.filter(is_published=True)


class BlogListCreateAPIView(BlogAccessMixin, ListCreateAPIView):
    http_method_names = ["get", "post", "head", "options"]
    filter_backends = [filters.SearchFilter]
    search_fields = ["title", "excerpt", "content", "author", "category"]


class BlogDetailAPIView(BlogAccessMixin, RetrieveUpdateDestroyAPIView):
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_object(self):
        queryset = self.get_queryset()
        lookup = self.kwargs["lookup"]
        blog = None
        if lookup.isdecimal() and IsAdmin().has_permission(self.request, self):
            blog = queryset.filter(pk=lookup).first()
        if blog is None:
            blog = get_object_or_404(queryset, slug=lookup)
        self.check_object_permissions(self.request, blog)
        return blog
