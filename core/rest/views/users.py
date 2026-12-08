from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView

from core.choices import UserRole
from core.models import User
from core.permissions import IsSuperUser
from core.rest.serializers.users import UserSerializer


class UserListCreateApiView(ListCreateAPIView):
    serializer_class = UserSerializer
    permission_classes = [IsSuperUser]

    def get_queryset(self):
        from django.db.models import Q
        return User.objects.filter(Q(role=UserRole.ADMIN) | Q(pk=self.request.user.pk)).distinct()



class UserDetailsApiVew(RetrieveUpdateDestroyAPIView):
    serializer_class = UserSerializer
    permission_classes = [IsSuperUser]
    lookup_field = "id"

    def get_queryset(self):
        return User.objects.filter()
