import pytest


@pytest.mark.asyncio
async def test_admin_profile_customer_crud_password_and_wallet_adjust(client) -> None:
    # 1. Register tenant & test Admin Update Profile + Change Password
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Star Ops",
            "tenant_slug": "star-ops-28",
            "full_name": "Old Admin Name",
            "email": "ops28@example.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    upd = await client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"full_name": "Prem Admin"},
    )
    assert upd.status_code == 200
    assert upd.json()["full_name"] == "Prem Admin"

    chg = await client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"current_password": "Password123!", "new_password": "NewStrongPass99!"},
    )
    assert chg.status_code == 200

    relogin = await client.post(
        "/api/v1/auth/login",
        json={"email": "ops28@example.com", "password": "NewStrongPass99!"},
    )
    assert relogin.status_code == 200

    # 2. Admin adds a Customer manually
    cust = await client.post(
        "/api/v1/customers",
        headers=headers,
        json={
            "display_name": "Rohan Kumar",
            "phone": "+919876543210",
            "email": "rohan@example.com",
            "password": "CustPass123",
            "long_memory_summary": "VIP customer from Delhi",
        },
    )
    assert cust.status_code == 201
    cust_id = cust.json()["id"]
    assert cust.json()["has_password"] is True
    assert cust.json()["wallet_balance_minor"] == 0

    # 3. Admin sets/resets customer password
    pw = await client.post(
        f"/api/v1/customers/{cust_id}/set-password",
        headers=headers,
        json={"new_password": "ResetCustPass456"},
    )
    assert pw.status_code == 200
    assert pw.json()["password_updated"] is True

    # 4. Admin adds (+500 INR) & deducts (-200 INR) from Customer Wallet; overdraft blocked
    add_w = await client.post(
        f"/api/v1/customers/{cust_id}/wallet/adjust",
        headers=headers,
        json={"action": "credit", "amount_minor": 50000, "reason": "Promo bonus"},
    )
    assert add_w.status_code == 200
    assert add_w.json()["balance_minor"] == 50000

    deb_w = await client.post(
        f"/api/v1/customers/{cust_id}/wallet/adjust",
        headers=headers,
        json={"action": "debit", "amount_minor": 20000, "reason": "Booking fee"},
    )
    assert deb_w.status_code == 200
    assert deb_w.json()["balance_minor"] == 30000

    over = await client.post(
        f"/api/v1/customers/{cust_id}/wallet/adjust",
        headers=headers,
        json={"action": "debit", "amount_minor": 99999, "reason": "Overdraft"},
    )
    assert over.status_code == 400

    ledger = await client.get(f"/api/v1/customers/{cust_id}/wallet/ledger", headers=headers)
    assert ledger.status_code == 200
    assert ledger.json()["balance_minor"] == 30000
    assert len(ledger.json()["entries"]) == 2
