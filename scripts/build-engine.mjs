/**
 * Сборка движка в самостоятельный исполняемый файл (PyInstaller).
 *
 * Результат: build/engine/mav-engine/ — папка с mav-engine(.exe) и интерфейсом
 * внутри. electron-builder кладёт её в resources/engine, и приложению не нужен
 * Python на компьютере пользователя (ADR-0008).
 *
 * В сборку входят движок piper-ru (piper-tts, onnxruntime) и голос «Денис».
 * Torch не нужен. Пакет `ruaccent` добавляется, если стоит в окружении.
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

// Голос по умолчанию кладётся в сборку: приложение говорит сразу после
// установки, без интернета. Остальные голоса докачиваются из интерфейса.
const VOICE = 'vits-piper-ru_RU-denis-medium';
const VOICE_URL = `https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/${VOICE}.tar.bz2`;
const MODELS = path.join(ROOT, 'build', 'models');

function py(code, timeout = 60000) {
  return spawnSync(process.execPath, [path.join(ROOT, 'scripts', 'py.mjs'), '-c', code], {
    cwd: ROOT,
    encoding: 'utf8',
    timeout,
    stdio: ['ignore', 'pipe', 'inherit'],
  });
}

if (!fs.existsSync(path.join(MODELS, VOICE, 'tokens.txt'))) {
  console.log(`Скачиваю голос по умолчанию: ${VOICE}`);
  fs.mkdirSync(MODELS, { recursive: true });
  const fetched = py(
    [
      'import tarfile, urllib.request',
      `with urllib.request.urlopen(${JSON.stringify(VOICE_URL)}, timeout=60) as response:`,
      '    with tarfile.open(fileobj=response, mode="r|bz2") as tar:',
      `        tar.extractall(${JSON.stringify(MODELS)}, filter="data")`,
    ].join('\n'),
    TIMEOUT_MS,
  );
  if (fetched.status !== 0) {
    console.error('Не удалось скачать голос. Проверьте доступ к github.com.');
    process.exit(1);
  }
}

// Необязательные пакеты добавляются, только если они установлены.
const optional = ['ruaccent'];
const probe = py(
  `import importlib.util as u; print(",".join(m for m in ${JSON.stringify(optional)} if u.find_spec(m)))`,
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
  '--add-data', `${path.join(MODELS, VOICE)}${sep}mav_engine/models/${VOICE}`,
  '--collect-submodules', 'uvicorn',
  // piper-tts несёт espeak-ng и его данные, onnxruntime — свои библиотеки.
  '--collect-all', 'piper',
  '--collect-all', 'onnxruntime',
  '--collect-submodules', 'cryptography',
  '--collect-submodules', 'multipart',
  '--collect-submodules', 'python_multipart',
  '--collect-data', '_soundfile_data',
  ...present.flatMap((name) => ['--collect-all', name]),
  path.join(ROOT, 'engine', 'run_engine.py'),
];

console.log(`Сборка движка. Дополнительные пакеты: ${present.join(', ') || 'нет'}`);
fs.rmSync(OUT, { recursive: true, force: true });
const result = spawnSync(process.execPath, args, { cwd: ROOT, stdio: 'inherit', timeout: TIMEOUT_MS });
if (result.status !== 0) {
  console.error('Сборка движка не удалась.');
  process.exit(result.status ?? 1);
}

// Лишнее для русского: модели иврита и арабского из piper и копия данных
// espeak-ng в папке голоса (piper берёт свои). Минус ~45 МБ.
const internal = path.join(OUT, 'mav-engine', '_internal');
for (const extra of [
  path.join(internal, 'piper', 'hebrew', 'nakdimon.onnx'),
  path.join(internal, 'piper', 'tashkeel', 'model.onnx'),
  path.join(internal, 'mav_engine', 'models', VOICE, 'espeak-ng-data'),
]) {
  fs.rmSync(extra, { recursive: true, force: true });
}

const binary = path.join(OUT, 'mav-engine', process.platform === 'win32' ? 'mav-engine.exe' : 'mav-engine');
if (!fs.existsSync(binary)) {
  console.error(`Не найден результат сборки: ${binary}`);
  process.exit(1);
}
console.log(`Готово: ${binary}`);
