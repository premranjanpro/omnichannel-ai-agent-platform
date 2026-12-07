import { defineConfig } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const publicWebDir = path.resolve(__dirname, '../public-chat-web');

export default defineConfig({
  testDir: './tests/e2e',
  timeout: 45_000,
  expect: { timeout: 10_000 },
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    headless: true,
    trace: 'on-first-retry',
  },
  webServer: [
    {
      command: 'node tests/e2e/start-backend.mjs',
      url: 'http://127.0.0.1:18000/health',
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: 'npx vite --port 15173 --host 127.0.0.1',
      url: 'http://127.0.0.1:15173',
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
      env: {
        ...process.env,
        VITE_API_BASE_URL: 'http://127.0.0.1:18000',
      },
    },
    {
      command: 'npx vite --port 15174 --host 127.0.0.1',
      cwd: publicWebDir,
      url: 'http://127.0.0.1:15174',
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
      env: {
        ...process.env,
        VITE_API_BASE_URL: 'http://127.0.0.1:18000',
      },
    },
  ],
});

