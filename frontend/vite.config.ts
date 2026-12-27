import { readFileSync } from 'node:fs';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Versione dell'applicazione, letta da project.version in pyproject.toml (unica fonte).
function projectVersion() {
  const source = readFileSync(new URL('../pyproject.toml', import.meta.url), 'utf-8');
  const project = /^\[project\]\s*$([\s\S]*?)(?=^\[|(?![\s\S]))/m.exec(source)?.[1] ?? '';
  const version = /^version\s*=\s*"([^"]+)"/m.exec(project)?.[1];
  if (!version) throw new Error('project.version non trovato in pyproject.toml');
  return version;
}

export default defineConfig({
  plugins: [react()],
  define: { __APP_VERSION__: JSON.stringify(projectVersion()) },
  server: {
    host: '127.0.0.1',
    proxy: { '/auth': 'http://127.0.0.1:8000', '/graphql': 'http://127.0.0.1:8000', '/exams': 'http://127.0.0.1:8000', '/events': 'http://127.0.0.1:8000', '/tables': 'http://127.0.0.1:8000', '^/r/': 'http://127.0.0.1:8000', '^/compiti/[^/]+/[a-z]+\\.(pdf|html)$': 'http://127.0.0.1:8000' },
  },
});
