/**
 * Главный процесс Electron.
 *
 * Задачи:
 * 1. Открыть окно студии.
 * 2. Запустить Python-движок как дочерний процесс и узнать его порт.
 * 3. Открыть в окне интерфейс, который отдаёт движок (ADR-0006).
 * 4. Корректно остановить движок при выходе.
 */

import { app, BrowserWindow, ipcMain, session, shell } from 'electron';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.join(__dirname, '..');
const isDev = process.argv.includes('--dev');

/** Состояние движка. */
const engine = {
  process: null,
  port: null,
  ready: false,
  lastError: null,
  starting: null,
};

let mainWindow = null;

// --- Запуск движка ---------------------------------------------------------

/**
 * Команда запуска движка.
 *
 * Сборка несёт движок как готовый исполняемый файл (PyInstaller) в
 * resources/engine: Python на компьютере пользователя не нужен (ADR-0008).
 * Из исходников движок запускается через Python: venv проекта или системный.
 */
function resolveEngine() {
  const binary = process.platform === 'win32' ? 'mav-engine.exe' : 'mav-engine';
  const bundled = path.join(process.resourcesPath ?? '', 'engine', binary);
  if (fs.existsSync(bundled)) {
    return { command: bundled, args: [], cwd: path.dirname(bundled) };
  }

  const candidates =
    process.platform === 'win32'
      ? [path.join(ROOT, '.venv', 'Scripts', 'python.exe'), 'python']
      : [path.join(ROOT, '.venv', 'bin', 'python'), 'python3', 'python'];
  const python =
    candidates.find((item) => !item.includes(path.sep) || fs.existsSync(item)) ?? 'python';
  return { command: python, args: ['-m', 'mav_engine'], cwd: path.join(ROOT, 'engine') };
}

/** Дождаться строки PORT=<номер> в stdout движка. */
function waitForPort(child, timeoutMs = 30000) {
  return new Promise((resolve, reject) => {
    let buffer = '';
    const timer = setTimeout(() => {
      cleanup();
      reject(new Error(`Движок не сообщил порт за ${timeoutMs / 1000} с`));
    }, timeoutMs);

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
      reject(new Error(`Движок завершился с кодом ${code}. ${buffer.slice(-500)}`));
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

/** Проверить, что движок отвечает на /health. */
async function waitForHealth(port, timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  let lastError = null;

  while (Date.now() < deadline) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/health`, {
        signal: AbortSignal.timeout(2000),
      });
      if (response.ok) return await response.json();
    } catch (error) {
      lastError = error;
    }
    await new Promise((resolve) => setTimeout(resolve, 300));
  }

  throw new Error(
    `Движок не ответил на /health за ${timeoutMs / 1000} с. ${lastError?.message ?? ''}`,
  );
}

/** Запустить движок. Повторный вызов возвращает тот же промис. */
function startEngine() {
  if (engine.starting) return engine.starting;
  if (engine.ready && engine.port) return Promise.resolve(engine.port);

  engine.starting = (async () => {
    const { command, args, cwd } = resolveEngine();
    const env = {
      ...process.env,
      // Окно работает только с этим компьютером: адрес loopback, токен не нужен.
      MAV_HOST: '127.0.0.1',
      MAV_TOKEN: '',
      MAV_DATA_DIR: app.getPath('userData'),
      MAV_MODEL_DIR: path.join(app.getPath('userData'), 'models'),
      PYTHONIOENCODING: 'utf-8',
      PYTHONUNBUFFERED: '1',
    };

    console.log(`[engine] запуск: ${command} ${args.join(' ')}`);
    const child = spawn(command, args, {
      cwd,
      env,
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    });

    engine.process = child;

    // Хвост stderr попадает в текст ошибки на экране запуска.
    let stderrTail = '';
    child.stderr?.on('data', (chunk) => {
      const text = chunk.toString().trim();
      if (!text) return;
      stderrTail = `${stderrTail}
${text}`.slice(-400);
      console.error(`[engine] ${text}`);
    });

    // Без обработчика отсутствующий Python роняет главный процесс.
    child.on('error', (error) => {
      console.error(`[engine] не удалось запустить: ${error.message}`);
    });

    child.on('exit', (code) => {
      console.log(`[engine] завершился с кодом ${code}`);
      engine.ready = false;
      engine.port = null;
      engine.process = null;
      engine.starting = null;
      mainWindow?.webContents.send('engine:down', { code });
    });

    const port = await waitForPort(child);
    // Движок мог сообщить порт и сразу упасть: не ждём /health до таймаута.
    let onEarlyExit;
    const exited = new Promise((_resolve, reject) => {
      onEarlyExit = (code) => reject(new Error(`Движок завершился с кодом ${code}. ${stderrTail}`));
      child.once('exit', onEarlyExit);
    });
    const health = await Promise.race([waitForHealth(port), exited]);
    child.off('exit', onEarlyExit);

    engine.port = port;
    engine.ready = true;
    engine.lastError = null;
    console.log(`[engine] готов на порту ${port}, бэкенд ${health.backend}`);

    return port;
  })();

  engine.starting.catch((error) => {
    engine.lastError = error.message;
    engine.starting = null;
    console.error(`[engine] ошибка запуска: ${error.message}`);
  });

  return engine.starting;
}

/** Остановить движок. */
function stopEngine() {
  if (!engine.process) return;
  console.log('[engine] остановка');
  try {
    if (process.platform === 'win32') {
      spawn('taskkill', ['/pid', String(engine.process.pid), '/f', '/t']);
    } else {
      engine.process.kill('SIGTERM');
    }
  } catch (error) {
    console.error(`[engine] не удалось остановить: ${error.message}`);
  }
  engine.process = null;
  engine.ready = false;
  engine.port = null;
}

// --- IPC -------------------------------------------------------------------

/** Открыть в окне интерфейс, который отдаёт движок. */
async function openStudio() {
  try {
    const port = await startEngine();
    await mainWindow?.loadURL(`http://127.0.0.1:${port}/`);
    return { ok: true, port };
  } catch (error) {
    mainWindow?.webContents.send('engine:boot-error', error.message);
    return { ok: false, error: error.message };
  }
}

function registerIpc() {
  ipcMain.handle('engine:restart', async () => {
    stopEngine();
    engine.starting = null;
    return openStudio();
  });

  ipcMain.handle('engine:boot-state', () => ({ error: engine.lastError }));

  ipcMain.handle('app:info', () => ({
    version: app.getVersion(),
    platform: process.platform,
    userData: app.getPath('userData'),
    engineReady: engine.ready,
    enginePort: engine.port,
  }));
}

// --- Окно ------------------------------------------------------------------

/**
 * Полоса заголовка как в MAI Code: системная полоса скрыта, кнопки окна
 * рисуются поверх страницы, окно тянется за верхнюю панель (drag-регионы в CSS).
 */
function titleBarOptions() {
  // На macOS кнопки окна слева, а titleBarOverlay не поддержан.
  if (process.platform === 'darwin') return { titleBarStyle: 'hiddenInset' };
  return {
    titleBarStyle: 'hidden',
    titleBarOverlay: { color: '#0f1117', symbolColor: '#e8eaf2', height: 36 },
  };
}

/** Адрес своего движка: только ему доступны микрофон и буфер обмена. */
function isOwnEngine(url) {
  return Boolean(engine.port && url && url.startsWith(`http://127.0.0.1:${engine.port}/`));
}

const ALLOWED_PERMISSIONS = new Set(['media', 'clipboard-sanitized-write']);

/**
 * Микрофон нужен для записи своего голоса (ADR-0014). Разрешение выдаётся
 * только странице своего движка и только на звук.
 */
function setupPermissions() {
  session.defaultSession.setPermissionRequestHandler((contents, permission, callback, details) => {
    const url = details?.requestingUrl || contents.getURL();
    const audioOnly = permission !== 'media' || !(details?.mediaTypes ?? []).includes('video');
    callback(ALLOWED_PERMISSIONS.has(permission) && audioOnly && isOwnEngine(url));
  });
  session.defaultSession.setPermissionCheckHandler((_contents, permission, origin) =>
    ALLOWED_PERMISSIONS.has(permission) && isOwnEngine(`${origin}/`),
  );
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 380,
    minHeight: 560,
    backgroundColor: '#0f1117',
    ...titleBarOptions(),
    title: 'MAV — русская голосовая студия',
    icon: path.join(ROOT, 'assets', process.platform === 'win32' ? 'icon.ico' : 'icon.png'),
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });

  // Сначала экран запуска с диска: окно не ждёт движок.
  mainWindow.loadFile(path.join(ROOT, 'renderer', 'boot.html'));

  // Окно показывает только экран запуска и адрес своего движка.
  mainWindow.webContents.on('will-navigate', (event, url) => {
    const allowed = engine.port && url.startsWith(`http://127.0.0.1:${engine.port}/`);
    if (!allowed && !url.startsWith('file://')) event.preventDefault();
  });
  // Ссылка «схема API» открывается в браузере, остальные окна запрещены.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (isOwnEngine(url)) shell.openExternal(url);
    return { action: 'deny' };
  });

  if (isDev) mainWindow.webContents.openDevTools({ mode: 'detach' });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

// --- Жизненный цикл --------------------------------------------------------

app.whenReady().then(async () => {
  // Идентификатор приложения: без него Windows показывает иконку Electron
  // в панели задач вместо иконки MAV.
  if (process.platform === 'win32') app.setAppUserModelId('ru.mav.studio');

  registerIpc();
  setupPermissions();
  createWindow();

  // Движок стартует в фоне. Когда он готов, окно открывает его интерфейс.
  openStudio();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  stopEngine();
  if (process.platform !== 'darwin') app.quit();
});

app.on('before-quit', stopEngine);

process.on('exit', stopEngine);
