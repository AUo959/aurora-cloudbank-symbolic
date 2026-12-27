"""Login headers for tests that call protected routes."""

import os

os.environ.setdefault("CSRF_SECRET_KEY", "test-csrf-secret-for-login-helper")
os.environ.setdefault("WS_AUTH_SECRET", "test-ws-secret-for-login-helper")


def login_headers(username: str = "tester", role: str = "relay_operator") -> dict[str, str]:
    """Return the JWT and CSRF headers that a logged-in client sends."""
    from src.middleware.fastapi_security import generate_csrf_token
    from src.security.oauth2 import OAuth2Handler

    token = OAuth2Handler.create_access_token({"sub": username, "role": role})
    return {"Authorization": f"Bearer {token}", "X-CSRF-Token": generate_csrf_token(username)}
