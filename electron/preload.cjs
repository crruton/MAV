/**
 * Preload: единственный мост между страницей и main.
 *
 * Интерфейс говорит с движком по HTTP (ADR-0006). Здесь только то, чего
 * страница сама не может: управление процессом движка.
 */

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('mav', {
  /** Перезапустить движок. После успеха окно открывает новый адрес. */
  restart: () => ipcRenderer.invoke('engine:restart'),

  /** Сведения о приложении. */
  info: () => ipcRenderer.invoke('app:info'),

  /** Состояние запуска: текст последней ошибки. */
  bootState: () => ipcRenderer.invoke('engine:boot-state'),

  /** Подписка на ошибку запуска движка. */
  onBootError: (callback) => {
    ipcRenderer.on('engine:boot-error', (_event, message) => callback(message));
  },

  /** Подписка на падение движка. Возвращает функцию отписки. */
  onEngineDown: (callback) => {
    const handler = (_event, payload) => callback(payload);
    ipcRenderer.on('engine:down', handler);
    return () => ipcRenderer.removeListener('engine:down', handler);
  },
});
