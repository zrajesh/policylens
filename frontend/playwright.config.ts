import { defineConfig, devices } from '@playwright/test'

// The built app (vite preview) proxies /api to a real API server started here, so sessions, cookies
// and data isolation are tested end to end. Jobs run in-process (JOBS_PROVIDER=simulator) and every
// provider is simulated, so the API needs only Postgres, Qdrant and Redis. Ports and stores can be
// moved with E2E_* variables so a run never touches another checkout's servers or data.
const PORT = Number(process.env.E2E_PORT ?? 4173)
const API_PORT = Number(process.env.E2E_API_PORT ?? 8010)
const API_URL = `http://127.0.0.1:${API_PORT}`

const apiEnv: Record<string, string> = {
  APP_ENV: 'test',
  LOG_LEVEL: 'WARNING',
  INNGEST_DEV: '1',
  // Nothing reaches an Inngest server: jobs run inside the API process.
  INNGEST_BASE_URL: 'http://127.0.0.1:9',
  INNGEST_API_BASE: 'http://127.0.0.1:9/v1',
  JOBS_PROVIDER: 'simulator',
  DATABASE_URL: process.env.E2E_DATABASE_URL ?? 'postgresql+asyncpg://policylens@localhost:5432/policylens_test',
  QDRANT_COLLECTION: process.env.E2E_QDRANT_COLLECTION ?? 'policylens_e2e',
  // Its own Redis database, so e2e sessions never count against a development server's per-IP limits.
  REDIS_URL: process.env.E2E_REDIS_URL ?? 'redis://localhost:6379/2',
  UPLOAD_DIR: '.local/e2e/uploads',
  SIM_DIR: '.local/e2e/sim',
  // Every test is a new browser from the same address, so the per-IP limits are lifted here.
  RATE_SESSIONS_PER_IP: '100000',
  RATE_UPLOADS_PER_IP: '100000',
  RATE_QUESTIONS_PER_IP: '100000',
  ...Object.fromEntries(
    ['LLM', 'EMBEDDINGS', 'PARSER', 'RERANKER', 'STORAGE', 'EMAIL', 'MALWARE', 'OAUTH'].map((name) => [`${name}_PROVIDER`, 'simulator']),
  ),
}

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    baseURL: `http://localhost:${PORT}`,
    trace: 'off',
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 800 } } },
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
  ],
  webServer: [
    {
      command: `uv run alembic upgrade head && uv run uvicorn main:app --host 127.0.0.1 --port ${API_PORT}`,
      cwd: '..',
      url: `${API_URL}/api/v1/health`,
      env: apiEnv,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      command: `npm run build && npx vite preview --port ${PORT} --strictPort`,
      url: `http://localhost:${PORT}`,
      env: { API_URL },
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
  ],
})
