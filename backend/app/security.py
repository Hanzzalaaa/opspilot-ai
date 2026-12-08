"""Sign-in and who may do what. People send a JWT; n8n and other machines send X-Service-Key."""

import base64
import hashlib
import hmac
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User

ROLES = {
    "admin": "Configures the system and integrations; may do anything",
    "recruiter": "Reviews candidates and approves interviews",
    "hiring_manager": "Makes hiring decisions",
    "sales_manager": "Approves campaigns and outreach",
    "sdr": "Manages leads and conversations",
    "account_executive": "Handles qualified leads and meetings",
    "finance_manager": "Gives financial approvals",
    "hr_manager": "Manages employee records",
}


@dataclass
class Principal:
    id: str
    name: str
    role: str


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def check_password(password: str, stored: str) -> bool:
    try:
        salt_b64, digest_b64 = stored.split("$", 1)
        digest = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), n=2**14, r=8, p=1)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, base64.b64decode(digest_b64))


def make_token(user: User) -> str:
    s = get_settings()
    claims = {"sub": user.id, "role": user.role, "exp": datetime.now(UTC) + timedelta(minutes=s.jwt_minutes)}
    return jwt.encode(claims, s.jwt_secret, algorithm="HS256")


def current(
    authorization: str = Header(default=""),
    x_service_key: str = Header(default=""),
    db: Session = Depends(get_db),
) -> Principal:
    s = get_settings()
    if x_service_key:
        if not hmac.compare_digest(x_service_key, s.service_key):
            raise HTTPException(401, "bad service key")
        return Principal("service", "Automation", "service")
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "sign in first")
    try:
        claims = jwt.decode(authorization[7:], s.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as e:
        raise HTTPException(401, "session expired, sign in again") from e
    user = db.get(User, claims.get("sub", ""))
    if user is None:
        raise HTTPException(401, "unknown user")
    return Principal(user.id, user.name, user.role)


def allow(*roles: str):
    """A dependency: the caller has one of these roles. Admin always passes. "service" must be named to pass."""

    def check(who: Principal = Depends(current)) -> Principal:
        if who.role == "admin" or who.role in roles:
            return who
        raise HTTPException(403, "access denied")

    return check


STAFF = tuple(ROLES)
anyone = allow(*STAFF, "service")
