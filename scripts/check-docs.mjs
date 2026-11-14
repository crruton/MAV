/**
 * Проверка документации: внутренние ссылки, обязательные заголовки, ADR.
 *
 * Запуск: npm.cmd run docs:check
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.join(__dirname, '..');

const problems = [];
const checked = [];

function fail(message) {
  problems.push(message);
}

function walk(dir, filter, out = []) {
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === 'node_modules' || entry.name === '.git') continue;
      walk(full, filter, out);
    } else if (filter(entry.name)) {
      out.push(full);
    }
  }
  return out;
}

// --- 1. Markdown-файлы -----------------------------------------------------

const mdFiles = [
  path.join(ROOT, 'README.md'),
  path.join(ROOT, 'CHANGELOG.md'),
  path.join(ROOT, 'AGENTS.md'),
  ...walk(path.join(ROOT, 'docs'), (n) => n.endsWith('.md')),
  ...walk(path.join(ROOT, 'openspec'), (n) => n.endsWith('.md')),
].filter((f) => fs.existsSync(f));

for (const file of mdFiles) {
  const rel = path.relative(ROOT, file);
  const content = fs.readFileSync(file, 'utf8');
  checked.push(rel);

  // Заголовок первого уровня обязателен.
  if (!/^#\s+\S/m.test(content)) {
    fail(`${rel}: нет заголовка первого уровня`);
  }

  // Относительные ссылки должны существовать.
  const linkPattern = /\[([^\]]*)\]\(([^)]+)\)/g;
  let match;
  while ((match = linkPattern.exec(content)) !== null) {
    const target = match[2].trim();
    if (
      target.startsWith('http://') ||
      target.startsWith('https://') ||
      target.startsWith('#') ||
      target.startsWith('mailto:')
    ) {
      continue;
    }
    const clean = target.split('#')[0];
    if (!clean) continue;
    const resolved = path.resolve(path.dirname(file), clean);
    if (!fs.existsSync(resolved)) {
      fail(`${rel}: битая ссылка «${target}»`);
    }
  }
}

// --- 2. ADR ----------------------------------------------------------------

const adrDir = path.join(ROOT, 'docs', 'adr');
if (!fs.existsSync(adrDir)) {
  fail('docs/adr: папка отсутствует');
} else {
  const adrFiles = fs
    .readdirSync(adrDir)
    .filter((n) => n.endsWith('.md') && n !== '0000-template.md')
    .sort();

  if (adrFiles.length === 0) {
    fail('docs/adr: нет ни одного ADR');
  }

  const numbers = new Set();
  for (const name of adrFiles) {
    const match = name.match(/^(\d{4})-[a-z0-9-]+\.md$/);
    if (!match) {
      fail(`docs/adr/${name}: имя не по шаблону NNNN-kratkoe-imya.md`);
      continue;
    }
    if (numbers.has(match[1])) {
      fail(`docs/adr/${name}: номер ${match[1]} повторяется`);
    }
    numbers.add(match[1]);

    const content = fs.readFileSync(path.join(adrDir, name), 'utf8');
    for (const section of ['## Контекст', '## Решение', '## Последствия']) {
      if (!content.includes(section)) {
        fail(`docs/adr/${name}: нет раздела «${section}»`);
      }
    }
    if (!/Статус:\s*(proposed|accepted|superseded|rejected)/.test(content)) {
      fail(`docs/adr/${name}: нет корректного статуса`);
    }
  }
}

// --- 3. CHANGELOG ----------------------------------------------------------

const changelogPath = path.join(ROOT, 'CHANGELOG.md');
if (fs.existsSync(changelogPath)) {
  const changelog = fs.readFileSync(changelogPath, 'utf8');
  if (!changelog.includes('## [Unreleased]')) {
    fail('CHANGELOG.md: нет раздела [Unreleased]');
  }
}

// --- 4. Обязательные файлы -------------------------------------------------

for (const required of ['LICENSE', 'README.md', 'AGENTS.md', 'CHANGELOG.md', '.gitignore']) {
  if (!fs.existsSync(path.join(ROOT, required))) {
    fail(`нет обязательного файла ${required}`);
  }
}

// --- Итог ------------------------------------------------------------------

console.log(`Проверено файлов: ${checked.length}`);
for (const rel of checked) console.log(`  ${rel}`);

if (problems.length === 0) {
  console.log('\nДокументация в порядке.');
  process.exit(0);
}

console.log(`\nНайдено проблем: ${problems.length}`);
for (const problem of problems) console.log(`  - ${problem}`);
process.exit(1);
