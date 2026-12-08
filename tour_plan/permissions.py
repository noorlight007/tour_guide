from rest_framework.permissions import BasePermission
from core.scopes import panel_user, permits

is_admin = panel_user


def topic_for(request):
    path = request.path
    for fragment, topic in (('/booking/', 'bookings'), ('/contacts/', 'contacts'), ('/notice/', 'notices'), ('/blog/', 'blogs')):
        if fragment in path:
            return topic
    return 'tours'


class PanelScope(BasePermission):
    def has_permission(self, request, view):
        if not panel_user(request.user):
            return True
        action = 'read' if request.method in ('GET', 'HEAD', 'OPTIONS') else ('delete' if request.method == 'DELETE' else 'write')
        return permits(request.user, topic_for(request), action)


class IsAdmin(PanelScope):
    def has_permission(self, request, view):
        return panel_user(request.user) and super().has_permission(request, view)


class TourPermission(PanelScope):
    def has_permission(self, request, view):
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and not panel_user(request.user):
            return False
        return super().has_permission(request, view)
