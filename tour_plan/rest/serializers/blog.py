from rest_framework import serializers

from tour_plan.blog_models import Blog


class BlogSerializer(serializers.ModelSerializer):
    class Meta:
        model = Blog
        fields = "__all__"
        read_only_fields = ["id", "published_at", "created_at", "updated_at"]
