import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  testMatch: 'clarification.spec.ts',
  workers: 1,
  retries: 0,
  timeout: 30_000,
  use: { baseURL: 'http://127.0.0.1:5197', trace: 'retain-on-failure' },
  webServer: [
    {
      cwd: '../backend',
      command: 'cd .. && docker compose up -d --wait postgres-test mailpit && cd backend && .venv/bin/python tests/run_pg.py --env-file .env.test.example -- .venv/bin/python scripts/run_initialized_app.py --prepare-only && .venv/bin/python tests/run_pg.py --env-file .env.test.example -- .venv/bin/python -m tests.agent.serve_clarification --port 18990',
      env: { ...process.env, SMTP_HOST: '127.0.0.1', SMTP_PORT: '1025', NO_PROXY: '127.0.0.1,localhost,::1', CORS_ORIGINS: '["http://127.0.0.1:5197"]', REASONING_PROVIDER_MODE: 'fake', MEMORY_PROVIDER_MODE: 'fake', VISION_PROVIDER_MODE: 'fake', EMBEDDING_PROVIDER_MODE: 'fake' },
      url: 'http://127.0.0.1:18990/api/v1/health',
      timeout: 120_000,
      reuseExistingServer: false,
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 5197 --strictPort',
      env: { ...process.env, VITE_DEV_API_PROXY_TARGET: 'http://127.0.0.1:18990' },
      url: 'http://127.0.0.1:5197',
      reuseExistingServer: false,
    },
  ],
})
