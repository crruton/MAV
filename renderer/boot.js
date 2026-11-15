/**
 * Экран запуска в окне Electron. Виден, пока движок стартует или если он
 * не запустился. Когда движок готов, главный процесс открывает его адрес.
 */

const $ = (id) => document.getElementById(id);

function showError(message) {
  $('boot-title').textContent = 'Движок не запустился';
  $('boot-text').textContent = message;
  $('boot-retry').hidden = false;
}

window.mav.onBootError(showError);

$('boot-retry').addEventListener('click', async () => {
  $('boot-retry').hidden = true;
  $('boot-title').textContent = 'Запускаю движок…';
  $('boot-text').textContent = 'Первый запуск занимает до минуты.';
  const result = await window.mav.restart();
  if (!result.ok) showError(result.error);
});

// Ошибка могла случиться до загрузки страницы.
window.mav.bootState().then((state) => {
  if (state.error) showError(state.error);
});
