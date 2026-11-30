import json
import time

from cryptography.fernet import Fernet, InvalidToken

from .config import settings


class InvalidSession(ValueError):
    pass


def _fernet() -> Fernet:
    if not settings.cookie_key:
        raise RuntimeError("COOKIE_KEY is not configured")
    try:
        return Fernet(settings.cookie_key.encode())
    except (TypeError, ValueError) as exc:
        raise RuntimeError("COOKIE_KEY must be a valid Fernet key") from exc


def seal(data: dict) -> str:
    return _fernet().encrypt(json.dumps(data, separators=(",", ":")).encode()).decode()


def open_session(token: str) -> dict:
    try:
        raw = _fernet().decrypt(token.encode())
        data = json.loads(raw)
    except (InvalidToken, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise InvalidSession("Invalid or expired session") from exc
    if not isinstance(data, dict):
        raise InvalidSession("Invalid session payload")
    return data


def seal_access_token(session: dict, expires_in: int = 240) -> str:
    return seal({
        "token_type": "gitred_access",
        "expires_at": int(time.time()) + expires_in,
        "session": session,
    })


def open_access_token(token: str) -> dict:
    payload = open_session(token)
    if payload.get("token_type") != "gitred_access":
        raise InvalidSession("Invalid access token")
    if int(payload.get("expires_at", 0)) <= time.time():
        raise InvalidSession("Access token expired")

    session = payload.get("session")
    if not isinstance(session, dict) or not session.get("access_token"):
        raise InvalidSession("Invalid access token session")
    return session
