import { expect, test } from '@playwright/test';

const ADMIN_URL = process.env.ADMIN_URL || 'http://localhost:5173';
const PUBLIC_URL = process.env.PUBLIC_URL || 'http://localhost:5174';
const API_URL = process.env.API_URL || 'http://localhost:8000';

test.describe('AgentOS Multi-Tenant E2E Suite', () => {
  test('1. Superadmin login & tenant impersonation', async ({ page }) => {
    await page.goto(ADMIN_URL);
    await page.getByPlaceholder('Email').fill('premranjan.pro@gmail.com');
    await page.getByPlaceholder('Password').fill('ChangeMeSuperAdmin!2026');
    await page.locator('form button[type="submit"]').click();

    await expect(page.locator('.top-nav')).toContainText('Superuser Console');
    const tenantSelect = page.locator('header.top-header select');
    await expect(tenantSelect).toBeVisible();
    await tenantSelect.selectOption({ index: 1 });
    await expect(page.getByRole('button', { name: 'Exit Silent Login' })).toBeVisible();
  });

  test('2. Staff RBAC hides unauthorized top-menu tabs for operator', async ({ page }) => {
    await page.goto(ADMIN_URL);
    await page.getByPlaceholder('Email').fill('operator.cab@gindiahr.com');
    await page.getByPlaceholder('Password').fill('12345678');
    await page.locator('form button[type="submit"]').click();

    const nav = page.locator('.top-nav');
    await expect(nav).toContainText('Operations');
    await expect(nav).toContainText('Customers & Billing');
    await expect(nav).not.toContainText('Admin & Security');
    await expect(nav).not.toContainText('AI Studio');
    await page.locator('.top-nav').getByRole('button', { name: /Customers & Billing/i }).click();
    await expect(page.locator('.nav-dropdown')).toContainText('Customers & Wallets');
    await expect(page.locator('.nav-dropdown')).not.toContainText('Payments & Gateways');
  });

  test('3. Owner Dashboard, Audit Trail & Flow Builder work end-to-end', async ({ page }) => {
    await page.goto(ADMIN_URL);
    await page.getByPlaceholder('Email').fill('prem.cab@gindiahr.com');
    await page.getByPlaceholder('Password').fill('12345678');
    await page.locator('form button[type="submit"]').click();

    // Verify zero horizontal scroll in top-nav
    const hasNoScroll = await page.locator('.top-nav').evaluate((el) => el.scrollWidth <= el.clientWidth);
    expect(hasNoScroll).toBeTruthy();

    await page.locator('.top-nav').getByRole('button', { name: 'Dashboard' }).click();
    await expect(page.getByText('Tenant Analytics & Usage Dashboard')).toBeVisible();
    await expect(page.getByText('Active Conversations')).toBeVisible();

    await page.locator('.top-nav').getByRole('button', { name: /Admin & Security/i }).click();
    await page.locator('.nav-dropdown').getByRole('button', { name: 'Reports & Logs' }).click();
    await expect(page.getByText('Reports & Security Logs')).toBeVisible();
    await page.getByRole('button', { name: 'Audit Trail' }).click();
    await expect(page.getByText('Clear Filter')).toBeVisible();

    await page.locator('.top-nav').getByRole('button', { name: /AI Studio/i }).click();
    await page.locator('.nav-dropdown').getByRole('button', { name: 'Flow Builder' }).click();
    await expect(page.locator('button', { hasText: 'Save Flow' }).or(page.getByText('Flow Builder'))).toBeVisible();
  });

  test('4. Public Chat mobile OTP 1234 login & AI response', async ({ page, request }) => {
    const loginRes = await request.post(`${API_URL}/api/v1/auth/login`, {
      data: { email: 'prem.cab@gindiahr.com', password: '12345678' },
    });
    expect(loginRes.ok()).toBeTruthy();
    const { access_token } = await loginRes.json();

    const agentsRes = await request.get(`${API_URL}/api/v1/agents`, {
      headers: { Authorization: `Bearer ${access_token}` },
    });
    expect(agentsRes.ok()).toBeTruthy();
    const agents = await agentsRes.json();
    const publicSlug = agents[0].public_slug;

    await page.goto(`${PUBLIC_URL}/?agent=${encodeURIComponent(publicSlug)}`);
    await page.getByPlaceholder(/Your Name/i).fill('Aarav QA');
    await page.getByPlaceholder(/Mobile Number/i).fill('+919800001234');
    await page.getByRole('button', { name: /Send OTP/i }).click();
    await page.locator('input[placeholder*="OTP"]').first().fill('1234');
    await page.getByRole('button', { name: /Verify/i }).first().click();

    await page.locator('input[placeholder*="Type your question"], textarea').first().fill('What cab services do you offer?');
    await page.getByRole('button', { name: 'Send' }).click();
    await expect(page.locator('body')).toContainText(/cab|ride|Metro|Puruva|airport|outstation/i);
  });
});
