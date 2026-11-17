/**
 * Нагрузочная проверка API: N клиентов одновременно шлют запросы озвучки.
 *
 *   node scripts/load-test.mjs --url http://127.0.0.1:3900 --clients 4 --requests 40
 *
 * Тексты уникальные: кэш не участвует. Ключ — переменная MAV_KEY.
 * Печатает пропускную способность и задержки (p50, p95, max).
 */

const args = Object.fromEntries(
  process.argv.slice(2).reduce((pairs, value, index, all) => {
    if (value.startsWith('--')) pairs.push([value.slice(2), all[index + 1]]);
    return pairs;
  }, []),
);
const url = (args.url ?? 'http://127.0.0.1:3900').replace(/\/$/, '');
const clients = Number(args.clients ?? 4);
const total = Number(args.requests ?? clients * 10);
const voice = args.voice ?? 'default';
const format = args.format ?? 'mp3';

// Номер прогона входит в текст: повторный запуск не попадает в кэш.
const RUN = Date.now() % 100000;
const TEXT =
  `Здравствуйте! Вы позвонили в службу поддержки. Обращение ${RUN}, номер в очереди: {n}. ` +
  'Среднее время ожидания — две минуты. Спасибо, что остаетесь на линии.';

const headers = { 'Content-Type': 'application/json' };
if (process.env.MAV_KEY) headers.Authorization = `Bearer ${process.env.MAV_KEY}`;

const latencies = [];
const statuses = {};
let audioSec = 0;
let next = 0;

async function client() {
  while (next < total) {
    const n = next++;
    const started = performance.now();
    let status = 0;
    try {
      const response = await fetch(`${url}/v1/audio/speech`, {
        method: 'POST',
        headers,
        body: JSON.stringify({ model: 'mav-tts', voice, response_format: format, input: TEXT.replace('{n}', String(n + 1)) }),
        signal: AbortSignal.timeout(300000),
      });
      status = response.status;
      await response.arrayBuffer();
      audioSec += Number(response.headers.get('x-mav-duration') ?? 0);
    } catch {
      status = 'ошибка сети';
    }
    statuses[status] = (statuses[status] ?? 0) + 1;
    latencies.push(performance.now() - started);
  }
}

const started = performance.now();
await Promise.all(Array.from({ length: clients }, client));
const wall = (performance.now() - started) / 1000;
latencies.sort((a, b) => a - b);
const pick = (q) => (latencies[Math.min(latencies.length - 1, Math.floor(q * latencies.length))] / 1000).toFixed(2);

console.log(`клиентов ${clients}, запросов ${total}, ответы ${JSON.stringify(statuses)}`);
console.log(`время ${wall.toFixed(1)} с, ${(total / wall).toFixed(2)} запр./с, аудио ${(audioSec / wall).toFixed(1)} с в секунду`);
console.log(`задержка p50 ${pick(0.5)} с, p95 ${pick(0.95)} с, max ${pick(1)} с`);
