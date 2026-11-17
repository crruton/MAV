/**
 * Проверка согласованности renderer: id из app.js должны быть в index.html,
 * а data-view — совпадать с id секций.
 *
 * Запуск: node scripts/check-ui.mjs
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.join(__dirname, '..');

// Все модули интерфейса.
const js = fs
  .readdirSync(path.join(ROOT, 'renderer'))
  .filter((name) => name.endsWith('.js'))
  .map((name) => fs.readFileSync(path.join(ROOT, 'renderer', name), 'utf8'))
  .join('\n');
const html =
  fs.readFileSync(path.join(ROOT, 'renderer', 'index.html'), 'utf8') +
  fs.readFileSync(path.join(ROOT, 'renderer', 'boot.html'), 'utf8');

const problems = [];

// 1. Все id, которые ищет app.js, должны быть в разметке.
const usedIds = [...new Set([...js.matchAll(/\$\('([^']+)'\)/g)].map((m) => m[1]))];
const missingIds = usedIds.filter((id) => !html.includes(`id="${id}"`));
for (const id of missingIds) problems.push(`app.js ищет #${id}, но в index.html его нет`);

// 2. Каждый data-view должен иметь секцию view-<name>.
const views = [...new Set([...html.matchAll(/data-view="([a-z]+)"/g)].map((m) => m[1]))];
for (const view of views) {
  if (!html.includes(`id="view-${view}"`)) {
    problems.push(`кнопка data-view="${view}" без секции #view-${view}`);
  }
}

// 3. Каждая секция .view должна иметь кнопку навигации.
const sections = [...new Set([...html.matchAll(/id="view-([a-z]+)"/g)].map((m) => m[1]))];
for (const section of sections) {
  if (!views.includes(section)) {
    problems.push(`секция #view-${section} без кнопки навигации`);
  }
}

// 4. Методы window.mav из app.js должны быть в preload.
const preload = fs.readFileSync(path.join(ROOT, 'electron', 'preload.cjs'), 'utf8');
const usedApi = [...new Set([...js.matchAll(/window\.mav\.([a-zA-Z]+)\(/g)].map((m) => m[1]))];
for (const method of usedApi) {
  if (!new RegExp(`\\b${method}\\s*:`).test(preload)) {
    problems.push(`app.js вызывает window.mav.${method}, но preload его не объявляет`);
  }
}

// 5. Интерфейс работает под CSP без inline-стилей и inline-скриптов.
if (/\sstyle="/.test(html)) problems.push('в разметке есть атрибут style: его блокирует CSP');
if (/<script(?![^>]*\ssrc=)/.test(html)) problems.push('в разметке есть inline-скрипт: его блокирует CSP');

// 6. Телефон: без viewport-fit=cover не работают отступы безопасной зоны.
if (!html.includes('viewport-fit=cover')) problems.push('нет viewport-fit=cover в index.html');

console.log(`id в app.js: ${usedIds.length}`);
console.log(`секций: ${sections.length}, кнопок навигации: ${views.length}`);
console.log(`методов window.mav: ${usedApi.length}`);

if (problems.length === 0) {
  console.log('\nИнтерфейс согласован.');
  process.exit(0);
}

console.log(`\nНайдено проблем: ${problems.length}`);
for (const problem of problems) console.log(`  - ${problem}`);
process.exit(1);
