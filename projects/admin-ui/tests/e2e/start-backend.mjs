import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '../../../..');
const apiDir = path.join(repoRoot, 'projects', 'agent-platform-api');
const dbFile = path.join(apiDir, 'playwright_e2e.db');

for (const candidate of [dbFile, `${dbFile}-wal`, `${dbFile}-shm`]) {
  if (fs.existsSync(candidate)) fs.rmSync(candidate, { force: true });
}

const pyCandidates = [
  process.env.E2E_PYTHON,
  path.join(repoRoot, '.venv', 'Scripts', 'python.exe'),
  path.join(repoRoot, '.venv', 'bin', 'python'),
  'python3',
  'python',
].filter(Boolean);

const pythonBin = pyCandidates.find((p) => (p.includes(path.sep) ? fs.existsSync(p) : true)) || 'python';

const env = {
  ...process.env,
  APP_ENV: 'development',
  DEV_OTP_BYPASS: 'true',
  DATABASE_URL: `sqlite+aiosqlite:///${dbFile.replace(/\\/g, '/')}`,
  CORS_ORIGINS: 'http://127.0.0.1:15173,http://localhost:15173,http://127.0.0.1:15174,http://localhost:15174',
  LLM_PROVIDER: 'mock',
  LLM_MODEL: 'mock-gpt-4o',
};

const child = spawn(
  pythonBin,
  ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '18000'],
  { cwd: apiDir, env, stdio: 'inherit' },
);

const shutdown = () => {
  if (!child.killed) child.kill('SIGTERM');
};
process.on('SIGINT', shutdown);
process.on('SIGTERM', shutdown);
child.on('exit', (code) => process.exit(code ?? 0));

