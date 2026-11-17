/**
 * Полная проверка проекта: документация, синтаксис JS, тесты движка.
 *
 * Запуск: npm.cmd run check
 */

import { spawnSync } from 'node:child_process';
import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.join(__dirname, '..');

const results = [];

function run(name, command, args, options = {}) {
  process.stdout.write(`\n=== ${name} ===\n`);
  const result = spawnSync(command, args, {
    cwd: options.cwd ?? ROOT,
    stdio: 'inherit',
    shell: false,
    env: { ...process.env, ...(options.env ?? {}) },
  });
  const ok = result.status === 0;
  results.push({ name, ok, status: result.status });
  return ok;
}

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

// 1. Документация
run('Документация', process.execPath, [path.join(ROOT, 'scripts', 'check-docs.mjs')]);

// 2. Согласованность интерфейса
run('Интерфейс', process.execPath, [path.join(ROOT, 'scripts', 'check-ui.mjs')]);

// 3. Синтаксис JS
const jsFiles = [
  path.join(ROOT, 'electron', 'main.js'),
  path.join(ROOT, 'electron', 'preload.cjs'),
  ...fs
    .readdirSync(path.join(ROOT, 'renderer'))
    .filter((name) => name.endsWith('.js'))
    .map((name) => path.join(ROOT, 'renderer', name)),
  path.join(ROOT, 'bin', 'mav.mjs'),
  path.join(ROOT, 'scripts', 'build-engine.mjs'),
  path.join(ROOT, 'scripts', 'load-test.mjs'),
  path.join(ROOT, 'scripts', 'test-engine.mjs'),
  path.join(ROOT, 'scripts', 'check-docs.mjs'),
  path.join(ROOT, 'scripts', 'check-ui.mjs'),
  path.join(ROOT, 'scripts', 'check.mjs'),
  path.join(ROOT, 'scripts', 'py.mjs'),
].filter((f) => fs.existsSync(f));

let syntaxOk = true;
for (const file of jsFiles) {
  const result = spawnSync(process.execPath, ['--check', file], { stdio: 'pipe' });
  if (result.status !== 0) {
    syntaxOk = false;
    console.error(`Синтаксическая ошибка: ${path.relative(ROOT, file)}`);
    console.error(result.stderr.toString());
  }
}
process.stdout.write(`\n=== Синтаксис JS ===\n`);
console.log(syntaxOk ? `Проверено файлов: ${jsFiles.length}` : 'Есть ошибки');
results.push({ name: 'Синтаксис JS', ok: syntaxOk });

// 3. Тесты движка
run('Тесты движка', process.execPath, [
  path.join(ROOT, 'scripts', 'py.mjs'),
  '-m',
  'pytest',
  'engine/tests',
  '-q',
]);

// --- Итог ------------------------------------------------------------------

console.log('\n=== Итог ===');
for (const result of results) {
  console.log(`  ${result.ok ? 'OK  ' : 'FAIL'} ${result.name}`);
}

const failed = results.filter((r) => !r.ok);
process.exit(failed.length === 0 ? 0 : 1);
