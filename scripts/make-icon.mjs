/**
 * Генератор иконки MAV без внешних зависимостей.
 *
 * Стилистика повторяет MAI Code: скруглённый квадрат с диагональным
 * градиентом и белой буквой. Отличие — красный градиент вместо фиолетового.
 *
 * Цвета получены поворотом оттенка MAI Code (#5d3fe5 → #694bf0, H=250°)
 * в красный (H=0°) при той же насыщенности и светлоте.
 *
 * Запуск: npm.cmd run icon
 */

import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.join(__dirname, '..');
const ASSETS = path.join(ROOT, 'assets');

// --- Цвета -----------------------------------------------------------------

/** Начало градиента: левый верх. */
const FROM = { r: 0xe5, g: 0x3e, b: 0x3e };
/** Конец градиента: правый низ. */
const TO = { r: 0xf0, g: 0x4b, b: 0x4b };
/** Буква. */
const LETTER = { r: 0xff, g: 0xff, b: 0xff };

/** Радиус скругления в долях стороны. */
const RADIUS_RATIO = 0.22;

/**
 * Контур буквы M в системе 256×256.
 *
 * Двенадцать точек: внешний контур с двумя стойками и двумя диагоналями.
 * Порядок обхода — по часовой стрелке.
 */
const M_POLYGON = [
  [68, 168], [68, 88], [82, 88], [128, 132], [174, 88], [188, 88],
  [188, 168], [174, 168], [174, 110], [128, 154], [82, 110], [82, 168],
];

// --- PNG -------------------------------------------------------------------

const CRC_TABLE = (() => {
  const table = new Int32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c;
  }
  return table;
})();

function crc32(buf) {
  let c = -1;
  for (let i = 0; i < buf.length; i += 1) c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  return (c ^ -1) >>> 0;
}

function chunk(type, data) {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length);
  const typeBuf = Buffer.from(type, 'ascii');
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(Buffer.concat([typeBuf, data])));
  return Buffer.concat([length, typeBuf, data, crc]);
}

function encodePng(size, rgba) {
  const signature = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(size, 0);
  ihdr.writeUInt32BE(size, 4);
  ihdr[8] = 8; // бит на канал
  ihdr[9] = 6; // RGBA
  const stride = size * 4;
  const raw = Buffer.alloc(size * (stride + 1));
  for (let y = 0; y < size; y += 1) {
    raw[y * (stride + 1)] = 0; // фильтр None
    rgba.copy(raw, y * (stride + 1) + 1, y * stride, (y + 1) * stride);
  }
  const idat = zlib.deflateSync(raw, { level: 9 });
  return Buffer.concat([
    signature,
    chunk('IHDR', ihdr),
    chunk('IDAT', idat),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

// --- Геометрия -------------------------------------------------------------

/** Точка внутри многоугольника: правило чётности. */
function inPolygon(px, py, polygon) {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i, i += 1) {
    const [xi, yi] = polygon[i];
    const [xj, yj] = polygon[j];
    if (yi > py !== yj > py && px < ((xj - xi) * (py - yi)) / (yj - yi) + xi) {
      inside = !inside;
    }
  }
  return inside;
}

/** Точка внутри скруглённого квадрата. */
function inRoundedSquare(px, py, size, radius) {
  const half = size / 2;
  const dx = Math.abs(px - half) - (half - radius);
  const dy = Math.abs(py - half) - (half - radius);
  if (dx <= 0 && dy <= 0) return true;
  const cx = Math.max(dx, 0);
  const cy = Math.max(dy, 0);
  return cx * cx + cy * cy <= radius * radius;
}

// --- Рендер ----------------------------------------------------------------

/**
 * Нарисовать иконку.
 *
 * Сглаживание — 4×4 подвыборки на пиксель. Иначе край скругления и буква
 * получаются рваными на малых размерах.
 */
function render(size) {
  const rgba = Buffer.alloc(size * size * 4);
  const radius = size * RADIUS_RATIO;
  const scale = size / 256;
  const polygon = M_POLYGON.map(([x, y]) => [x * scale, y * scale]);
  const samples = 4;
  const step = 1 / samples;
  const total = samples * samples;

  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      let coverShape = 0;
      let coverLetter = 0;

      for (let sy = 0; sy < samples; sy += 1) {
        for (let sx = 0; sx < samples; sx += 1) {
          const px = x + (sx + 0.5) * step;
          const py = y + (sy + 0.5) * step;
          if (!inRoundedSquare(px, py, size, radius)) continue;
          coverShape += 1;
          if (inPolygon(px, py, polygon)) coverLetter += 1;
        }
      }

      const index = (y * size + x) * 4;
      if (coverShape === 0) continue;

      // Градиент по диагонали: левый верх → правый низ.
      const t = Math.min(1, Math.max(0, (x + y) / (2 * (size - 1))));
      const base = {
        r: Math.round(FROM.r + (TO.r - FROM.r) * t),
        g: Math.round(FROM.g + (TO.g - FROM.g) * t),
        b: Math.round(FROM.b + (TO.b - FROM.b) * t),
      };

      // Буква перекрывает градиент.
      const letterMix = coverLetter / total;
      rgba[index] = Math.round(base.r + (LETTER.r - base.r) * letterMix);
      rgba[index + 1] = Math.round(base.g + (LETTER.g - base.g) * letterMix);
      rgba[index + 2] = Math.round(base.b + (LETTER.b - base.b) * letterMix);
      rgba[index + 3] = Math.round((coverShape / total) * 255);
    }
  }

  return rgba;
}

// --- ICO -------------------------------------------------------------------

/**
 * Собрать ICO из PNG-кадров.
 *
 * Windows Vista и новее принимает PNG внутри ICO. Это даёт резкие края
 * на всех размерах вместо растянутого одного кадра.
 */
function encodeIco(frames) {
  const header = Buffer.alloc(6);
  header.writeUInt16LE(0, 0);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(frames.length, 4);

  const entries = [];
  let offset = 6 + frames.length * 16;

  for (const { size, png } of frames) {
    const entry = Buffer.alloc(16);
    entry.writeUInt8(size >= 256 ? 0 : size, 0);
    entry.writeUInt8(size >= 256 ? 0 : size, 1);
    entry.writeUInt8(0, 2);
    entry.writeUInt8(0, 3);
    entry.writeUInt16LE(1, 4);
    entry.writeUInt16LE(32, 6);
    entry.writeUInt32LE(png.length, 8);
    entry.writeUInt32LE(offset, 12);
    entries.push(entry);
    offset += png.length;
  }

  return Buffer.concat([header, ...entries, ...frames.map((f) => f.png)]);
}

// --- Запись ----------------------------------------------------------------

fs.mkdirSync(ASSETS, { recursive: true });

const SIZES = [16, 24, 32, 48, 64, 128, 256];
const frames = SIZES.map((size) => ({ size, png: encodePng(size, render(size)) }));

const main = frames.find((f) => f.size === 256).png;
fs.writeFileSync(path.join(ASSETS, 'icon.png'), main);
// Та же иконка для вкладки браузера и экрана «Домой» на телефоне.
fs.writeFileSync(path.join(ROOT, 'renderer', 'icon.png'), main);
fs.writeFileSync(path.join(ASSETS, 'icon.ico'), encodeIco(frames));

console.log(`icon.png: ${main.length} байт (256×256)`);
console.log(`icon.ico: ${fs.statSync(path.join(ASSETS, 'icon.ico')).size} байт (${SIZES.join(', ')})`);
