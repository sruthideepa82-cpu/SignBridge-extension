import { defineConfig, loadEnv } from 'vite';
import { readFileSync, writeFileSync } from 'node:fs';
import { validateBackendOrigin } from './src/lib/backendOrigin.js';
import react from '@vitejs/plugin-react';

// The popup, captions window, offscreen page, service worker and AudioWorklet are built together. Relative paths keep
// the unpacked extension self-contained. Chrome's extension CSP forbids inline scripts, and this build emits none.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_');
  const origin = validateBackendOrigin(env.VITE_BACKEND_ORIGIN || 'http://127.0.0.1:8000');
  return {
    base: './',
    plugins: [react(), {
      name: 'backend-manifest',
      // Replace only the backend permission in the generated manifest, never add broad host access.
      writeBundle() {
        const manifest = JSON.parse(readFileSync('public/manifest.json', 'utf8'));
        manifest.host_permissions = [`${origin}/*`];
        // The public directory has already been copied when writeBundle runs.
        writeFileSync('dist/manifest.json', `${JSON.stringify(manifest, null, 2)}\n`);
      },
    }],
    build: {
      outDir: 'dist',
      emptyOutDir: true,
      rollupOptions: {
        input: {
          popup: 'popup.html',
          recognition: 'recognition.html',
          captions: 'captions.html',
          offscreen: 'offscreen.html',
          background: 'src/background.js',
          worklet: 'src/offscreen/worklet.js',
        },
        output: {
          entryFileNames: (chunk) => {
            if (chunk.name === 'background') return 'background.js';
            if (chunk.name === 'worklet') return 'worklet.js';
            return 'assets/[name]-[hash].js';
          },
          chunkFileNames: 'assets/[name]-[hash].js',
          assetFileNames: 'assets/[name]-[hash][extname]',
        },
      },
    },
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test/setup.js'],
    },
  };
});
