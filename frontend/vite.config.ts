import react from '@vitejs/plugin-react';
import { loadEnv } from 'vite';
import { defineConfig } from 'vitest/config';

export default defineConfig(({ command, mode }) => {
  // A build writes VITE_API_URL into the page. Without it, the built page shows
  // "This build has no API address" instead of calling an API: say so here as well.
  if (command === 'build' && !loadEnv(mode, process.cwd(), 'VITE_').VITE_API_URL?.trim()) {
    console.warn('\nVITE_API_URL is not set: the built page will show "This build has no API address".\n');
  }
  return {
    plugins: [react()],
    server: { port: 5173 },
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test/setup.ts'],
      include: ['src/**/*.test.{ts,tsx}'],
      css: false,
    },
  };
});
