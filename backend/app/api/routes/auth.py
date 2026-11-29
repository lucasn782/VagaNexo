"""Authentication endpoints: login, logout, current user, and CSRF token."""

from __future__ import annotations

import ipaddress
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.auth.dependencies import (
    ActiveUserDep,
    AuthServiceDep,
    get_current_session_and_user,
    require_csrf,
    validate_origin,
)
from app.auth.exceptions import CSRFError, MfaRequired, MfaVerificationError
from app.auth.mfa import CHALLENGE_TTL, ENROLLMENT_TTL, MfaService
from app.core.config import Settings, get_settings
from app.models.auth_session import AuthSession
from app.models.user import User
from app.schemas.auth import (
    AuthSessionResponse,
    ChangePasswordRequest,
    CSRFResponse,
    ForgotPasswordRequest,
    GenericMessageResponse,
    LoginRequest,
    LoginResponse,
    PasswordChangedResponse,
    RegisterRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    RevokeSessionsResponse,
    UserPublicResponse,
    VerifyEmailRequest,
)
from app.schemas.mfa import (
    ChallengeRequired,
    EnrollmentConfirmation,
    EnrollmentId,
    EnrollmentResponse,
    FactorRequest,
    MfaManagementRequest,
    MfaMutationResponse,
    MfaStatus,
    PasswordProof,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
MFA_COOKIE = "vaganexo_mfa_challenge"
MFA_COOKIE_PATH = "/api/v1/auth"
ProtectedSession = Annotated[tuple[AuthSession, User], Depends(require_csrf)]


def _clear_challenge_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        MFA_COOKIE,
        path=MFA_COOKIE_PATH,
        httponly=True,
        secure=settings.app_env == "production" or _cookie_secure(settings),
        samesite="strict",
    )


def _sensitive(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"


def _challenge_request(request: Request) -> str:
    validate_origin(request)
    if request.headers.get("x-mfa-request") != "1":
        raise CSRFError()
    return request.cookies.get(MFA_COOKIE) or ""


def _cookie_secure(settings: Settings) -> bool:
    if settings.auth_cookie_secure is not None:
        return settings.auth_cookie_secure
    return settings.app_env == "production"


def _set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.auth_session_cookie_name,
        value=token,
        max_age=settings.auth_session_ttl_seconds,
        httponly=True,
        secure=_cookie_secure(settings),
        samesite="lax",
        path="/",
    )


def _clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.auth_session_cookie_name,
        path="/",
        httponly=True,
        secure=_cookie_secure(settings),
        samesite="lax",
    )


def _client_ip(request: Request, settings: Settings | None = None) -> str:
    peer_ip = request.client.host if request.client is not None else "unknown"
    current = settings or get_settings()
    if peer_ip in current.auth_trusted_proxies:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            # Use the rightmost untrusted hop appended by the trusted proxy.
            hops = [hop.strip() for hop in forwarded_for.split(",") if hop.strip()]
            for hop in reversed(hops):
                if hop not in current.auth_trusted_proxies:
                    return hop
        real_ip = request.headers.get("x-real-ip")
        if real_ip and real_ip.strip():
            return real_ip.strip()
    return peer_ip


def _session_metadata(request: Request) -> tuple[str | None, str | None]:
    settings = get_settings()
    try:
        address = ipaddress.ip_address(_client_ip(request, settings))
        prefix = 24 if address.version == 4 else 64
        ip_prefix = str(ipaddress.ip_network(f"{address}/{prefix}", strict=False))
    except ValueError:
        ip_prefix = None
    user_agent = request.headers.get("user-agent", "")
    summary = "".join(char for char in user_agent if char >= " " and char != "\x7f")[:160]
    return ip_prefix, summary or None


def _check_general_rate_limit(auth_service: AuthServiceDep, request: Request) -> None:
    settings = get_settings()
    auth_service.rate_limiter.check_rate_limit(
        scope="general_auth",
        key_value=_client_ip(request),
        max_attempts=settings.auth_general_rate_limit_max_attempts,
        window_seconds=settings.auth_general_rate_limit_window_seconds,
    )


@router.post(
    "/login",
    response_model=LoginResponse | ChallengeRequired,
    summary="Authenticate user and establish an opaque session cookie",
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    auth_service: AuthServiceDep,
) -> LoginResponse | ChallengeRequired:
    validate_origin(request)
    _sensitive(response)
    ip_prefix, user_agent_summary = _session_metadata(request)
    settings = get_settings()
    previous = request.cookies.get(MFA_COOKIE)
    if previous:
        MfaService(auth_service).cancel_challenge(previous)
    try:
        user, raw_session_token, raw_csrf_token = auth_service.authenticate(
            email=payload.email,
            password=payload.password,
            client_ip=_client_ip(request),
            ip_prefix=ip_prefix,
            user_agent_summary=user_agent_summary,
        )
    except MfaRequired as pending:
        _clear_session_cookie(response, settings)
        response.set_cookie(
            MFA_COOKIE,
            pending.token,
            max_age=CHALLENGE_TTL,
            httponly=True,
            secure=settings.app_env == "production" or _cookie_secure(settings),
            samesite="strict",
            path=MFA_COOKIE_PATH,
        )
        return ChallengeRequired(expires_in=CHALLENGE_TTL)
    _clear_challenge_cookie(response, settings)
    _set_session_cookie(response, raw_session_token, settings)
    return _login_response(user, raw_csrf_token)


def _login_response(user: User, raw_csrf_token: str) -> LoginResponse:
    return LoginResponse(
        user=UserPublicResponse(
            id=user.id,
            email=user.email,
            is_active=user.is_active,
            status=user.status,
            email_verified_at=user.email_verified_at,
        ),
        csrf_token=raw_csrf_token,
    )


@router.post(
    "/register",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=GenericMessageResponse,
    summary="Register a new account and send email verification",
)
def register(
    payload: RegisterRequest,
    request: Request,
    auth_service: AuthServiceDep,
) -> GenericMessageResponse:
    validate_origin(request)
    auth_service.register_public_user(
        email=payload.email,
        client_ip=_client_ip(request),
    )
    return GenericMessageResponse(
        detail="if registration is eligible, a verification email will be sent shortly"
    )


@router.post(
    "/verify-email",
    status_code=status.HTTP_200_OK,
    response_model=GenericMessageResponse,
    summary="Consume a verification token and activate the user account",
)
def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    auth_service: AuthServiceDep,
) -> GenericMessageResponse:
    validate_origin(request)
    auth_service.verify_email(
        raw_token=payload.token,
        new_password=payload.new_password,
        client_ip=_client_ip(request),
    )
    return GenericMessageResponse(detail="email address verified; password set")


@router.post(
    "/resend-verification",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=GenericMessageResponse,
    summary="Request a new verification email for a pending account",
)
def resend_verification(
    payload: ResendVerificationRequest,
    request: Request,
    auth_service: AuthServiceDep,
) -> GenericMessageResponse:
    validate_origin(request)
    auth_service.resend_verification(
        email=payload.email,
        client_ip=_client_ip(request),
    )
    return GenericMessageResponse(
        detail="if the account is pending verification, a verification email will be sent shortly"
    )


@router.post(
    "/forgot-password",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=GenericMessageResponse,
    summary="Request a password reset email without revealing account existence",
)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    auth_service: AuthServiceDep,
) -> GenericMessageResponse:
    validate_origin(request)
    auth_service.request_password_reset(email=payload.email, client_ip=_client_ip(request))
    return GenericMessageResponse(
        detail="if the account is eligible, password reset instructions will be sent shortly"
    )


@router.post(
    "/reset-password",
    response_model=GenericMessageResponse,
    summary="Consume a single-use password reset token",
)
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    response: Response,
    auth_service: AuthServiceDep,
) -> GenericMessageResponse:
    validate_origin(request)
    auth_service.reset_password(
        raw_token=payload.token,
        new_password=payload.new_password,
        client_ip=_client_ip(request),
    )
    _clear_session_cookie(response, get_settings())
    return GenericMessageResponse(detail="password reset; sign in with your new password")


@router.post(
    "/change-password",
    response_model=PasswordChangedResponse,
    summary="Change password and rotate the current session",
)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    session_and_user: Annotated[tuple[AuthSession, User], Depends(require_csrf)],
    auth_service: AuthServiceDep,
) -> PasswordChangedResponse:
    _check_general_rate_limit(auth_service, request)
    current_session, user = session_and_user
    ip_prefix, user_agent_summary = _session_metadata(request)
    raw_session_token, csrf_token = auth_service.change_password(
        user_id=user.id,
        current_session=current_session,
        current_password=payload.current_password,
        new_password=payload.new_password,
        ip_prefix=ip_prefix,
        user_agent_summary=user_agent_summary,
    )
    _set_session_cookie(response, raw_session_token, get_settings())
    return PasswordChangedResponse(
        detail="password changed",
        csrf_token=csrf_token,
    )


@router.get(
    "/sessions",
    response_model=list[AuthSessionResponse],
    summary="List the current user's active sessions",
)
def list_sessions(
    request: Request,
    session_and_user: Annotated[tuple[AuthSession, User], Depends(get_current_session_and_user)],
    auth_service: AuthServiceDep,
) -> list[AuthSessionResponse]:
    _check_general_rate_limit(auth_service, request)
    current_session, user = session_and_user
    return [
        AuthSessionResponse(
            id=item.id,
            created_at=item.created_at,
            last_seen_at=item.last_seen_at,
            expires_at=item.expires_at,
            is_current=item.id == current_session.id,
            ip_prefix=item.ip_prefix,
            user_agent_summary=item.user_agent_summary,
        )
        for item in auth_service.list_active_sessions(user_id=user.id)
    ]


@router.post(
    "/sessions/revoke-others",
    response_model=RevokeSessionsResponse,
    summary="Revoke every active session except the current one",
)
def revoke_other_sessions(
    request: Request,
    session_and_user: Annotated[tuple[AuthSession, User], Depends(require_csrf)],
    auth_service: AuthServiceDep,
) -> RevokeSessionsResponse:
    _check_general_rate_limit(auth_service, request)
    current_session, user = session_and_user
    count = auth_service.revoke_other_sessions(
        user_id=user.id,
        current_session_id=current_session.id,
    )
    return RevokeSessionsResponse(revoked_count=count)


@router.delete(
    "/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Revoke one session owned by the current user",
)
def revoke_session(
    session_id: UUID,
    request: Request,
    session_and_user: Annotated[tuple[AuthSession, User], Depends(require_csrf)],
    auth_service: AuthServiceDep,
) -> Response:
    _check_general_rate_limit(auth_service, request)
    current_session, user = session_and_user
    if not auth_service.revoke_owned_session(user_id=user.id, session_id=session_id):
        raise HTTPException(status_code=404, detail="session not found")
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    if session_id == current_session.id:
        _clear_session_cookie(response, get_settings())
    return response


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Revoke the active session and clear the session cookie",
)
def logout(
    request: Request,
    auth_service: AuthServiceDep,
) -> Response:
    settings = get_settings()
    raw_session = request.cookies.get(settings.auth_session_cookie_name)
    pending = request.cookies.get(MFA_COOKIE)
    if raw_session or not pending:
        identity = auth_service.get_active_session(raw_session)
        auth_session, _ = require_csrf(request, identity)
        auth_service.revoke_session(auth_session)
    else:
        _challenge_request(request)
    if pending:
        MfaService(auth_service).cancel_challenge(pending)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_challenge_cookie(response, settings)
    _clear_session_cookie(response, settings)
    return response


@router.get(
    "/me",
    response_model=UserPublicResponse,
    summary="Return the currently authenticated user",
)
def read_me(current_user: ActiveUserDep) -> UserPublicResponse:
    return UserPublicResponse(
        id=current_user.id,
        email=current_user.email,
        is_active=current_user.is_active,
        status=current_user.status,
        email_verified_at=current_user.email_verified_at,
    )


@router.get(
    "/csrf",
    response_model=CSRFResponse,
    summary="Issue or rotate the CSRF token for the active session",
)
def read_csrf(
    request: Request,
    session_and_user: Annotated[tuple[AuthSession, User], Depends(get_current_session_and_user)],
    auth_service: AuthServiceDep,
) -> CSRFResponse:
    validate_origin(request)
    auth_session, _ = session_and_user
    csrf_token = auth_service.issue_csrf_token(auth_session)
    return CSRFResponse(csrf_token=csrf_token)


@router.post("/mfa/challenge/verify", response_model=LoginResponse)
def verify_mfa(
    payload: FactorRequest,
    request: Request,
    response: Response,
    auth_service: AuthServiceDep,
) -> LoginResponse:
    raw = _challenge_request(request)
    if not raw:
        raise MfaVerificationError()
    prefix, agent = _session_metadata(request)
    user, token, csrf = MfaService(auth_service).verify(
        raw, payload.method, payload.code, _client_ip(request), prefix, agent
    )
    _sensitive(response)
    _clear_challenge_cookie(response, get_settings())
    _set_session_cookie(response, token, get_settings())
    return _login_response(user, csrf)


@router.post("/mfa/challenge/cancel", status_code=204, response_class=Response)
def cancel_mfa_challenge(request: Request, auth_service: AuthServiceDep) -> Response:
    raw = _challenge_request(request)
    if raw:
        MfaService(auth_service).cancel_challenge(raw)
    response = Response(status_code=204)
    _sensitive(response)
    _clear_challenge_cookie(response, get_settings())
    return response


@router.get("/mfa/status", response_model=MfaStatus)
def mfa_status(user: ActiveUserDep, response: Response, auth_service: AuthServiceDep) -> MfaStatus:
    _sensitive(response)
    enabled_at, remaining = MfaService(auth_service).status(user.id)
    return MfaStatus(
        enabled=enabled_at is not None,
        enabled_at=enabled_at,
        method="totp" if enabled_at is not None else None,
        recovery_codes_remaining=remaining,
    )


@router.post("/mfa/enrollment/start", response_model=EnrollmentResponse)
def start_mfa_enrollment(
    payload: PasswordProof,
    request: Request,
    response: Response,
    identity: ProtectedSession,
    auth_service: AuthServiceDep,
) -> EnrollmentResponse:
    session, user = identity
    enrollment_id, secret, uri, qr = MfaService(auth_service).start(
        session, user.id, payload.current_password, _client_ip(request)
    )
    _sensitive(response)
    return EnrollmentResponse(
        enrollment_id=enrollment_id,
        manual_key=secret,
        provisioning_uri=uri,
        qr_png=qr,
        expires_in=ENROLLMENT_TTL,
    )


@router.post("/mfa/enrollment/confirm", response_model=MfaMutationResponse)
def confirm_mfa_enrollment(
    payload: EnrollmentConfirmation,
    request: Request,
    response: Response,
    identity: ProtectedSession,
    auth_service: AuthServiceDep,
) -> MfaMutationResponse:
    session, user = identity
    token, csrf, codes = MfaService(auth_service).confirm(
        session, user.id, payload.enrollment_id, payload.code, _client_ip(request)
    )
    _sensitive(response)
    _set_session_cookie(response, token, get_settings())
    return MfaMutationResponse(csrf_token=csrf, recovery_codes=codes)


@router.post("/mfa/enrollment/cancel", status_code=204, response_class=Response)
def cancel_mfa_enrollment(
    payload: EnrollmentId,
    identity: ProtectedSession,
    auth_service: AuthServiceDep,
) -> Response:
    session, user = identity
    MfaService(auth_service).cancel_enrollment(session, user.id, payload.enrollment_id)
    return Response(status_code=204)


@router.post("/mfa/disable", response_model=MfaMutationResponse)
@router.post("/mfa/recovery-codes/regenerate", response_model=MfaMutationResponse)
def manage_mfa(
    payload: MfaManagementRequest,
    request: Request,
    response: Response,
    identity: ProtectedSession,
    auth_service: AuthServiceDep,
) -> MfaMutationResponse:
    session, user = identity
    token, csrf, codes = MfaService(auth_service).manage(
        session,
        user.id,
        payload.current_password,
        payload.method,
        payload.code,
        request.url.path.endswith("/disable"),
        _client_ip(request),
    )
    _sensitive(response)
    _set_session_cookie(response, token, get_settings())
    _clear_challenge_cookie(response, get_settings())
    return MfaMutationResponse(csrf_token=csrf, recovery_codes=codes)
