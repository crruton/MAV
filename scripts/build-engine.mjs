/**
 * Сборка движка в самостоятельный исполняемый файл (PyInstaller).
 *
 * Результат: build/engine/mav-engine/ — папка с mav-engine(.exe) и интерфейсом
 * внутри. electron-builder кладёт её в resources/engine, и приложению не нужен
 * Python на компьютере пользователя (ADR-0008).
 *
 * Собирается то, что стоит в окружении: с `engine[kokoro,accent]` в сборку
 * попадут torch и модель ударений, без них — только бэкенд stub.
 *
 * Запуск: npm.cmd run build:engine
 * Нужен пакет pyinstaller: pip install pyinstaller
 */

import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const OUT = path.join(ROOT, 'build', 'engine');
const WORK = path.join(ROOT, 'build', 'pyinstaller');
const TIMEOUT_MS = 30 * 60 * 1000;

// PyInstaller разделяет источник и назначение: «;» на Windows, «:» иначе.
const sep = process.platform === 'win32' ? ';' : ':';

// Тяжёлые пакеты добавляются, только если они установлены.
const optional = ['kokoro', 'ruaccent', 'misaki', 'onnxruntime'];
const probe = spawnSync(
  process.execPath,
  [
    path.join(ROOT, 'scripts', 'py.mjs'),
    '-c',
    `import importlib.util as u; print(",".join(m for m in ${JSON.stringify(optional)} if u.find_spec(m)))`,
  ],
  { encoding: 'utf8', timeout: 60000 },
);
const present = (probe.stdout ?? '').trim().split(',').filter(Boolean);

const args = [
  path.join(ROOT, 'scripts', 'py.mjs'),
  '-m', 'PyInstaller',
  '--noconfirm', '--clean', '--onedir',
  '--name', 'mav-engine',
  '--distpath', OUT,
  '--workpath', WORK,
  '--specpath', WORK,
  '--paths', path.join(ROOT, 'engine'),
  '--add-data', `${path.join(ROOT, 'renderer')}${sep}mav_engine/web`,
  '--collect-submodules', 'uvicorn',
  '--collect-data', '_soundfile_data',
  '--hidden-import', 'mav_engine.backends.kokoro_ru',
  ...present.flatMap((name) => ['--collect-all', name]),
  path.join(ROOT, 'engine', 'run_engine.py'),
];

console.log(`Сборка движка. Дополнительные пакеты: ${present.join(', ') || 'нет (только stub)'}`);
fs.rmSync(OUT, { recursive: true, force: true });
const result = spawnSync(process.execPath, args, { cwd: ROOT, stdio: 'inherit', timeout: TIMEOUT_MS });
if (result.status !== 0) {
  console.error('Сборка движка не удалась.');
  process.exit(result.status ?? 1);
}

const binary = path.join(OUT, 'mav-engine', process.platform === 'win32' ? 'mav-engine.exe' : 'mav-engine');
if (!fs.existsSync(binary)) {
  console.error(`Не найден результат сборки: ${binary}`);
  process.exit(1);
}
console.log(`Готово: ${binary}`);
