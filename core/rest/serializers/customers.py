from rest_framework import serializers

from core.models import User


from core.rest.serializers.users import ScopeRepresentationMixin


class CustomerSerializer(ScopeRepresentationMixin, serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False)

    class Meta:
        model = User
        fields = "__all__"
        read_only_fields = ("scopes", "role", "is_staff", "is_superuser", "groups", "user_permissions")

    def validate_email(self, data):
        email = data.lower()
        if User.objects.filter(email=email).exists():
            raise serializers.ValidationError("User with email already exists!")
        return data

    def validate_phone(self, data):
        phone = data
        if User.objects.filter(phone=phone).exists():
            raise serializers.ValidationError("User with phone already exists!")
        return data

    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)
        if password:
            instance.set_password(password)
            instance.save()
        return super().update(instance, validated_data)
