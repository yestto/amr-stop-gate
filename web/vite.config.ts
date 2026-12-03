import { defineConfig } from 'vite';

export default defineConfig({
  build: { license: { fileName: 'THIRD-PARTY-NOTICES.md' } },
  server: {
    host: '127.0.0.1',
    proxy: { '/api': 'http://127.0.0.1:8765' },
  },
});
