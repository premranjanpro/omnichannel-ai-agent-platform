from typing import Any
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field


class RegisterTenantRequest(BaseModel):
    tenant_name: str = Field(min_length=2, max_length=120)
    tenant_slug: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9-]+$")
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    industry: str = Field(default="general", max_length=64)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    tenant_slug: str | None = None
    mfa_code: str | None = Field(default=None, min_length=6, max_length=12)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: UUID
    email: EmailStr
    is_superadmin: bool
    tenant_id: UUID | None = None
    tenant_slug: str | None = None
    role: str | None = None


class MeResponse(BaseModel):
    user_id: UUID
    email: EmailStr
    full_name: str
    is_superadmin: bool
    email_verified: bool = False
    active_tenant_id: UUID | None = None
    active_tenant_slug: str | None = None
    role: str | None = None
    role_display_name: str = ""
    allowed_menus: list[str] = Field(default_factory=lambda: ["*"])
    menu_permissions: dict[str, list[str]] = Field(default_factory=lambda: {"*": ["read", "add", "edit", "delete"]})
    role_limits: dict[str, Any] = Field(default_factory=dict)
    impersonated_by: UUID | None = None


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    code: str = Field(min_length=4, max_length=12)


class ResendVerificationRequest(BaseModel):
    email: EmailStr


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    code: str = Field(min_length=4, max_length=12)
    new_password: str = Field(min_length=8, max_length=128)


class UpdateMeRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class RotatePasswordRequest(BaseModel):
    email: EmailStr
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class BootstrapSuperadminRequest(BaseModel):
    bootstrap_token: str = Field(min_length=16, max_length=256)
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=12, max_length=128)


class MfaVerifyRequest(BaseModel):
    code: str = Field(min_length=6, max_length=12)


class InviteMemberRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(default="operator", min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    allowed_menus: list[str] | None = None
    menu_permissions: dict[str, list[str]] | None = None


class MemberResponse(BaseModel):
    user_id: UUID
    email: EmailStr
    full_name: str
    role: str
    allowed_menus: list[str] = Field(default_factory=lambda: ["*"])
    menu_permissions: dict[str, list[str]] = Field(default_factory=dict)
