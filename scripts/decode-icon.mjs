/**
 * Разбор PNG без внешних зависимостей: палитра, форма, ASCII-арт.
 *
 * Нужен, чтобы повторить стилистику иконки MAI Code в красном варианте.
 *
 * Запуск: node scripts/decode-icon.mjs <путь-к-png>
 */

import fs from 'node:fs';
import zlib from 'node:zlib';

const file = process.argv[2];
if (!file) {
  console.error('Укажите путь к PNG');
  process.exit(1);
}

const buf = fs.readFileSync(file);

// --- Разбор чанков ---------------------------------------------------------

let offset = 8;
let width = 0;
let height = 0;
let bitDepth = 0;
let colorType = 0;
const idat = [];

while (offset < buf.length) {
  const length = buf.readUInt32BE(offset);
  const type = buf.toString('ascii', offset + 4, offset + 8);
  const data = buf.subarray(offset + 8, offset + 8 + length);

  if (type === 'IHDR') {
    width = data.readUInt32BE(0);
    height = data.readUInt32BE(4);
    bitDepth = data[8];
    colorType = data[9];
  } else if (type === 'IDAT') {
    idat.push(data);
  } else if (type === 'IEND') {
    break;
  }
  offset += 12 + length;
}

if (bitDepth !== 8 || (colorType !== 6 && colorType !== 2)) {
  console.error(`Поддерживается только 8-бит RGB/RGBA, получено depth=${bitDepth} type=${colorType}`);
  process.exit(1);
}

const channels = colorType === 6 ? 4 : 3;
const raw = zlib.inflateSync(Buffer.concat(idat));
const stride = width * channels;

// --- Обратное фильтрование ------------------------------------------------

const pixels = Buffer.alloc(height * stride);
let pos = 0;

for (let y = 0; y < height; y += 1) {
  const filter = raw[pos];
  pos += 1;
  const line = raw.subarray(pos, pos + stride);
  pos += stride;
  const out = pixels.subarray(y * stride, (y + 1) * stride);
  const prev = y > 0 ? pixels.subarray((y - 1) * stride, y * stride) : null;

  for (let x = 0; x < stride; x += 1) {
    const a = x >= channels ? out[x - channels] : 0;
    const b = prev ? prev[x] : 0;
    const c = prev && x >= channels ? prev[x - channels] : 0;
    const value = line[x];

    let result;
    switch (filter) {
      case 0: result = value; break;
      case 1: result = value + a; break;
      case 2: result = value + b; break;
      case 3: result = value + ((a + b) >> 1); break;
      case 4: {
        const p = a + b - c;
        const pa = Math.abs(p - a);
        const pb = Math.abs(p - b);
        const pc = Math.abs(p - c);
        const pred = pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
        result = value + pred;
        break;
      }
      default: result = value;
    }
    out[x] = result & 0xff;
  }
}

function px(x, y) {
  const i = y * stride + x * channels;
  return {
    r: pixels[i],
    g: pixels[i + 1],
    b: pixels[i + 2],
    a: channels === 4 ? pixels[i + 3] : 255,
  };
}

// --- Отчёт ----------------------------------------------------------------

console.log(`Размер: ${width}x${height}, каналов: ${channels}`);

const corners = {
  'левый верх': px(0, 0),
  'правый верх': px(width - 1, 0),
  'левый низ': px(0, height - 1),
  'правый низ': px(width - 1, height - 1),
  центр: px(width >> 1, height >> 1),
};
console.log('\nУглы и центр:');
for (const [name, p] of Object.entries(corners)) {
  console.log(`  ${name}: rgba(${p.r}, ${p.g}, ${p.b}, ${p.a})`);
}

// Палитра: самые частые цвета среди непрозрачных пикселей.
const counts = new Map();
for (let y = 0; y < height; y += 1) {
  for (let x = 0; x < width; x += 1) {
    const p = px(x, y);
    if (p.a < 128) continue;
    const key = `${p.r},${p.g},${p.b}`;
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
}
const top = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 12);
console.log('\nЧастые цвета:');
for (const [key, count] of top) {
  const [r, g, b] = key.split(',').map(Number);
  const hex = `#${[r, g, b].map((v) => v.toString(16).padStart(2, '0')).join('')}`;
  console.log(`  ${hex}  rgb(${r}, ${g}, ${b})  ${count} px`);
}

// Скругление: где начинается непрозрачность в верхней строке.
let firstOpaque = -1;
for (let x = 0; x < width; x += 1) {
  if (px(x, 0).a > 128) { firstOpaque = x; break; }
}
console.log(`\nПервый непрозрачный пиксель в строке 0: x=${firstOpaque}`);

// ASCII-арт по яркости: буква видна как светлое на тёмном.
const cols = 64;
const rows = 32;
const ramp = ' .:-=+*#%@';
console.log('\nАрт (яркость):');
for (let ry = 0; ry < rows; ry += 1) {
  let line = '';
  for (let rx = 0; rx < cols; rx += 1) {
    const x = Math.floor((rx / cols) * width);
    const y = Math.floor((ry / rows) * height);
    const p = px(x, y);
    if (p.a < 128) { line += ' '; continue; }
    const lum = (0.299 * p.r + 0.587 * p.g + 0.114 * p.b) / 255;
    line += ramp[Math.min(ramp.length - 1, Math.floor(lum * ramp.length))];
  }
  console.log(`  ${line}`);
}
