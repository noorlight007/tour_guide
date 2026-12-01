from rest_framework.permissions import BasePermission


def is_admin(user):
    return bool(
        user
        and user.is_authenticated
        and (
            user.is_staff
            or user.is_superuser
            or getattr(user, "role", None) in ("ADMIN", "SUPER_ADMIN")
        )
    )


class IsAdmin(BasePermission):
    def has_permission(self, request, view):
        return is_admin(request.user)
