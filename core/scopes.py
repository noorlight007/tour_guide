TOPICS = ('tours', 'bookings', 'contacts', 'notices', 'blogs')
ACTIONS = ('read', 'write', 'delete')


def panel_user(user):
    return bool(user and user.is_authenticated and (user.is_staff or user.is_superuser or user.role in ('ADMIN', 'SUPER_ADMIN')))


def owner(user):
    return panel_user(user) and user.scopes is None


def clean_scopes(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        from rest_framework.exceptions import ValidationError
        raise ValidationError('Scopes must be an object or null.')
    return {topic: [a for a in ACTIONS if a in value.get(topic, [])] for topic in TOPICS if isinstance(value.get(topic, []), list)}


def effective_scopes(user):
    return {t: list(ACTIONS) for t in TOPICS} if owner(user) else (clean_scopes(user.scopes) or {})


def permits(user, topic, action):
    if not panel_user(user):
        return False
    scopes = effective_scopes(user)
    return action in scopes.get(topic, []) or (topic == 'tours' and action == 'read' and 'read' in scopes.get('bookings', []))
