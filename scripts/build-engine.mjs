/**
 * Сборка движка в самостоятельную папку (PyInstaller).
 *
 * Результат: build/engine/mav-engine/ — папка с mav-engine(.exe) и интерфейсом
 * внутри. electron-builder кладёт её в resources/engine, и приложению не нужен
 * Python на компьютере пользователя (ADR-0008).
 *
 * В сборку входят движок piper-ru (piper-tts, onnxruntime) и голос «Денис».
 * Тяжёлые движки не входят: они ставятся по требованию (ADR-0016).
 * Сборка идёт через engine/mav-engine.spec: там фикс CRT-библиотек, без
 * которого onnxruntime падает с 0xC0000005.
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
const SPEC = path.join(ROOT, 'engine', 'mav-engine.spec');
const TIMEOUT_MS = 30 * 60 * 1000;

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

const args = [
  path.join(ROOT, 'scripts', 'py.mjs'),
  '-m', 'PyInstaller',
  '--noconfirm', '--clean',
  '--distpath', OUT,
  '--workpath', WORK,
  SPEC,
];

console.log('Сборка движка через mav-engine.spec');
fs.rmSync(OUT, { recursive: true, force: true });
const result = spawnSync(process.execPath, args, {
  cwd: ROOT,
  stdio: 'inherit',
  timeout: TIMEOUT_MS,
  // Спецификация читает папку с моделями от корня репозитория.
  env: { ...process.env, MAV_BUILD_MODELS: MODELS },
});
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
