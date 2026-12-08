from rest_framework import serializers
from core.models import User
from core.scopes import clean_scopes, effective_scopes, owner, TOPICS


class ScopeRepresentationMixin:
    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['scopes'] = effective_scopes(instance)
        data['full_access'] = owner(instance)
        return data


class UserSerializer(ScopeRepresentationMixin, serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False)
    scopes = serializers.JSONField(required=False, allow_null=True)

    class Meta:
        model = User
        fields = ['id', 'first_name', 'last_name', 'email', 'phone', 'password', 'role', 'scopes']

    def validate_email(self, value):
        query = User.objects.filter(email__iexact=value)
        if self.instance:
            query = query.exclude(pk=self.instance.pk)
        if query.exists():
            raise serializers.ValidationError('User with email already exists!')
        return value.lower()

    def validate_scopes(self, value):
        return clean_scopes(value)

    def validate(self, attrs):
        if self.instance is None and not attrs.get('password'):
            raise serializers.ValidationError({'password': ['This field is required.']})
        return attrs

    def create(self, validated_data):
        password = validated_data.pop('password')
        validated_data['role'] = 'ADMIN'
        validated_data.setdefault('scopes', {t: ['read', 'write'] for t in TOPICS})
        user = User(username=validated_data['email'], **validated_data)
        user.set_password(password)
        user.save()
        return user

    def update(self, instance, validated_data):
        password = validated_data.pop('password', None)
        validated_data.pop('role', None)
        if password:
            instance.set_password(password)
        return super().update(instance, validated_data)
