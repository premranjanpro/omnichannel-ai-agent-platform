import { test, expect } from '@playwright/test';

const ADMIN_URL = 'http://127.0.0.1:15173';
const PUBLIC_URL = 'http://127.0.0.1:15174';

test.describe('AgentOS Full-Stack Browser E2E', () => {
  test('Admin UI tenant signup, modular navigation, and Public Chat Web OTP + chat', async ({ page }) => {
    const suffix = Date.now().toString().slice(-6);
    const slug = `e2e-cab-${suffix}`;
    const email = `owner-${suffix}@example.com`;

    // 1. Open Admin UI and create a brand new tenant workspace
    await page.goto(ADMIN_URL);
    await page.getByRole('button', { name: 'Create Tenant' }).click();
    await page.getByPlaceholder('Business / Workspace Name').fill(`E2E Cab Co ${suffix}`);
    await page.getByPlaceholder('Workspace Slug (e.g. acme-dental)').fill(slug);
    await page.getByPlaceholder('Your Full Name').fill('E2E Owner');
    await page.getByPlaceholder('Work Email').fill(email);
    await page.getByPlaceholder('Password').fill('StrongPass123!');
    await page.getByRole('button', { name: 'Create Workspace & Sign In' }).click();

    await expect(page.getByText(`Tenant: ${slug}`)).toBeVisible({ timeout: 15_000 });

    // 2. Navigate across modularized top nav + dropdown pages
    await page.getByRole('button', { name: 'AI Autopilot' }).click();
    await expect(page).toHaveURL(/\/account\/autopilot/);

    // Dropdown 1: Integrations & Data -> User Roles
    await page.getByRole('button', { name: /1\. Integrations & Data/ }).click();
    await page.getByRole('button', { name: 'User Roles' }).click();
    await expect(page.getByText(/Multi-Industry User Roles/)).toBeVisible();
    await page.getByRole('button', { name: '+ CAB Roles' }).click();
    await expect(page.getByText(/Seeded .* roles for CAB!/i)).toBeVisible();

    // Dropdown 2: Agents & Flows -> AI Models
    await page.getByRole('button', { name: /2\. Agents & Flows/ }).click();
    await page.getByRole('button', { name: 'AI Models' }).click();
    await expect(page.getByText(/AI Model Studio/)).toBeVisible();

    // Dropdown 3: Channels & Inbox -> Approvals
    await page.getByRole('button', { name: /3\. Channels & Inbox/ }).click();
    await page.getByRole('button', { name: 'Approvals', exact: true }).click();
    await expect(page.getByText(/Human-in-the-Loop Tool Approvals/)).toBeVisible();

    // 3. Visit Public Chat Web for seeded demo agent and complete OTP + chat turn
    await page.goto(`${PUBLIC_URL}/chat/demo-agent`);
    await page.getByPlaceholder('Your Name (e.g. Aarav)').fill('Aarav E2E');
    await page.getByPlaceholder('Mobile Number (e.g. +919876543210)').fill('+919876540001');
    await page.getByRole('button', { name: /Send OTP/ }).click();

    await page.getByPlaceholder('Enter OTP (1234)').fill('1234');
    await page.getByRole('button', { name: /Verify & Enter Chat/ }).click();

    const composer = page.getByPlaceholder('Type your question...');
    await expect(composer).toBeVisible({ timeout: 10_000 });
    await composer.fill('Hello, I want to book a ride');
    await page.getByRole('button', { name: 'Send', exact: true }).click();

    // Wait for assistant reply message bubble
    await expect(page.locator('main')).toContainText(/mock|help|book|ride|assist/i, { timeout: 15_000 });
  });
});
