/**
 * Запуск Python из локального окружения.
 *
 * `python` из PATH может не иметь зависимостей движка. Скрипт ищет
 * `.venv` в корне проекта и запускает интерпретатор оттуда.
 *
 * Использование:
 *   node scripts/py.mjs -m pytest tests -q
 *   node scripts/py.mjs -m mav_engine
 */

import { spawn } from 'node:child_process';
import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.join(__dirname, '..');

function resolvePython() {
  const candidates =
    process.platform === 'win32'
      ? [path.join(ROOT, '.venv', 'Scripts', 'python.exe'), 'python']
      : [path.join(ROOT, '.venv', 'bin', 'python'), 'python3', 'python'];

  for (const candidate of candidates) {
    if (candidate.includes(path.sep) && !fs.existsSync(candidate)) continue;
    return candidate;
  }
  return 'python';
}

const python = resolvePython();
const args = process.argv.slice(2);

const child = spawn(python, args, {
  cwd: ROOT,
  stdio: 'inherit',
  env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
  windowsHide: true,
});

child.on('exit', (code) => process.exit(code ?? 1));
child.on('error', (error) => {
  console.error(`Не удалось запустить Python (${python}): ${error.message}`);
  console.error('Создайте окружение: python -m venv .venv');
  process.exit(1);
});
