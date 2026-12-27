# Aurora CloudBank Security Patterns Guide

This document outlines security patterns and best practices for Aurora CloudBank Symbolic API development.

## Overview

Aurora CloudBank uses a defense-in-depth security approach with multiple layers of protection:

1. **Rate Limiting** - Prevents abuse and DDoS attacks
2. **Login and CSRF Protection** - Access token plus an `X-CSRF-Token` header
3. **CORS Configuration** - Controlled cross-origin access
4. **Secure Comparison** - Timing-attack resistant string comparison

## Centralized Security Module

All security configurations are centralized in `src/middleware/fastapi_security.py` for consistency and maintainability.

### Importing Security Components

```python
from src.middleware.fastapi_security import (
    security,           # HTTPBearer instance for CSRF protection
    limiter,           # Rate limiter instance
    setup_cors_middleware,  # CORS configuration helper
    verify_csrf_token, # Token validation function
    secure_compare,    # Timing-safe comparison
)
```

## Usage Patterns

### 1. Rate Limiting

Rate limiting is configured globally using `slowapi` and the client's IP address:

```python
from src.middleware.fastapi_security import limiter

@app.post("/api/endpoint")
@limiter.limit("10/minute")  # Limit to 10 requests per minute
async def my_endpoint():
    ...
```

### 2. Routes That Change State

Depend on `require_write`. It checks the access token (401 without a valid one), the `X-CSRF-Token`
header and the role (403 without the token, or for an observer), and returns the user:

```python
from fastapi import Depends
from src.security.access import require_write
from src.security.oauth2 import User

@app.post("/api/endpoint")
async def my_endpoint(user: User = Depends(require_write)):
    ...
```

Use `require_admin_write` when only administrators may call the route, and `require_admin` for
administrator reads. A CSRF token is not a login: `/api/csrf-token` gives one to any caller. Do not use
`Depends(verify_csrf_token)`, because FastAPI then expects the token inside the JSON body.

### 3. CORS Configuration

Configure CORS middleware during application setup:

```python
from fastapi import FastAPI
from src.middleware.fastapi_security import setup_cors_middleware

app = FastAPI(title="My API")

# Use default settings (allows all origins)
setup_cors_middleware(app)

# Or customize
setup_cors_middleware(
    app,
    allow_origins=["https://example.com"],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"]
)
```

### 4. Secure String Comparison

Use `secure_compare()` for timing-attack resistant comparisons:

```python
from src.middleware.fastapi_security import secure_compare

if secure_compare(provided_token, expected_token):
    # Token is valid
    ...
```

### 5. User Login

Depend on `get_current_active_user` for endpoints that need a login. It checks the JWT access
token and answers 401 without a valid one. Tokens come from `POST /api/auth/token`:

```python
from src.security.oauth2 import User, get_current_active_user

@app.get("/api/protected")
async def protected_endpoint(user: User = Depends(get_current_active_user)):
    ...
```

## Security Checklist for New Endpoints

When adding new API endpoints, ensure:

- [ ] Rate limiting is applied if endpoint is resource-intensive
- [ ] POST/PUT/DELETE endpoints depend on `require_write` or `require_admin_write`
- [ ] Sensitive operations use `secure_compare()` for token validation
- [ ] Authentication is enforced where required
- [ ] Error messages don't leak sensitive information
- [ ] Input validation is performed on all user data

## Architecture Pattern

```
┌─────────────────────────────────────────────┐
│         Client Request                       │
└──────────────┬──────────────────────────────┘
               │
               ▼
┌─────────────────────────────────────────────┐
│      CORS Middleware                         │
│      (Cross-Origin Control)                  │
└──────────────┬──────────────────────────────┘
               │
               ▼
┌─────────────────────────────────────────────┐
│      Rate Limiter                            │
│      (IP-based throttling)                   │
└──────────────┬──────────────────────────────┘
               │
               ▼
┌─────────────────────────────────────────────┐
│      Login, Role and CSRF Token              │
│      (require_write)                         │
└──────────────┬──────────────────────────────┘
               │
               ▼
┌─────────────────────────────────────────────┐
│      Endpoint Logic                          │
│      (Business logic execution)              │
└─────────────────────────────────────────────┘
```

## Integration with Aurora Symbolic Anchors

Security operations should maintain Aurora's symbolic anchoring patterns:

- Include `context_tag` in security logs
- Preserve T1/SRB anchors in DLP exports
- Use `NativeDLPTracker` for security audit trails

Example:

```python
from src.core.native_dlp_export import NativeDLPTracker

tracker = NativeDLPTracker()
tracker.log_security_event({
    "event": "authentication_attempt",
    "context_tag": "auth_validation",
    "result": "success",
    "timestamp": datetime.now().isoformat()
})
```

## Testing Security Features

Test security middleware with existing test patterns:

```python
import pytest
from fastapi.testclient import TestClient

def test_login_required():
    client = TestClient(app)
    csrf = {"X-CSRF-Token": generate_csrf_token("test-session")}
    # A CSRF token alone is not a login
    assert client.post("/api/endpoint", headers=csrf).status_code == 401

    token = OAuth2Handler.create_access_token({"sub": "tester", "role": "relay_operator"})
    response = client.post("/api/endpoint", headers={**csrf, "Authorization": f"Bearer {token}"})
    assert response.status_code == 200
```

## Best Practices

1. **Don't Duplicate Security Code** - Always import from `src.middleware.fastapi_security`
2. **Validate Early** - Check tokens/auth before expensive operations
3. **Fail Securely** - Return generic error messages, log details server-side
4. **Log Security Events** - Track authentication attempts and token validation
5. **Keep Dependencies Updated** - Regularly update security-related packages
6. **Review Regularly** - Periodic security audits of endpoint protection

## References

- FastAPI Security: https://fastapi.tiangolo.com/tutorial/security/
- SlowAPI Rate Limiting: https://slowapi.readthedocs.io/
- OWASP Security Guidelines: https://owasp.org/www-project-top-ten/

---

*Last Updated: 2025-10-20*
*Aurora CloudBank Symbolic - Quantum-Enhanced Governance Stack*

## Migration Guide for Existing Code

If you have existing FastAPI endpoints that need to be migrated to use the centralized security module:

### Step 1: Update Imports

**Before:**
```python
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from starlette.middleware.cors import CORSMiddleware

limiter = Limiter(key_func=get_remote_address)
security = HTTPBearer()
```

**After:**
```python
from src.middleware.fastapi_security import security, limiter, setup_cors_middleware
from fastapi.security import HTTPAuthorizationCredentials
```

### Step 2: Update CORS Middleware Setup

**Before:**
```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

**After:**
```python
setup_cors_middleware(app)  # Uses sensible defaults
```

### Step 3: Replace the Token Check in Endpoints

**Before:**
```python
@app.post("/api/endpoint")
async def my_endpoint(token: HTTPAuthorizationCredentials = Depends(security)):
    verify_csrf_token(token)
```

**After:**
```python
@app.post("/api/endpoint")
async def my_endpoint(user: User = Depends(require_write)):
    ...
```

### Step 4: Remove Duplicate Definitions

Remove any duplicate:
- `@app.post()` decorators
- `async def` function definitions
- Import statements

---

*Migration completed as of commit e075190*
*All API files now use centralized security module*
