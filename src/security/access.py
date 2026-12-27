"""FastAPI dependencies for routes that change state: a real login, a CSRF token, and a role."""

from typing import Optional

from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from src.middleware.fastapi_security import verify_csrf_token
from src.security.oauth2 import User, get_current_active_user
from src.security.roles import Role


def verify_csrf_header(csrf_token: Optional[str], session_id: Optional[str] = None) -> None:
    """Check the X-CSRF-Token header value, and that it belongs to session_id when one is given."""
    if not csrf_token:
        raise HTTPException(status_code=403, detail="Missing CSRF token")
    verify_csrf_token(HTTPAuthorizationCredentials(scheme="Bearer", credentials=csrf_token), session_id=session_id)


def require_write(
    csrf_token: Optional[str] = Header(None, alias="X-CSRF-Token"),
    current_user: User = Depends(get_current_active_user),
) -> User:
    """Require a JWT, a CSRF token, and a role that may write."""
    verify_csrf_header(csrf_token)
    if current_user.role == Role.OBSERVER:
        raise HTTPException(status_code=403, detail="Observers have read-only access")
    return current_user


def require_admin(current_user: User = Depends(get_current_active_user)) -> User:
    """Require a JWT with the admin role."""
    if current_user.role != Role.ADMIN:
        raise HTTPException(status_code=403, detail="Administrator role required")
    return current_user


def require_admin_write(
    admin: User = Depends(require_admin),
    _writer: User = Depends(require_write),
) -> User:
    """Require the admin role and a CSRF token."""
    return admin
