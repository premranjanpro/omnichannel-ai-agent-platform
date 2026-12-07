"""Global Role Catalog, Industry Default Role Mapping, and Tenant Role Seeding Helpers."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.database.models import TenantControlConfig, TenantRole
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

ALL_MENU_KEYS: list[str] = [
    "dashboard",
    "agents",
    "models",
    "flows",
    "rag",
    "catalog",
    "plugins",
    "apis",
    "wa",
    "templates",
    "voice",
    "roles",
    "contacts",
    "customers",
    "inbox",
    "approvals",
    "evals",
    "campaigns",
    "payments",
    "team",
    "reports",
    "autopilot",
]


def default_audience_limits(role_key: str, *, allow_payment: bool = True) -> dict[str, Any]:
    """Strict safety limits for end-user/chat roles so visitors cannot alter RAG or delete records."""
    risks = ["read", "write"] if allow_payment else ["read"]
    return {
        "can_modify_rag": False,
        "can_delete_records": False,
        "can_export_data": False,
        "can_manage_roles": False,
        "allowed_kb_roles": ["all", role_key],
        "allowed_tool_risk_levels": risks,
        "max_daily_messages": 250,
        "max_payment_inr": 100000 if allow_payment else 0,
    }


def _staff_limits(
    *,
    can_modify_rag: bool,
    can_delete_records: bool,
    can_export_data: bool = True,
    can_manage_roles: bool = False,
) -> dict[str, Any]:
    return {
        "can_modify_rag": can_modify_rag,
        "can_delete_records": can_delete_records,
        "can_export_data": can_export_data,
        "can_manage_roles": can_manage_roles,
        "allowed_kb_roles": ["all", "*"],
        "allowed_tool_risk_levels": ["read", "write", "admin"] if can_delete_records else ["read", "write"],
        "max_daily_messages": 0,
        "max_payment_inr": 0,
    }


GLOBAL_STAFF_ROLE_SPECS: list[dict[str, Any]] = [
    {
        "role_key": "owner",
        "display_name": "Owner (Full Access)",
        "industry": "general",
        "description": "Full workspace control including RAG, billing, roles, team, and record deletion.",
        "is_system": True,
        "template_public": True,
        "menu_permissions": {"*": ["read", "add", "edit", "delete"]},
        "limits": _staff_limits(
            can_modify_rag=True,
            can_delete_records=True,
            can_export_data=True,
            can_manage_roles=True,
        ),
    },
    {
        "role_key": "admin",
        "display_name": "Operations Admin",
        "industry": "general",
        "description": "Manages agents, RAG knowledge, workflows, roles, and team without altering owner billing.",
        "is_system": True,
        "template_public": True,
        "menu_permissions": {
            k: ["read", "add", "edit", "delete"] if k not in {"payments"} else ["read"]
            for k in ALL_MENU_KEYS
        },
        "limits": _staff_limits(
            can_modify_rag=True,
            can_delete_records=True,
            can_export_data=True,
            can_manage_roles=True,
        ),
    },
    {
        "role_key": "manager",
        "display_name": "Support & Ops Manager",
        "industry": "general",
        "description": "Operates inbox, customers, leads, and campaigns; can add RAG docs but cannot edit or delete existing RAG KBs.",
        "is_system": False,
        "template_public": True,
        "menu_permissions": {
            "dashboard": ["read"],
            "autopilot": ["read"],
            "agents": ["read", "add", "edit"],
            "flows": ["read", "add", "edit"],
            "rag": ["read", "add"],
            "roles": ["read"],
            "customers": ["read", "add", "edit"],
            "inbox": ["read", "add", "edit"],
            "approvals": ["read", "edit"],
            "campaigns": ["read", "add", "edit"],
            "wa": ["read", "add"],
            "templates": ["read", "add"],
            "contacts": ["read"],
            "reports": ["read"],
        },
        "limits": _staff_limits(
            can_modify_rag=True,
            can_delete_records=False,
            can_export_data=True,
            can_manage_roles=False,
        ),
    },
    {
        "role_key": "rag_editor",
        "display_name": "Knowledge & Content Editor (No Delete)",
        "industry": "general",
        "description": "Curates RAG knowledge bases and agent prompts without permission to delete KBs, documents, or customers.",
        "is_system": False,
        "template_public": True,
        "menu_permissions": {
            "dashboard": ["read"],
            "agents": ["read", "edit"],
            "flows": ["read", "add", "edit"],
            "rag": ["read", "add", "edit"],
            "evals": ["read", "add"],
        },
        "limits": _staff_limits(
            can_modify_rag=True,
            can_delete_records=False,
            can_export_data=False,
            can_manage_roles=False,
        ),
    },
    {
        "role_key": "operator",
        "display_name": "Frontdesk / Live Operator",
        "industry": "general",
        "description": "Handles live customer inbox, WhatsApp replies, voice calls, and customer records; blocked from RAG & settings.",
        "is_system": False,
        "template_public": True,
        "menu_permissions": {
            "inbox": ["read", "add", "edit"],
            "customers": ["read", "add", "edit"],
            "approvals": ["read", "edit"],
            "contacts": ["read", "add"],
            "wa": ["read", "add"],
            "voice": ["read"],
        },
        "limits": _staff_limits(
            can_modify_rag=False,
            can_delete_records=False,
            can_export_data=False,
            can_manage_roles=False,
        ),
    },
    {
        "role_key": "viewer",
        "display_name": "Read-Only Auditor",
        "industry": "general",
        "description": "Strict read-only visibility across dashboards, inbox, evaluations, and reports.",
        "is_system": False,
        "template_public": True,
        "menu_permissions": {
            "dashboard": ["read"],
            "autopilot": ["read"],
            "inbox": ["read"],
            "customers": ["read"],
            "evals": ["read"],
            "reports": ["read"],
            "payments": ["read"],
        },
        "limits": _staff_limits(
            can_modify_rag=False,
            can_delete_records=False,
            can_export_data=False,
            can_manage_roles=False,
        ),
    },
    {
        "role_key": "finance_reviewer",
        "display_name": "Finance & Payout Reviewer",
        "industry": "general",
        "description": "Superadmin private template for enterprise payout & invoice auditors (publish via Superadmin Console).",
        "is_system": False,
        "template_public": False,
        "menu_permissions": {
            "dashboard": ["read"],
            "payments": ["read", "edit"],
            "customers": ["read"],
            "reports": ["read"],
        },
        "limits": _staff_limits(
            can_modify_rag=False,
            can_delete_records=False,
            can_export_data=True,
            can_manage_roles=False,
        ),
    },
]

# Multi-industry end-user roles; each industry lists [(role_key, display_name, description, is_default_public, template_public)]
GLOBAL_INDUSTRY_ROLE_SPECS: dict[str, list[tuple[str, str, str, bool, bool]]] = {
    "general": [
        ("customer", "Customer", "Default visitor / customer role for public chat registration & inquiries.", True, True),
        ("partner", "Partner / Vendor", "External business partner or vendor account.", False, True),
        ("vip_member", "VIP / Priority Member", "Superadmin private tier template for priority customers.", False, False),
    ],
    "cab": [
        ("customer", "Passenger / Rider", "Default chat visitor role — books rides, checks fares, pays advances.", True, True),
        ("driver", "Driver Partner", "Checks driver trips, payouts, settlements, and ride broadcasts.", False, True),
        ("vendor", "Fleet Vendor", "Manages multi-car fleet vehicles and vendor settlements.", False, True),
        ("corporate", "Corporate Client", "Employee commute bookings and monthly GST invoices.", False, True),
    ],
    "hospital": [
        ("patient", "Patient", "Default chat visitor role — OPD appointments, lab reports, billing & TPA queries.", True, True),
        ("doctor", "Doctor", "OPD schedule, triage protocols & doctor lookup.", False, True),
        ("staff", "Hospital Staff", "Ward coordination & internal hospital SOPs.", False, True),
    ],
    "school": [
        ("parent", "Parent / Guardian", "Default chat visitor role — admissions, fee payment & bus tracking.", True, True),
        ("student", "Student", "Timetable, exam schedule, notices & library rules.", False, True),
        ("teacher", "Faculty / Teacher", "Class roster, leave & faculty circulars.", False, True),
    ],
    "hotel": [
        ("guest", "Hotel Guest", "Default chat visitor role — room availability, booking, check-in & concierge.", True, True),
        ("corporate", "Corporate Booker", "Conference halls & bulk corporate room blocks.", False, True),
        ("travel_agent", "Travel Partner", "B2B travel agent rates & commission vouchers.", False, True),
        ("housekeeping", "Housekeeping Staff", "Room readiness & maintenance SOPs.", False, True),
    ],
    "ecommerce": [
        ("customer", "Shopper / Customer", "Default chat visitor role — product quotes, orders, returns & payments.", True, True),
        ("vendor", "Seller / Merchant", "Catalog management, payouts & marketplace policies.", False, True),
        ("driver", "Delivery Partner", "Pickup/drop routes & COD settlements.", False, True),
    ],
    "shop": [
        ("customer", "Shopper / Customer", "Default chat visitor role — product catalog, orders, returns & wallet.", True, True),
        ("vendor", "Seller / Merchant", "Inventory sync, payouts & commission.", False, True),
        ("driver", "Delivery Partner", "Delivery routes & COD settlements.", False, True),
    ],
    "salon": [
        ("customer", "Salon Client / Member", "Default chat visitor role — treatments, memberships & slot bookings.", True, True),
        ("stylist", "Stylist / Therapist", "Appointment schedules, service SOPs & incentives.", False, True),
    ],
    "realestate": [
        ("customer", "Property Buyer / Tenant", "Default chat visitor role — projects, budgets, quotes & site visits.", True, True),
        ("broker", "Channel Partner / Broker", "RERA lead registration & brokerage payouts.", False, True),
    ],
    "finance": [
        ("customer", "Loan / Insurance Applicant", "Default chat visitor role — EMI/premium quotes, eligibility & KYC.", True, True),
        ("advisor", "Financial Advisor / DSA", "Commission slabs, product circulars & payouts.", False, True),
    ],
    "travel": [
        ("customer", "Traveler / Tourist", "Default chat visitor role — tour quotes, itineraries & bookings.", True, True),
        ("travel_agent", "Travel Sub-Agent", "B2B net rates, group departures & vouchers.", False, True),
    ],
    "auto": [
        ("customer", "Vehicle Owner", "Default chat visitor role — EV/service bookings, estimates & warranty.", True, True),
        ("technician", "Service Advisor", "Job-card SOPs & spare parts lookup.", False, True),
    ],
}


def resolve_default_public_role_for_industry(industry: str) -> str:
    ind = (industry or "general").strip().lower()
    specs = GLOBAL_INDUSTRY_ROLE_SPECS.get(ind) or GLOBAL_INDUSTRY_ROLE_SPECS["general"]
    for role_key, _, _, is_def, is_pub in specs:
        if is_def and is_pub:
            return role_key
    return specs[0][0] if specs else "customer"


async def ensure_global_role_templates(session: AsyncSession) -> None:
    """Idempotently seed Superadmin-managed global Staff and Industry Audience role templates."""
    existing_rows = (
        await session.execute(select(TenantRole).where(TenantRole.tenant_id.is_(None)))
    ).scalars().all()
    existing_map = {(r.role_key, r.industry, r.role_scope): r for r in existing_rows}

    added = False
    for spec in GLOBAL_STAFF_ROLE_SPECS:
        k = (spec["role_key"], spec["industry"], "staff")
        if k in existing_map:
            continue
        session.add(
            TenantRole(
                tenant_id=None,
                role_key=spec["role_key"],
                display_name=spec["display_name"],
                role_scope="staff",
                industry=spec["industry"],
                description=spec["description"],
                is_default_public=False,
                is_system=bool(spec["is_system"]),
                is_active=True,
                template_public=bool(spec["template_public"]),
                menu_permissions_json=dict(spec["menu_permissions"]),
                limits_json=dict(spec["limits"]),
            )
        )
        added = True

    for ind, items in GLOBAL_INDUSTRY_ROLE_SPECS.items():
        for role_key, display_name, desc, is_def, is_pub in items:
            k = (role_key, ind, "audience")
            if k in existing_map:
                continue
            session.add(
                TenantRole(
                    tenant_id=None,
                    role_key=role_key,
                    display_name=display_name,
                    role_scope="audience",
                    industry=ind,
                    description=desc,
                    is_default_public=is_def,
                    is_system=is_def,
                    is_active=True,
                    template_public=is_pub,
                    menu_permissions_json={},
                    limits_json=default_audience_limits(role_key, allow_payment=True),
                )
            )
            added = True

    if added:
        await session.commit()


async def seed_roles_for_tenant(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    industry: str,
    overwrite_default: bool = True,
) -> tuple[list[TenantRole], str]:
    """Clone active Public Global Staff & Industry Roles for a tenant and return (roles, default_public_role)."""
    ind = (industry or "general").strip().lower()
    await ensure_global_role_templates(session)

    existing_rows = (
        await session.execute(select(TenantRole).where(TenantRole.tenant_id == tenant_id))
    ).scalars().all()
    existing_keys = {r.role_key for r in existing_rows}

    global_staff = (
        await session.execute(
            select(TenantRole).where(
                TenantRole.tenant_id.is_(None),
                TenantRole.role_scope == "staff",
                TenantRole.template_public.is_(True),
                TenantRole.is_active.is_(True),
            )
        )
    ).scalars().all()

    global_audience = (
        await session.execute(
            select(TenantRole).where(
                TenantRole.tenant_id.is_(None),
                TenantRole.role_scope == "audience",
                TenantRole.industry == ind,
                TenantRole.template_public.is_(True),
                TenantRole.is_active.is_(True),
            )
        )
    ).scalars().all()
    if not global_audience:
        global_audience = (
            await session.execute(
                select(TenantRole).where(
                    TenantRole.tenant_id.is_(None),
                    TenantRole.role_scope == "audience",
                    TenantRole.industry == "general",
                    TenantRole.template_public.is_(True),
                    TenantRole.is_active.is_(True),
                )
            )
        ).scalars().all()

    created: list[TenantRole] = []
    chosen_default = resolve_default_public_role_for_industry(ind)

    for tpl in [*global_staff, *global_audience]:
        if tpl.role_key in existing_keys:
            continue
        if tpl.role_scope == "audience" and tpl.is_default_public:
            chosen_default = tpl.role_key
        clone = TenantRole(
            tenant_id=tenant_id,
            role_key=tpl.role_key,
            display_name=tpl.display_name,
            role_scope=tpl.role_scope,
            industry=tpl.industry,
            description=tpl.description,
            is_default_public=bool(tpl.is_default_public),
            is_system=bool(tpl.is_system),
            is_active=True,
            template_public=False,
            menu_permissions_json=dict(tpl.menu_permissions_json or {}),
            limits_json=dict(tpl.limits_json or {}),
            source_template_id=tpl.id,
        )
        session.add(clone)
        created.append(clone)
        existing_keys.add(tpl.role_key)

    ctrl = (
        await session.execute(
            select(TenantControlConfig).where(TenantControlConfig.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if ctrl is not None and (overwrite_default or not ctrl.default_public_role):
        ctrl.default_public_role = chosen_default

    await session.flush()
    return ([*existing_rows, *created], ctrl.default_public_role if ctrl else chosen_default)
