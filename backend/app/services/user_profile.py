"""Account-layer user profile projection.

Returns the minimal { id, name, hasPin } view consumed by the User Profile page.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from app.models.runtime import User


def get_user_profile_view(db: Session, user_id: UUID) -> dict | None:
    """Build the account-layer projection for a user.

    Returns { id, name, hasPin } or None when the user does not exist.
    hasPin is a derived boolean: true when pin_digest is non-empty.
    """
    user = db.get(User, user_id)
    if user is None:
        return None

    return {
        "id": str(user.id),
        "name": user.name,
        "hasPin": bool(user.pin_digest),
    }
