from rest_framework.permissions import BasePermission
from core.scopes import owner


class IsSuperUser(BasePermission):
    def has_permission(self, request, view):
        return owner(request.user)
