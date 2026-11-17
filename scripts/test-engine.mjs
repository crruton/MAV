/**
 * Сквозная проверка: поднять движок, дождаться /health, синтезировать, погасить.
 *
 * Запуск: npm.cmd run test:node
 * Не требует Electron и моделей: используется бэкенд stub.
 */

import { spawn } from 'node:child_process';
import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.join(__dirname, '..');

const TIMEOUT_MS = 30000;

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

function waitForPort(child) {
  return new Promise((resolve, reject) => {
    let buffer = '';
    const timer = setTimeout(() => {
      cleanup();
      reject(new Error(`Движок не сообщил порт за ${TIMEOUT_MS / 1000} с`));
    }, TIMEOUT_MS);

    const onData = (chunk) => {
      buffer += chunk.toString();
      const match = buffer.match(/PORT=(\d+)/);
      if (match) {
        cleanup();
        resolve(Number(match[1]));
      }
    };
    const onExit = (code) => {
      cleanup();
      reject(new Error(`Движок завершился с кодом ${code}: ${buffer.slice(-400)}`));
    };
    function cleanup() {
      clearTimeout(timer);
      child.stdout?.off('data', onData);
      child.off('exit', onExit);
    }
    child.stdout?.on('data', onData);
    child.on('exit', onExit);
  });
}

async function waitForHealth(port) {
  const deadline = Date.now() + TIMEOUT_MS;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/health`, {
        signal: AbortSignal.timeout(2000),
      });
      if (response.ok) return await response.json();
    } catch {
      /* движок ещё поднимается */
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`/health не ответил за ${TIMEOUT_MS / 1000} с`);
}

function stop(child) {
  if (!child || child.killed) return;
  try {
    if (process.platform === 'win32') {
      spawn('taskkill', ['/pid', String(child.pid), '/f', '/t']);
    } else {
      child.kill('SIGTERM');
    }
  } catch {
    /* процесс уже мёртв */
  }
}

const checks = [];
function check(name, condition, detail = '') {
  checks.push({ name, ok: Boolean(condition), detail });
  const mark = condition ? 'OK  ' : 'FAIL';
  console.log(`  ${mark} ${name}${detail ? ` — ${detail}` : ''}`);
}

async function main() {
  console.log('Проверка движка MAV\n');

  const python = resolvePython();
  console.log(`Python: ${python}`);

  const child = spawn(python, ['-m', 'mav_engine'], {
    cwd: path.join(ROOT, 'engine'),
    env: {
      ...process.env,
      MAV_BACKEND: 'stub',
      PYTHONIOENCODING: 'utf-8',
      PYTHONUNBUFFERED: '1',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true,
  });

  let stderr = '';
  child.stderr?.on('data', (chunk) => {
    stderr += chunk.toString();
  });

  try {
    const port = await waitForPort(child);
    console.log(`Порт: ${port}\n`);

    const health = await waitForHealth(port);
    check('движок отвечает на /health', health.status === 'ok', health.version);
    check('бэкенд stub доступен', health.backends.includes('stub'));

    const voicesResponse = await fetch(`http://127.0.0.1:${port}/v1/voices`);
    const voices = await voicesResponse.json();
    check('список голосов получен', voices.data.length >= 2, `${voices.data.length} шт.`);

    const speech = await fetch(`http://127.0.0.1:${port}/v1/audio/speech`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model: 'tts-1', input: 'Проверка API.', voice: 'alloy' }),
      signal: AbortSignal.timeout(60000),
    });
    const mp3 = Buffer.from(await speech.arrayBuffer());
    check('API /v1/audio/speech отдаёт mp3', speech.ok && mp3.length > 500, `${mp3.length} байт`);

    const ttsResponse = await fetch(`http://127.0.0.1:${port}/tts`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        text: 'Проверка синтеза. Встреча в 14:30, 5 книг и 2 рубля.',
        voice: 'sveta',
      }),
      signal: AbortSignal.timeout(60000),
    });

    if (!ttsResponse.ok) {
      const text = await ttsResponse.text();
      check('синтез выполнен', false, text.slice(0, 200));
    } else {
      const result = await ttsResponse.json();
      check('синтез выполнен', result.duration_sec > 0, `${result.duration_sec} с`);
      check('файл создан', fs.existsSync(result.path), result.path);
      check('сегментов больше одного', result.segments > 1, String(result.segments));

      const size = fs.existsSync(result.path) ? fs.statSync(result.path).size : 0;
      check('WAV не пустой', size > 1000, `${size} байт`);

      // Убираем тестовый файл.
      if (fs.existsSync(result.path)) fs.unlinkSync(result.path);
    }

    const prepareResponse = await fetch(`http://127.0.0.1:${port}/prepare`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: 'Встреча в 14:30, 5 книг.' }),
    });
    const prepared = await prepareResponse.json();
    check(
      'числа нормализованы',
      prepared.normalized.includes('четырнадцать'),
      prepared.normalized.slice(0, 60),
    );
    check('согласование падежа', prepared.normalized.includes('пять книг'));
  } catch (error) {
    check('движок запущен', false, error.message);
    if (stderr) console.error(`\nstderr движка:\n${stderr.slice(-1500)}`);
  } finally {
    stop(child);
  }

  const failed = checks.filter((c) => !c.ok);
  console.log(`\nИтог: ${checks.length - failed.length} из ${checks.length} проверок пройдено`);
  process.exit(failed.length === 0 ? 0 : 1);
}

main();
