from app.db.models import UserRole, Visibility

ROLE_VISIBILITIES: dict[UserRole, list[Visibility]] = {
    UserRole.PUBLIC: [Visibility.PUBLIC],
    UserRole.FRIEND: [Visibility.PUBLIC, Visibility.FRIENDS],
    UserRole.OWNER: [
        Visibility.PUBLIC,
        Visibility.FRIENDS,
        Visibility.PRIVATE,
        Visibility.SECRET,
    ],
}


def allowed_visibilities_for(role: UserRole) -> list[Visibility]:
    """Return the document visibility tiers a role may query (fail-closed to PUBLIC)."""
    return list(ROLE_VISIBILITIES.get(role, [Visibility.PUBLIC]))
