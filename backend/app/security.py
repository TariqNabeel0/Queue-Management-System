from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import get_db
from app.errors import APIError
from app.models import User

passwords = PasswordHash.recommended()
# A missing account takes the same password verification path as an existing one.
DUMMY_HASH = passwords.hash("missing-account-placeholder")
TOKEN_ISSUER = "voice-call-queue"
bearer = HTTPBearer(auto_error=False)
DB = Annotated[Session, Depends(get_db)]


def create_token(user: User, settings: Settings) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(user.id), "iss": TOKEN_ISSUER, "iat": now,
         "exp": now + timedelta(minutes=settings.jwt_expiry_minutes)},
        settings.jwt_secret.get_secret_value(), algorithm="HS256",
    )


def unauthorized(code: str = "invalid_token", message: str = "Authentication required") -> APIError:
    return APIError(401, code, message, headers={"WWW-Authenticate": "Bearer"})


def current_user(
    request: Request, db: DB,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    if credentials is None:
        raise unauthorized()
    try:
        claims = jwt.decode(
            credentials.credentials, request.app.state.settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"], issuer=TOKEN_ISSUER,
            options={"require": ["exp", "sub", "iat", "iss"]},
        )
        user_id = int(claims["sub"])
        if not 0 < user_id <= 2_147_483_647:
            raise ValueError("Invalid subject")
    except (jwt.InvalidTokenError, ValueError):
        raise unauthorized() from None
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise unauthorized()
    return user


def require_admin(user: Annotated[User, Depends(current_user)]) -> User:
    if user.role != "admin":
        raise APIError(403, "forbidden", "Administrator access required")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
AdminUser = Annotated[User, Depends(require_admin)]

