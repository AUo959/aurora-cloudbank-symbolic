"""Login headers for tests of the mesh server."""

from typing import Dict

from src.middleware.fastapi_security import generate_csrf_token
from src.security.oauth2 import OAuth2Handler


def login_headers(username: str, role: str) -> Dict[str, str]:
    """Return an access token and CSRF token for a user."""
    token = OAuth2Handler.create_access_token({"sub": username, "role": role})
    return {"Authorization": f"Bearer {token}", "X-CSRF-Token": generate_csrf_token("test")}


def pilot_headers() -> Dict[str, str]:
    """Return an administrator's login, which speaks from the Pilot's terminal."""
    return login_headers("test-admin", "admin")
