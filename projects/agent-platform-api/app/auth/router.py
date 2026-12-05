from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, bearer_scheme, get_current_auth
from app.auth.schemas import (
    BootstrapSuperadminRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MeResponse,
    MfaVerifyRequest,
    RegisterTenantRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    RotatePasswordRequest,
    TokenResponse,
    UpdateMeRequest,
    VerifyEmailRequest,
)
from app.channels.public.customer_auth import CustomerOtpStore
from app.core.governance import enforce_tenant_governance, extract_client_ip
from app.core.mailer import (
    build_password_reset_email,
    build_verification_email,
    send_email,
)
from app.core.rate_limit import login_limiter
from app.core.security import create_access_token, hash_password, verify_password
from app.database.models import AuditLog, LoginLog, Tenant, TenantMembership, User
from app.database.session import get_db

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
email_verify_otp_store = CustomerOtpStore(ttl_seconds=900, max_attempts=5)
password_reset_otp_store = CustomerOtpStore(ttl_seconds=900, max_attempts=5)


@router.post("/register-tenant", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register_tenant(
    body: RegisterTenantRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Register a new tenant organization and its initial owner user."""
    email = body.email.strip().lower()
    existing_user = await db.execute(select(User).where(User.email == email))
    if existing_user.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    existing_tenant = await db.execute(select(Tenant).where(Tenant.slug == body.tenant_slug))
    if existing_tenant.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Tenant slug already taken"
        )

    user = User(
        email=email,
        password_hash=hash_password(body.password),
        full_name=body.full_name.strip(),
        is_active=True,
        is_superadmin=False,
    )
    tenant = Tenant(
        name=body.tenant_name.strip(),
        slug=body.tenant_slug,
        status="active",
        plan="free",
    )
    db.add_all([user, tenant])
    await db.flush()

    from app.database.models import PlatformDefaultConfig, TenantControlConfig, TenantRole, TenantUsageQuota

    default_cfg = (
        await db.execute(select(PlatformDefaultConfig).where(PlatformDefaultConfig.key == "default"))
    ).scalar_one_or_none()
    default_plan = default_cfg.plan if default_cfg else "free"
    tenant.plan = default_plan

    membership = TenantMembership(tenant_id=tenant.id, user_id=user.id, role="owner")
    quota_row = TenantUsageQuota(
        tenant_id=tenant.id,
        plan=default_plan,
        monthly_token_limit=default_cfg.monthly_token_limit if default_cfg else 100_000,
        voice_minutes_limit=default_cfg.voice_minutes_limit if default_cfg else 60,
        api_rpm_limit=default_cfg.api_rpm_limit if default_cfg else 120,
    )
    ctrl_row = TenantControlConfig(
        tenant_id=tenant.id,
        is_unlimited=default_cfg.is_unlimited if default_cfg else False,
        daily_token_limit=default_cfg.daily_token_limit if default_cfg else 25_000,
        max_agents=default_cfg.max_agents if default_cfg else 10,
        max_knowledge_bases=default_cfg.max_knowledge_bases if default_cfg else 20,
        features_json=dict(default_cfg.features_json) if default_cfg else {
            "allow_public_chat": True,
            "allow_whatsapp": True,
            "allow_voice": True,
            "allow_custom_plugins": True,
            "require_human_approval_for_email": False,
        },
    )
    audit = AuditLog(
        tenant_id=tenant.id,
        actor_user_id=user.id,
        action="tenant.registered",
        target_type="tenant",
        target_id=str(tenant.id),
        details_json={"tenant_slug": tenant.slug, "owner_email": email, "plan": default_plan},
    )
    default_role_customer = TenantRole(
        tenant_id=tenant.id,
        role_key="customer",
        display_name="Customer (Default Public)",
        industry="general",
        description="Default user type for public registration & general inquiries",
    )
    default_role_partner = TenantRole(
        tenant_id=tenant.id,
        role_key="partner",
        display_name="Partner / Vendor",
        industry="general",
        description="External business partner or vendor",
    )
    db.add_all([membership, quota_row, ctrl_row, default_role_customer, default_role_partner, audit])
    await db.commit()

    code = email_verify_otp_store.issue(f"verify:{email}")
    subj, text_body, html_body = build_verification_email(user.full_name, tenant.name, code)
    send_email(to_email=email, subject=subj, text_body=text_body, html_body=html_body)

    token = create_access_token(
        user_id=user.id,
        email=user.email,
        is_superadmin=user.is_superadmin,
        tenant_id=tenant.id,
        role="owner",
    )
    return TokenResponse(
        access_token=token,
        user_id=user.id,
        email=user.email,
        is_superadmin=user.is_superadmin,
        tenant_id=tenant.id,
        tenant_slug=tenant.slug,
        role="owner",
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Authenticate a user (or platform superuser) with IP logging and governance checks."""
    email = body.email.strip().lower()
    client_ip = extract_client_ip(request)
    user_agent = request.headers.get("user-agent", "")[:500]

    async def _log_login(
        *,
        status_val: str,
        reason: str = "",
        tenant_id=None,
        user_id=None,
    ) -> None:
        db.add(
            LoginLog(
                tenant_id=tenant_id,
                user_id=user_id,
                email=email,
                ip_address=client_ip,
                user_agent=user_agent,
                status=status_val,
                failure_reason=reason[:255],
            )
        )
        await db.commit()

    if not login_limiter.allow(f"login:{client_ip}:{email}"):
        await _log_login(status_val="failed", reason="rate_limit_exceeded")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please wait a minute and try again.",
        )
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        await _log_login(status_val="failed", reason="invalid_credentials", user_id=user.id if user else None)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password"
        )
    if not user.is_active:
        await _log_login(status_val="failed", reason="user_disabled", user_id=user.id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is disabled")
    if getattr(user, "must_rotate_password", False):
        await _log_login(status_val="failed", reason="password_rotation_required", user_id=user.id)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password rotation required before login. Use /api/v1/auth/rotate-password.",
        )
    if getattr(user, "mfa_enabled", False):
        if not body.mfa_code or not _verify_totp_for_user(user, body.mfa_code):
            await _log_login(status_val="failed", reason="mfa_required_or_invalid", user_id=user.id)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Valid MFA TOTP code required",
            )

    tenant: Tenant | None = None
    role: str | None = "platform_super_admin" if user.is_superadmin else None

    if body.tenant_slug:
        t_res = await db.execute(select(Tenant).where(Tenant.slug == body.tenant_slug))
        tenant = t_res.scalar_one_or_none()
        if tenant is None:
            await _log_login(status_val="failed", reason="tenant_not_found", user_id=user.id)
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
        if not user.is_superadmin:
            m_res = await db.execute(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == tenant.id,
                    TenantMembership.user_id == user.id,
                )
            )
            membership = m_res.scalar_one_or_none()
            if membership is None:
                await _log_login(status_val="failed", reason="not_tenant_member", tenant_id=tenant.id, user_id=user.id)
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN, detail="Not a member of this tenant"
                )
            role = membership.role
    elif not user.is_superadmin:
        m_res = await db.execute(
            select(TenantMembership, Tenant)
            .join(Tenant, Tenant.id == TenantMembership.tenant_id)
            .where(TenantMembership.user_id == user.id)
            .limit(1)
        )
        row = m_res.first()
        if row is not None:
            membership, tenant = row
            role = membership.role

    if tenant is not None:
        try:
            enforce_tenant_governance(
                tenant,
                client_ip=client_ip,
                method="GET",
                is_superadmin=user.is_superadmin,
                allow_read_only_auth=True,
            )
        except HTTPException as exc:
            await _log_login(
                status_val="failed",
                reason=str(exc.detail),
                tenant_id=tenant.id,
                user_id=user.id,
            )
            raise

    await _log_login(
        status_val="success",
        tenant_id=tenant.id if tenant else None,
        user_id=user.id,
    )

    token = create_access_token(
        user_id=user.id,
        email=user.email,
        is_superadmin=user.is_superadmin,
        tenant_id=tenant.id if tenant else None,
        role=role,
    )
    return TokenResponse(
        access_token=token,
        user_id=user.id,
        email=user.email,
        is_superadmin=user.is_superadmin,
        tenant_id=tenant.id if tenant else None,
        tenant_slug=tenant.slug if tenant else None,
        role=role,
    )


@router.get("/me", response_model=MeResponse)
async def get_me(auth: AuthContext = Depends(get_current_auth)) -> MeResponse:
    """Return current authenticated user and active tenant context."""
    return MeResponse(
        user_id=auth.user.id,
        email=auth.user.email,
        full_name=auth.user.full_name,
        is_superadmin=auth.user.is_superadmin,
        email_verified=auth.user.email_verified,
        active_tenant_id=auth.tenant.id if auth.tenant else None,
        active_tenant_slug=auth.tenant.slug if auth.tenant else None,
        role=auth.role,
        allowed_menus=auth.allowed_menus,
        menu_permissions=auth.menu_permissions,
        impersonated_by=auth.impersonated_by,
    )


@router.post("/verify-email")
async def verify_email(
    body: VerifyEmailRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, object]:
    """Verify a registered user's email address with the 6-digit OTP."""
    email = body.email.strip().lower()
    if not email_verify_otp_store.verify(f"verify:{email}", body.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired verification code"
        )
    res = await db.execute(select(User).where(User.email == email))
    user = res.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user.email_verified = True
    await db.commit()
    return {"email": email, "email_verified": True}


@router.post("/resend-verification")
async def resend_verification(
    body: ResendVerificationRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, str]:
    """Re-send the 6-digit email verification code."""
    email = body.email.strip().lower()
    res = await db.execute(select(User).where(User.email == email))
    user = res.scalar_one_or_none()
    if user is not None and not user.email_verified:
        code = email_verify_otp_store.issue(f"verify:{email}")
        subj, text_body, html_body = build_verification_email(user.full_name, "AgentOS", code)
        send_email(to_email=email, subject=subj, text_body=text_body, html_body=html_body)
    return {"status": "sent"}


@router.post("/forgot-password")
async def forgot_password(
    body: ForgotPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Send a 6-digit password reset code if the account exists (rate-limited)."""
    email = body.email.strip().lower()
    client_ip = request.client.host if request.client else "unknown"
    if not login_limiter.allow(f"forgot:{client_ip}:{email}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password reset attempts. Please wait a minute.",
        )
    res = await db.execute(select(User).where(User.email == email))
    user = res.scalar_one_or_none()
    if user is not None:
        code = password_reset_otp_store.issue(f"reset:{email}")
        subj, text_body, html_body = build_password_reset_email(user.full_name, code)
        send_email(to_email=email, subject=subj, text_body=text_body, html_body=html_body)
    return {"status": "if_account_exists_email_sent"}


@router.post("/reset-password")
async def reset_password(
    body: ResetPasswordRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, str]:
    """Reset user password using the 6-digit reset code."""
    email = body.email.strip().lower()
    if not password_reset_otp_store.verify(f"reset:{email}", body.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset code"
        )
    res = await db.execute(select(User).where(User.email == email))
    user = res.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user.password_hash = hash_password(body.new_password)
    await db.commit()
    return {"status": "password_updated"}


@router.patch("/me", response_model=MeResponse)
async def update_my_profile(
    body: UpdateMeRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> MeResponse:
    """Update the authenticated user's profile name."""
    auth.user.full_name = body.full_name.strip()
    await db.commit()
    return MeResponse(
        user_id=auth.user.id,
        email=auth.user.email,
        full_name=auth.user.full_name,
        is_superadmin=auth.user.is_superadmin,
        email_verified=auth.user.email_verified,
        active_tenant_id=auth.tenant.id if auth.tenant else None,
        active_tenant_slug=auth.tenant.slug if auth.tenant else None,
        role=auth.role,
        allowed_menus=auth.allowed_menus,
        menu_permissions=auth.menu_permissions,
        impersonated_by=auth.impersonated_by,
    )


@router.post("/change-password")
async def change_my_password(
    body: ChangePasswordRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Change the authenticated user's password after verifying current password."""
    if not verify_password(body.current_password, auth.user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect"
        )
    auth.user.password_hash = hash_password(body.new_password)
    auth.user.must_rotate_password = False
    await db.commit()
    return {"status": "password_changed"}


def _totp_code(secret_b32: str, counter: int) -> str:
    import base64
    import hashlib
    import hmac
    import struct

    key = base64.b32decode(secret_b32.upper() + "=" * ((8 - len(secret_b32) % 8) % 8))
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{code_int % 1_000_000:06d}"


def _verify_totp_for_user(user: User, code: str) -> bool:
    import hmac
    import time

    from app.core.vault import decrypt_secret_dict

    if not getattr(user, "mfa_secret_encrypted", ""):
        return False
    secret = str(decrypt_secret_dict(user.mfa_secret_encrypted).get("secret", ""))
    if not secret:
        return False
    now_step = int(time.time() // 30)
    clean_code = code.strip()
    return any(hmac.compare_digest(_totp_code(secret, now_step + delta), clean_code) for delta in (-1, 0, 1))


@router.post("/rotate-password")
async def rotate_password(
    body: RotatePasswordRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Rotate a user's password (required when must_rotate_password=True before login)."""
    email = body.email.strip().lower()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None or not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if body.new_password == body.current_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="New password must differ")
    user.password_hash = hash_password(body.new_password)
    user.must_rotate_password = False
    await db.commit()
    return {"status": "password_rotated"}


@router.post("/bootstrap-superadmin", status_code=status.HTTP_201_CREATED)
async def bootstrap_superadmin(
    body: BootstrapSuperadminRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """One-time production superadmin bootstrap using SUPERADMIN_BOOTSTRAP_TOKEN."""
    import hmac

    from app.core.config import get_settings

    expected = (get_settings().superadmin_bootstrap_token or "").strip()
    if not expected or not hmac.compare_digest(body.bootstrap_token.strip(), expected):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid bootstrap token")
    existing = (await db.execute(select(User).where(User.is_superadmin.is_(True)))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Superadmin already bootstrapped")
    user = User(
        email=body.email.strip().lower(),
        password_hash=hash_password(body.password),
        full_name=body.full_name.strip(),
        is_active=True,
        is_superadmin=True,
        email_verified=True,
        must_rotate_password=False,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return {"user_id": str(user.id), "email": user.email, "bootstrapped": True}


@router.post("/mfa/setup")
async def setup_mfa(
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Generate and store an encrypted TOTP secret for the authenticated user."""
    import base64
    import secrets

    from app.core.vault import encrypt_secret_dict

    secret_b32 = base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")
    auth.user.mfa_secret_encrypted = encrypt_secret_dict({"secret": secret_b32})
    auth.user.mfa_enabled = False
    await db.commit()
    otpauth_uri = f"otpauth://totp/AgentOS:{auth.user.email}?secret={secret_b32}&issuer=AgentOS"
    return {"secret": secret_b32, "otpauth_uri": otpauth_uri}


@router.post("/mfa/verify")
async def verify_and_enable_mfa(
    body: MfaVerifyRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    """Verify a TOTP code and enable MFA on the authenticated user's account."""
    if not _verify_totp_for_user(auth.user, body.code):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid TOTP code")
    auth.user.mfa_enabled = True
    await db.commit()
    return {"mfa_enabled": True}


@router.post("/logout")
async def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Revoke the current Bearer access token and record an immutable logout audit event."""
    from app.core.rbac import record_audit_event
    from app.core.security import revoke_access_token

    if credentials and credentials.credentials:
        revoke_access_token(credentials.credentials)
    await record_audit_event(
        db,
        tenant_id=auth.tenant.id if auth.tenant else None,
        actor_user_id=auth.user.id,
        action="auth.logout",
        target_type="user",
        target_id=str(auth.user.id),
    )
    await db.commit()
    return {"status": "logged_out"}
