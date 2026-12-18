import asyncio
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
from ipaddress import IPv6Address, ip_address
from typing import Optional
from uuid import UUID, uuid4

import bcrypt # type: ignore
import jwt # type: ignore
from fastapi import APIRouter, Depends, HTTPException, Request, Response # type: ignore
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm # type: ignore

from configs.core import settings
from app.db.manager import db_manager
from schemas.user_profile import BCRYPT_MAX_PASSWORD_BYTES, TokenResponse, UserSignup
from src.utils.exception import AppException, ConflictError, UnauthenticatedError
from src.utils.logger import APP_LOGGER

router = APIRouter()

SECRET_KEY = settings.app.SECRET_KEY
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()

    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(minutes=15))

    to_encode.update({"exp": expire})

    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

    return encoded_jwt


def read_access_token(token: str = Depends(oauth2_scheme)) -> tuple[int, UUID]:
    try:
        claims = jwt.decode(
            token, SECRET_KEY, algorithms=[ALGORITHM], options={"require": ["sub", "exp", "jti"]}
        )
        subject = claims["sub"]
        if not isinstance(subject, str):
            raise ValueError("Invalid token subject")
        user_id = int(subject)
        if user_id <= 0:
            raise ValueError("Invalid user ID")
        return user_id, UUID(claims["jti"])
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError) as exc:
        raise invalid_session() from exc


def invalid_session() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Invalid or expired access token. Please sign in again.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user_id(session: tuple[int, UUID] = Depends(read_access_token)) -> int:
    user_id, token_id = session
    active = await db_manager.fetch_rows(
        "SELECT 1 FROM auth_sessions WHERE token_id = $1 AND expires_at > statement_timestamp()",
        token_id,
    )
    if not active:
        raise invalid_session()
    return user_id


async def enforce_rate_limit(scope: str, subject: str, limit: int, seconds: int) -> None:
    if not await db_manager.take_rate_limit_slot(scope, subject, limit, seconds):
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(seconds)},
        )


def auth_client_ip(request: Request) -> str:
    secret = settings.app.AUTH_PROXY_SECRET.encode("utf-8")
    proxy_secret = request.headers.get("X-Auth-Proxy-Secret", "").encode("utf-8")
    peer = request.client.host if request.client else "unknown"
    if secret and compare_digest(secret, proxy_secret):
        try:
            address = ip_address(request.headers.get("X-Auth-Client-IP", ""))
        except ValueError:
            return peer
        if isinstance(address, IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        return str(address)
    return peer


@router.post("/signup", response_model=dict)
async def signup(request: Request, user_data: UserSignup):
    """Creates a new user account."""
    await enforce_rate_limit("signup-ip", auth_client_ip(request), 10, 3600)
    APP_LOGGER.info(f"Signup attempt for email: {user_data.email}")

    try:
        # Hash password
        salt = bcrypt.gensalt()
        password_hash = await asyncio.to_thread(bcrypt.hashpw, user_data.password.encode("utf-8"), salt)

        # Insert user
        user_id = await db_manager.create_user(
            full_name=user_data.full_name,
            age=user_data.age,
            email=user_data.email,
            hashed_password=password_hash.decode("utf-8"),
        )

    except Exception as e:
        APP_LOGGER.error(f"Failed to create user: {e}", exc_info=True)
        raise AppException(message="Failed to create user")

    if user_id is None:
        raise ConflictError(message="Email already registered")
    APP_LOGGER.info(f"Successfully created user_id: {user_id}")
    return {"message": "User created successfully", "user_id": user_id}


@router.post("/login", response_model=TokenResponse)
async def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends()):
    """Authenticates a user and returns a JWT token."""
    await enforce_rate_limit("login-ip", auth_client_ip(request), 30, 900)
    email = form_data.username.strip()
    account_key = sha256(email.casefold().encode("utf-8")).hexdigest()
    await enforce_rate_limit("login-account", account_key, 10, 900)
    APP_LOGGER.info(f"Login attempt for email: {form_data.username}")

    password_bytes = form_data.password.encode("utf-8")
    if len(password_bytes) > BCRYPT_MAX_PASSWORD_BYTES:
        raise UnauthenticatedError(message="Incorrect email or password")

    user = await db_manager.get_user_by_email(email)
    if not user:
        raise UnauthenticatedError(message="Incorrect email or password")

    # Verify password
    if not await asyncio.to_thread(bcrypt.checkpw, password_bytes, user["hashed_password"].encode("utf-8")):
        raise UnauthenticatedError(message="Incorrect email or password")

    # Create JWT token
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    token_id = uuid4()
    access_token = create_access_token(
        data={"sub": str(user["id"]), "email": user["email"], "jti": str(token_id)},
        expires_delta=access_token_expires,
    )
    await db_manager.execute_command(
        "INSERT INTO auth_sessions (token_id, expires_at) VALUES ($1, $2)",
        token_id, datetime.now(timezone.utc) + access_token_expires,
    )

    APP_LOGGER.info(f"Successful login for user_id: {user['id']}")
    return TokenResponse(access_token=access_token, token_type="bearer", user_id=user["id"])


@router.post("/logout", status_code=204)
async def logout(session: tuple[int, UUID] = Depends(read_access_token)) -> Response:
    _, token_id = session
    await db_manager.execute_command("DELETE FROM auth_sessions WHERE token_id = $1", token_id)
    return Response(status_code=204)
