/**
 * Preload: единственный мост между renderer и main.
 *
 * Renderer не имеет доступа к Node и файловой системе. Всё, что ему нужно,
 * объявлено здесь явно.
 */

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('mav', {
  /** Состояние движка: версия, бэкенд, готовность. */
  health: () => ipcRenderer.invoke('engine:health'),

  /** Список голосов. */
  voices: (backend) => ipcRenderer.invoke('engine:voices', backend),

  /** Синтез. Возвращает путь, длительность и аудио в base64. */
  tts: (payload) => ipcRenderer.invoke('engine:tts', payload),

  /** Показать, что движок сделал с текстом. */
  prepare: (payload) => ipcRenderer.invoke('engine:prepare', payload),

  /** Перезапустить движок. */
  restart: () => ipcRenderer.invoke('engine:restart'),

  /** Сохранить аудио в файл через диалог. */
  saveAudio: (base64, suggestedName) =>
    ipcRenderer.invoke('app:save-audio', { base64, suggestedName }),

  /** Показать файл в проводнике. */
  openFolder: (target) => ipcRenderer.invoke('app:open-folder', target),

  /** Сведения о приложении. */
  info: () => ipcRenderer.invoke('app:info'),

  /** Подписка на падение движка. Возвращает функцию отписки. */
  onEngineDown: (callback) => {
    const handler = (_event, payload) => callback(payload);
    ipcRenderer.on('engine:down', handler);
    return () => ipcRenderer.removeListener('engine:down', handler);
  },
});
