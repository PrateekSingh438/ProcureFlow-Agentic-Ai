"""Authentication and authorization primitives."""

from app.security.dependencies import get_current_user, require_role, require_roles
from app.security.passwords import hash_password, verify_and_update_password, verify_password
from app.security.tokens import (
    TokenError,
    TokenPayload,
    create_access_token,
    create_refresh_token,
    decode_token,
)

__all__ = [
    "TokenError",
    "TokenPayload",
    "create_access_token",
    "create_refresh_token",
    "decode_token",
    "get_current_user",
    "hash_password",
    "require_role",
    "require_roles",
    "verify_and_update_password",
    "verify_password",
]
