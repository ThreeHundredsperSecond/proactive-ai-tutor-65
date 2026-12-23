from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash

passwords = PasswordHash.recommended()


def issue_token(user_id: int, secret: str, ttl_minutes: int) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + timedelta(minutes=ttl_minutes)},
        secret,
        algorithm="HS256",
    )


def token_user_id(token: str, secret: str) -> int | None:
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]},
        )
        return int(payload["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return None
