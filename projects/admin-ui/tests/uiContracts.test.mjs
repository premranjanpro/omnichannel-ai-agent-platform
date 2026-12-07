import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.resolve(__dirname, '../src');

test('apiContracts.ts defines all Phase 5 typed API helpers and endpoints', () => {
  const code = fs.readFileSync(path.join(srcDir, 'apiContracts.ts'), 'utf8');
  assert.match(code, /export function fetchConnectionCapabilities/);
  assert.match(code, /\/api\/v1\/tools\/connections\/\$\{connectionId\}\/capabilities/);
  assert.match(code, /export function applyConnectionOpenApi/);
  assert.match(code, /\/api\/v1\/tools\/connections\/\$\{connectionId\}\/apply-openapi/);
  assert.match(code, /export function runAgentPlaygroundVerify/);
  assert.match(code, /\/api\/v1\/agents\/\$\{agentId\}\/playground-verify/);
  assert.match(code, /export function runTenantOnboardingPipeline/);
  assert.match(code, /\/api\/v1\/tenants\/me\/onboarding-pipeline/);
});

test('UI components wire Capability Graph, Safe Sync, Pre-Publish Verify, and Onboarding Pipeline', () => {
  const apis = fs.readFileSync(path.join(srcDir, 'BusinessApisPage.tsx'), 'utf8');
  assert.match(apis, /fetchConnectionCapabilities/);
  assert.match(apis, /applyConnectionOpenApi/);
  assert.match(apis, /Capability Graph/);
  assert.match(apis, /Apply Safe Sync/);

  const agents = fs.readFileSync(path.join(srcDir, 'AgentsPage.tsx'), 'utf8');
  assert.match(agents, /runAgentPlaygroundVerify/);
  assert.match(agents, /Pre-Publish Verify/);
  assert.match(agents, /setViewingTemplate/);
  assert.match(agents, /Template Preview/);

  const onboarding = fs.readFileSync(path.join(srcDir, 'BusinessOnboardingBanner.tsx'), 'utf8');
  assert.match(onboarding, /runTenantOnboardingPipeline/);
  assert.match(onboarding, /Run Full Onboarding Pipeline/);
});

test('App.tsx is modularized into types, navigation utils, components, and page modules', () => {
  const appCode = fs.readFileSync(path.join(srcDir, 'App.tsx'), 'utf8');
  assert.ok(appCode.split(/\r?\n/).length < 600, 'App.tsx should stay concise (< 600 lines)');
  for (const rel of [
    'types/admin.ts',
    'constants/modelPresets.ts',
    'utils/navigation.ts',
    'components/AuthScreen.tsx',
    'components/TopNavShell.tsx',
    'components/AccountModals.tsx',
    'pages/SuperadminConsolePage.tsx',
    'pages/ModelsPage.tsx',
    'pages/RolesPage.tsx',
    'pages/ApprovalsPage.tsx',
    'pages/ContactsPage.tsx',
  ]) {
    assert.ok(fs.existsSync(path.join(srcDir, rel)), `Missing modular file: ${rel}`);
  }
});
