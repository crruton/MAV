/**
 * Главный процесс Electron.
 *
 * Задачи:
 * 1. Открыть окно студии.
 * 2. Запустить Python-движок как дочерний процесс и узнать его порт.
 * 3. Проксировать IPC-вызовы в HTTP движка.
 * 4. Корректно остановить движок при выходе.
 */

import { app, BrowserWindow, ipcMain, dialog, shell } from 'electron';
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

/** Найти Python: сначала venv проекта, потом системный. */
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
    const python = resolvePython();
    const env = {
      ...process.env,
      MAV_DATA_DIR: app.getPath('userData'),
      MAV_MODEL_DIR: path.join(app.getPath('userData'), 'models'),
      PYTHONIOENCODING: 'utf-8',
      PYTHONUNBUFFERED: '1',
    };

    console.log(`[engine] запуск: ${python} -m mav_engine`);
    const child = spawn(python, ['-m', 'mav_engine'], {
      cwd: path.join(ROOT, 'engine'),
      env,
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    });

    engine.process = child;

    child.stderr?.on('data', (chunk) => {
      const text = chunk.toString().trim();
      if (text) console.error(`[engine] ${text}`);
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
    const health = await waitForHealth(port);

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

// --- HTTP-помощники --------------------------------------------------------

/** Запрос к движку с таймаутом. */
async function engineFetch(pathname, options = {}, timeoutMs = 120000) {
  const port = await startEngine();
  const response = await fetch(`http://127.0.0.1:${port}${pathname}`, {
    ...options,
    signal: AbortSignal.timeout(timeoutMs),
    headers: { 'Content-Type': 'application/json', ...(options.headers ?? {}) },
  });

  const text = await response.text();
  let data;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { raw: text };
  }

  if (!response.ok) {
    const detail = data?.detail ?? `HTTP ${response.status}`;
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
  }
  return data;
}

// --- IPC -------------------------------------------------------------------

function registerIpc() {
  ipcMain.handle('engine:health', async () => {
    try {
      const health = await engineFetch('/health', {}, 10000);
      return { ok: true, ...health };
    } catch (error) {
      return { ok: false, error: error.message, lastError: engine.lastError };
    }
  });

  ipcMain.handle('engine:voices', async (_event, backend) => {
    const query = backend ? `?backend=${encodeURIComponent(backend)}` : '';
    return engineFetch(`/voices${query}`, {}, 10000);
  });

  ipcMain.handle('engine:tts', async (_event, payload) => {
    const result = await engineFetch(
      '/tts',
      { method: 'POST', body: JSON.stringify(payload) },
      300000,
    );
    // Отдаём содержимое файла как base64: renderer не имеет доступа к ФС.
    const audio = fs.readFileSync(result.path);
    return { ...result, audioBase64: audio.toString('base64') };
  });

  ipcMain.handle('engine:prepare', async (_event, payload) => {
    return engineFetch('/prepare', { method: 'POST', body: JSON.stringify(payload) }, 30000);
  });

  ipcMain.handle('engine:restart', async () => {
    stopEngine();
    engine.starting = null;
    try {
      const port = await startEngine();
      return { ok: true, port };
    } catch (error) {
      return { ok: false, error: error.message };
    }
  });

  ipcMain.handle('app:save-audio', async (_event, { base64, suggestedName }) => {
    const { canceled, filePath } = await dialog.showSaveDialog(mainWindow, {
      title: 'Сохранить аудио',
      defaultPath: suggestedName || 'mav.wav',
      filters: [{ name: 'WAV', extensions: ['wav'] }],
    });
    if (canceled || !filePath) return { ok: false, canceled: true };
    fs.writeFileSync(filePath, Buffer.from(base64, 'base64'));
    return { ok: true, path: filePath };
  });

  ipcMain.handle('app:open-folder', async (_event, target) => {
    if (!target) return { ok: false };
    shell.showItemInFolder(target);
    return { ok: true };
  });

  ipcMain.handle('app:info', () => ({
    version: app.getVersion(),
    platform: process.platform,
    userData: app.getPath('userData'),
    engineReady: engine.ready,
    enginePort: engine.port,
  }));
}

// --- Окно ------------------------------------------------------------------

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1180,
    height: 820,
    minWidth: 900,
    minHeight: 640,
    backgroundColor: '#12131a',
    title: 'MAV — русская голосовая студия',
    icon: path.join(ROOT, 'assets', 'icon.png'),
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });

  mainWindow.loadFile(path.join(ROOT, 'renderer', 'index.html'));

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
  createWindow();

  // Движок стартует в фоне: окно не должно ждать модель.
  startEngine().catch((error) => {
    console.error(`[engine] старт не удался: ${error.message}`);
  });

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
