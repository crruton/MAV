#!/usr/bin/env node
/**
 * Лаунчер MAV: запускает сервис без Electron и открывает его в браузере.
 *
 *   mav                 запуск на этом компьютере, http://127.0.0.1:3900
 *   mav --lan           доступ из локальной сети (телефон), с ключом
 *   mav --port 4000     другой порт
 *   mav --no-open       не открывать браузер
 *   mav --data <папка>  папка данных, по умолчанию ~/.mav
 *   mav --full          поставить модель синтеза и ударения (torch, ~1 ГБ)
 *
 * При первом запуске создаёт окружение Python в папке данных и ставит движок.
 * Нужен Python 3.10–3.12.
 */

import { spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const VERSION = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8')).version;
const START_TIMEOUT_MS = 60000;
const INSTALL_TIMEOUT_MS = 30 * 60 * 1000;

function parseArgs(argv) {
  const options = { port: 3900, lan: false, open: true, data: path.join(os.homedir(), '.mav'), full: false };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--lan') options.lan = true;
    else if (arg === '--no-open') options.open = false;
    else if (arg === '--full') options.full = true;
    else if (arg === '--port') options.port = Number(argv[(i += 1)]);
    else if (arg === '--data') options.data = path.resolve(argv[(i += 1)] ?? '');
    else if (arg === '--version' || arg === '-v') {
      console.log(VERSION);
      process.exit(0);
    } else {
      const usage = fs.readFileSync(fileURLToPath(import.meta.url), 'utf8').match(/\/\*\*([\s\S]*?)\*\//)[1];
      console.log(usage.replace(/^ \* ?/gm, '').trim());
      process.exit(arg === '--help' || arg === '-h' ? 0 : 2);
    }
  }
  if (!Number.isInteger(options.port) || options.port < 1 || options.port > 65535) {
    fail('Порт — целое число от 1 до 65535.');
  }
  return options;
}

function fail(message) {
  console.error(`MAV: ${message}`);
  process.exit(1);
}

/** Найти Python 3.10–3.12. Движок не поддерживает версии новее. */
function findPython() {
  const candidates = [
    process.env.MAV_PYTHON && [process.env.MAV_PYTHON],
    ['python3.12'], ['python3.11'], ['python3.10'],
    ['py', '-3.12'], ['py', '-3.11'], ['py', '-3.10'],
    ['python3'], ['python'],
  ].filter(Boolean);
  for (const [command, ...args] of candidates) {
    const probe = spawnSync(
      command,
      [...args, '-c', 'import sys; print("%d.%d" % sys.version_info[:2])'],
      { encoding: 'utf8', timeout: 15000 },
    );
    const [major, minor] = (probe.stdout ?? '').trim().split('.').map(Number);
    if (probe.status === 0 && major === 3 && minor >= 10 && minor <= 12) return [command, ...args];
  }
  fail(
    'Не найден Python 3.10–3.12. Установите его с python.org или укажите путь в MAV_PYTHON. ' +
      'Без Python подойдут Docker Compose или установщик со страницы релизов.',
  );
  return null;
}

/** Окружение Python в папке данных. Переустановка — при смене версии MAV. */
function ensureVenv(options) {
  const venv = path.join(options.data, 'venv');
  const python =
    process.platform === 'win32'
      ? path.join(venv, 'Scripts', 'python.exe')
      : path.join(venv, 'bin', 'python');
  const stamp = path.join(venv, 'mav-version');
  const wanted = `${VERSION}${options.full ? '+full' : ''}`;
  const current = fs.existsSync(stamp) ? fs.readFileSync(stamp, 'utf8').trim() : '';
  // Полная установка включает базовую: повторно ставить не нужно.
  if (fs.existsSync(python) && (current === wanted || current === `${VERSION}+full`)) return python;

  const run = (command, args) => {
    const result = spawnSync(command, args, { stdio: 'inherit', timeout: INSTALL_TIMEOUT_MS });
    if (result.status !== 0) fail(`Команда не выполнена: ${command} ${args.join(' ')}`);
  };

  fs.mkdirSync(options.data, { recursive: true });
  if (!fs.existsSync(python)) {
    const [command, ...args] = findPython();
    console.log('MAV: создаю окружение Python. Это делается один раз.');
    run(command, [...args, '-m', 'venv', venv]);
  }
  console.log(options.full ? 'MAV: ставлю движок и модель синтеза.' : 'MAV: ставлю движок.');
  const target = path.join(ROOT, 'engine') + (options.full ? '[kokoro,accent]' : '');
  const pip = [python, ['-m', 'pip', 'install', '--disable-pip-version-check', '-q', target]];
  // Сборка torch только для процессора: без неё pip тянет гигабайты CUDA.
  if (options.full) pip[1].push('--extra-index-url', 'https://download.pytorch.org/whl/cpu');
  run(...pip);
  fs.writeFileSync(stamp, wanted);
  return python;
}

function lanAddresses() {
  return Object.values(os.networkInterfaces())
    .flat()
    .filter((item) => item && item.family === 'IPv4' && !item.internal)
    .map((item) => item.address);
}

function openBrowser(url) {
  const [command, args] =
    process.platform === 'win32'
      ? ['cmd', ['/c', 'start', '', url]]
      : process.platform === 'darwin'
        ? ['open', [url]]
        : ['xdg-open', [url]];
  spawn(command, args, { stdio: 'ignore', detached: true }).on('error', () => {});
}

function main() {
  const options = parseArgs(process.argv.slice(2));
  const python = ensureVenv(options);

  const child = spawn(python, ['-m', 'mav_engine'], {
    stdio: ['ignore', 'pipe', 'inherit'],
    env: {
      ...process.env,
      MAV_PORT: String(options.port),
      MAV_HOST: options.lan ? '0.0.0.0' : '127.0.0.1',
      MAV_DATA_DIR: options.data,
      MAV_MODEL_DIR: process.env.MAV_MODEL_DIR ?? path.join(options.data, 'models'),
      MAV_WEB_DIR: path.join(ROOT, 'renderer'),
      PYTHONIOENCODING: 'utf-8',
      PYTHONUNBUFFERED: '1',
    },
  });

  let buffer = '';
  let announced = false;
  const timer = setTimeout(() => {
    if (announced) return;
    child.kill();
    fail(`Движок не запустился за ${START_TIMEOUT_MS / 1000} с.`);
  }, START_TIMEOUT_MS);

  child.stdout.on('data', (chunk) => {
    if (announced) return;
    buffer += chunk.toString();
    const port = buffer.match(/PORT=(\d+)/)?.[1];
    if (!port || (options.lan && !/TOKEN=/.test(buffer))) return;
    announced = true;
    clearTimeout(timer);

    const token = buffer.match(/TOKEN=(\S+)/)?.[1];
    const query = token ? `/?key=${encodeURIComponent(token)}` : '/';
    const local = `http://127.0.0.1:${port}${query}`;
    console.log(`\nMAV ${VERSION} запущен.`);
    console.log(`  На этом компьютере: ${local}`);
    for (const address of options.lan ? lanAddresses() : []) {
      console.log(`  С телефона в той же сети: http://${address}:${port}${query}`);
    }
    console.log('  Остановить: Ctrl+C\n');
    if (options.open) setTimeout(() => openBrowser(local), 800);
  });

  child.on('error', (error) => fail(`Не удалось запустить движок: ${error.message}`));
  child.on('exit', (code) => {
    clearTimeout(timer);
    process.exit(code ?? 1);
  });
  for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => child.kill());
}

main();
