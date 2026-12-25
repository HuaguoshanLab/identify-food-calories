"""Registration application protocol, independent of FastAPI and SQLAlchemy."""

from __future__ import annotations

import math
import hashlib
import hmac
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.auth.models import (
    AuthSession,
    RefreshToken,
    User,
    UserRole,
)
from app.auth.ports import AuthRepository
from app.auth.schemas import (
    CurrentUserResponse,
    SessionResponse,
)
from app.auth.security import (
    generate_refresh_token,
    hash_password,
    issue_access_token,
    password_matches,
    digest_refresh_token,
    verify_access_token,
    verify_access_token_session,
)


VERIFICATION_EXPIRY = timedelta(minutes=10)
RESEND_COOLDOWN = timedelta(seconds=60)
MAX_VERIFICATION_ATTEMPTS = 5
SESSION_EXPIRY = timedelta(days=30)
LOGIN_FAILURE_THRESHOLD = 5
LOGIN_ATTEMPT_WINDOW = timedelta(minutes=5)
LOGIN_LOCKOUT = timedelta(minutes=5)


class InvalidCredentials(ValueError):
    """Uniform login failure for unknown, wrong, inactive or unverified privileged accounts."""


class LoginRateLimited(ValueError):
    """Stable denial independent of whether the submitted principal exists."""

    def __init__(self, retry_after: int) -> None:
        super().__init__("login rate limited")
        self.retry_after = retry_after


class AuthenticatedUserUnavailable(ValueError):
    """The signed subject no longer maps to an active authoritative user."""


class InvalidRefreshToken(ValueError):
    """Stable denial for absent, expired, revoked, or unknown refresh material."""


class RefreshTokenReplayed(InvalidRefreshToken):
    """A consumed refresh token was presented again and its family was revoked."""


class CurrentSessionCannotBeRevoked(ValueError):
    """The caller must use logout to revoke the currently authenticated session."""


@dataclass(frozen=True, slots=True)
class LoginResult:
    access_token: str
    refresh_token: str
    token_type: str
    expires_in: int


class AuthenticationService:
    """Login and current-identity policy over a repository port."""

    def __init__(
        self,
        *,
        repository: AuthRepository,
        secret_key: str,
        issuer: str,
        audience: str,
        now: Callable[[], datetime] | None = None,
        commit: Callable[[], None] | None = None,
        rollback: Callable[[], None] | None = None,
        refresh_token_factory: Callable[[], str] = generate_refresh_token,
    ) -> None:
        self._repository = repository
        self._secret_key = secret_key
        self._issuer = issuer
        self._audience = audience
        self._now = now or (lambda: datetime.now(UTC))
        self._commit = commit or (lambda: None)
        self._rollback = rollback or (lambda: None)
        self._refresh_token_factory = refresh_token_factory

    def login(self, *, email: str, password: str, source: str) -> LoginResult:
        normalized_email = email.strip().lower()
        now = self._now()
        bucket_digests = self._login_bucket_digests(
            normalized_email=normalized_email, source=source
        )
        blocked_until = self._repository.get_login_blocked_until(
            bucket_digests=bucket_digests, now=now
        )
        if blocked_until is not None:
            raise LoginRateLimited(
                max(1, math.ceil((blocked_until - now).total_seconds()))
            )

        user = self._repository.get_user_by_email(normalized_email)
        password_valid = password_matches(
            password=password,
            password_hash=user.password_hash if user is not None else None,
        )
        if (
            user is None
            or not password_valid
            or (user.role == UserRole.ADMIN.value and user.email_verified_at is None)
            or not user.is_active
        ):
            blocked_until = self._repository.record_login_failure(
                bucket_digests=bucket_digests,
                now=now,
                threshold=LOGIN_FAILURE_THRESHOLD,
                window=LOGIN_ATTEMPT_WINDOW,
                lockout=LOGIN_LOCKOUT,
            )
            try:
                self._commit()
            except Exception:
                self._rollback()
                raise
            if blocked_until is not None:
                raise LoginRateLimited(
                    max(1, math.ceil((blocked_until - now).total_seconds()))
                )
            raise InvalidCredentials("invalid credentials")

        self._repository.reset_login_attempts(bucket_digests=bucket_digests)
        session = self._repository.add_session(
            AuthSession(
                id=uuid.uuid4(),
                user_id=user.id,
                family_id=uuid.uuid4(),
                created_at=now,
                last_seen_at=now,
                expires_at=now + SESSION_EXPIRY,
                revoked_at=None,
                device_label=None,
            )
        )
        raw_refresh_token = self._refresh_token_factory()
        self._repository.add_refresh_token(
            RefreshToken(
                id=uuid.uuid4(),
                session_id=session.id,
                token_digest=digest_refresh_token(
                    secret_key=self._secret_key, refresh_token=raw_refresh_token
                ),
                issued_at=now,
                expires_at=session.expires_at,
                consumed_at=None,
                replaced_by_id=None,
                revoked_at=None,
            )
        )
        access_token, expires_in = issue_access_token(
            secret_key=self._secret_key,
            user_id=user.id,
            role=user.role,
            issuer=self._issuer,
            audience=self._audience,
            issued_at=now,
            session_id=session.id,
        )
        try:
            self._commit()
        except Exception:
            self._rollback()
            raise
        return LoginResult(
            access_token=access_token,
            refresh_token=raw_refresh_token,
            token_type="bearer",
            expires_in=expires_in,
        )

    def refresh(self, refresh_token: str) -> LoginResult:
        """Consume one opaque token under a row lock and mint exactly one successor."""

        now = self._now()
        token = self._repository.get_refresh_token_for_update(
            digest_refresh_token(secret_key=self._secret_key, refresh_token=refresh_token)
        )
        if token is None:
            raise InvalidRefreshToken

        session = self._repository.get_session_for_update(token.session_id)
        if session is None or session.revoked_at is not None or session.expires_at <= now:
            raise InvalidRefreshToken
        if token.revoked_at is not None or token.expires_at <= now:
            raise InvalidRefreshToken
        if token.consumed_at is not None:
            self._repository.revoke_session_family(session_id=session.id, revoked_at=now)
            try:
                self._commit()
            except Exception:
                self._rollback()
                raise
            raise RefreshTokenReplayed

        raw_successor = self._refresh_token_factory()
        successor = self._repository.add_refresh_token(
            RefreshToken(
                id=uuid.uuid4(),
                session_id=session.id,
                token_digest=digest_refresh_token(
                    secret_key=self._secret_key, refresh_token=raw_successor
                ),
                issued_at=now,
                expires_at=session.expires_at,
                consumed_at=None,
                replaced_by_id=None,
                revoked_at=None,
            )
        )
        token.consumed_at = now
        token.replaced_by_id = successor.id
        session.last_seen_at = now
        access_token, expires_in = issue_access_token(
            secret_key=self._secret_key,
            user_id=session.user_id,
            role=self._active_user_role(session.user_id),
            issuer=self._issuer,
            audience=self._audience,
            issued_at=now,
            session_id=session.id,
        )
        try:
            self._commit()
        except Exception:
            self._rollback()
            raise
        return LoginResult(
            access_token=access_token,
            refresh_token=raw_successor,
            token_type="bearer",
            expires_in=expires_in,
        )

    def authenticated_session(self, access_token: str) -> tuple[uuid.UUID, uuid.UUID]:
        user_id, session_id = verify_access_token_session(
            token=access_token,
            secret_key=self._secret_key,
            issuer=self._issuer,
            audience=self._audience,
            now=self._now,
        )
        session = self._repository.get_session_for_user(
            session_id=session_id, user_id=user_id
        )
        if session is None or session.revoked_at is not None or session.expires_at <= self._now():
            raise AuthenticatedUserUnavailable
        return user_id, session_id

    def logout(self, *, user_id: uuid.UUID, session_id: uuid.UUID) -> bool:
        revoked = self._repository.revoke_session_for_user(
            session_id=session_id, user_id=user_id, revoked_at=self._now()
        )
        if revoked:
            try:
                self._commit()
            except Exception:
                self._rollback()
                raise
        return revoked

    def list_sessions(
        self, *, user_id: uuid.UUID, current_session_id: uuid.UUID
    ) -> list[SessionResponse]:
        return [
            SessionResponse(
                id=session.id,
                created_at=session.created_at,
                last_seen_at=session.last_seen_at,
                expires_at=session.expires_at,
                revoked_at=session.revoked_at,
                device_label=session.device_label,
                is_current=session.id == current_session_id,
            )
            for session in self._repository.list_sessions_for_user(user_id)
        ]

    def revoke_session(
        self, *, user_id: uuid.UUID, session_id: uuid.UUID, current_session_id: uuid.UUID
    ) -> bool:
        if session_id == current_session_id:
            raise CurrentSessionCannotBeRevoked
        return self.logout(user_id=user_id, session_id=session_id)

    def _active_user_role(self, user_id: uuid.UUID) -> str:
        user = self._repository.get_user_by_id(user_id)
        if user is None or not user.is_active:
            raise InvalidRefreshToken
        return user.role

    def _login_bucket_digests(
        self, *, normalized_email: str, source: str
    ) -> tuple[str, str]:
        def digest(value: str) -> str:
            return hmac.new(
                self._secret_key.encode("utf-8"),
                value.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()

        return (
            digest(f"login-principal:v1:{normalized_email}"),
            digest(f"login-source:v1:{source}"),
        )

    def current_user(self, access_token: str) -> CurrentUserResponse:
        user_id = verify_access_token(
            token=access_token,
            secret_key=self._secret_key,
            issuer=self._issuer,
            audience=self._audience,
            now=self._now,
        )
        user = self._repository.get_user_by_id(user_id)
        if user is None or not user.is_active:
            raise AuthenticatedUserUnavailable
        return CurrentUserResponse.model_validate(user)


class AccountExists(ValueError):
    """Registration cannot replace credentials, including those of disabled accounts."""


class RegistrationService:
    def __init__(self, *, repository: AuthRepository, commit: Callable[[], None],
                 rollback: Callable[[], None], now: Callable[[], datetime] | None = None) -> None:
        self._repository = repository
        self._now = now or (lambda: datetime.now(UTC))
        self._commit = commit
        self._rollback = rollback

    def register(self, *, email: str, password: str) -> None:
        from sqlalchemy.exc import IntegrityError

        normalized = email.strip().lower()
        if self._repository.get_user_by_email(normalized) is not None:
            raise AccountExists
        now = self._now()
        try:
            self._repository.add_user(User(
                id=uuid.uuid4(), email=normalized, password_hash=hash_password(password),
                role=UserRole.USER.value, is_active=True, email_verified_at=None,
                created_at=now, updated_at=now,
            ))
            self._commit()
        except IntegrityError as exc:
            self._rollback()
            if getattr(exc.orig, "sqlstate", None) == "23505":
                raise AccountExists from None
            raise
        except Exception:
            self._rollback()
            raise
