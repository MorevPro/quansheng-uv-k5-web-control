import http from 'node:http';
import { spawn } from 'node:child_process';
import { createHmac, randomBytes, randomUUID, timingSafeEqual } from 'node:crypto';
import { closeSync, existsSync, fsyncSync, openSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { ScanAI } from './scan-ai.mjs';

const port = Number(process.env.PORT || 8090);
const device = process.env.ALSA_DEVICE || 'hw:CARD=Device,DEV=0';
const listeners = new Set();
const radioStreams = new Map();
let lastRadioEvent = '';
let encoder;
let audioReady = false;
let restartTimer;
let bridge;
let bridgeTimer;
let shuttingDown = false;
let bridgeBuffer = '';
let radio = { online: false, screen: {}, firmware: null,
  spectrum: { active: false, center_mhz: 145.5, span_mhz: 1, bins: 25, levels: [], seq: 0, run_id: 0 } };
const operatorPassword = process.env.CONTROL_PASSWORD || '';
const userPassword = process.env.USER_PASSWORD || '';
const passwords = {
  operator: operatorPassword,
  user: userPassword !== operatorPassword ? userPassword : '',
};
const sessionLifetimeMs = 12 * 60 * 60 * 1000;
const serialDevice = process.env.SERIAL_DEVICE || 'auto';
let ta1js = process.env.RADIO_PROTOCOL === 'ta1js';
const k5Viewer = process.env.RADIO_PROTOCOL === 'k5viewer';
const qdnhHost = k5Viewer ? undefined : process.env.QDNH_HOST;
const allowedKeys = new Set(['0','1','2','3','4','5','6','7','8','9','UP','DOWN','MENU','EXIT','SCAN','FN','SIDE1','SIDE2','BAND']);
const txEnabled = process.env.TX_ENABLED === '1';
const txDevice = process.env.TX_ALSA_DEVICE || 'hw:CARD=Device,DEV=0';
let txSession = null;
let closingTx = null;
let hfRequestId = null;
function validSiFrequency(mode, khz) {
  if (!Number.isInteger(khz)) return false;
  return mode === 'WFM' ? khz >= 64000 && khz <= 108000 && khz % 10 === 0
    : ['AM', 'USB', 'LSB'].includes(mode) && khz >= 150 && khz <= 30000;
}

function supportsWfm() {
  return Boolean(radio.hf && /0[._]32[._]21[wxy]$/.test(radio.firmware));
}

function hfBlocksRadio() {
  return hfRequestId !== null || radio.hf_pending || (radio.hf && radio.hf.mode !== 'off');
}

function hfCanTune(scanner = false, interruptSweep = false) {
  return radio.hf && !radio.hf_pending && hfRequestId === null && !txSession && !closingTx
    && !radio.preset_busy && (!radio.spectrum?.active || (interruptSweep && radio.spectrum.hf)) && !radio.spectrum?.preparing
    && !radio.channel_scan?.active && (scanner || !scanAI.status.active);
}

function tuneHf(mode, frequency_khz = 0, preset_id = null) {
  hfRequestId = randomUUID();
  bridge.stdin.write(JSON.stringify({ hf: mode, frequency_khz, preset_id, hf_request_id: hfRequestId }) + '\n');
  publishRadio();
}
async function switchReceiver(mode, khz = 0, id = null, signal) {
  signal?.throwIfAborted();
  const link = bridge;
  if (!radio.online || !link?.stdin.writable || !hfCanTune(Boolean(signal), !signal)) throw Error('Рация занята');
  tuneHf(mode, khz, id);
  const request = hfRequestId;
  const deadline = Date.now() + 8000;
  while (hfRequestId === request && Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 60));
    signal?.throwIfAborted();
  }
  if (bridge !== link || !radio.online || radio.hf_request_id !== request || radio.hf_error ||
      radio.hf_pending || radio.hf?.mode !== mode || (id && (radio.current_preset_id !== id || radio.hf.frequency_khz !== khz))) {
    throw Error('Рация не подтвердила настройку');
  }
}
const stateDirectory = process.env.STATE_DIRECTORY || '/var/lib/sdr-audio';
const presetsPath = join(stateDirectory, 'frequencies.json');
const defaultPresets = JSON.parse(readFileSync(new URL('./frequency-presets.json', import.meta.url), 'utf8'));
const savedPresets = existsSync(presetsPath) ? JSON.parse(readFileSync(presetsPath, 'utf8')) : null;
let presets = savedPresets?.presets ?? savedPresets ?? defaultPresets;
// Import once, including installations that already use the object-based store.
// Keep local names, user-created IDs and subsequent deletions across restarts.
const broadcastEdition = 'B26';
if (savedPresets && savedPresets.broadcastEdition !== broadcastEdition) {
  const incoming = new Map(defaultPresets.filter(p => p.region ||
    (Array.isArray(savedPresets) && /^(satcom|catalog)-/.test(p.id))).map(p => [p.id, p]));
  const merged = presets.map(p => {
    const entry = incoming.get(p.id);
    incoming.delete(p.id);
    if (!entry || !entry.region || p.frequency_mhz !== entry.frequency_mhz || p.mode !== entry.mode) return p;
    const generic = /^(ДВ|СВ) вещательная сетка · |^FM вещание · точка для поиска станций$/.test(p.name);
    return { ...entry, ...p, name: generic ? entry.name : p.name };
  });
  savePresets([...merged, ...incoming.values()]);
}
if (savedPresets && !savedPresets.hamEdition) {
  const defaults = new Map(defaultPresets.map(p => [p.id, p]));
  const merged = presets.map(p => {
    const entry = defaults.get(p.id);
    return entry?.name.endsWith(' · ?') && p.name === `Поиск · ${Math.round(entry.frequency_mhz * 1000)} кГц`
      ? { ...p, name: entry.name } : p;
  });
  const additions = defaultPresets.filter(p => /^ham-(sstv|qrs)-/.test(p.id)
    && !merged.some(x => x.id === p.id || (x.frequency_mhz === p.frequency_mhz && x.mode === p.mode)));
  savePresets([...merged, ...additions]);
}
const scanAI = new ScanAI({
  stateDirectory,
  port: k5Viewer ? 0 : Number(process.env.SCAN_AI_PORT || 0),
  minimumConfidence: Number(process.env.SCAN_AI_MIN_CONFIDENCE || 0.75),
  connection: () => ({ switchReceiver, radio, bridge, audioReady, pcmStream: encoder?.stdio[3] }),
  publish: publishRadio,
});
await scanAI.load();

function withPopularity(preset) {
  return { ...preset, popularity: scanAI.popularity(preset.frequency_mhz),
    has_scan_ai_log: scanAI.logFrequencies.has(preset.frequency_mhz.toFixed(5)) };
}

function savePresets(next) {
  const temp = `${presetsPath}.tmp`;
  const file = openSync(temp, 'w', 0o600);
  try {
    writeFileSync(file, JSON.stringify({ broadcastEdition, hamEdition: true, presets: next }, null, 2) + '\n');
    fsyncSync(file);
  } finally {
    closeSync(file);
  }
  renameSync(temp, presetsPath);
  presets = next;
  const directory = openSync(stateDirectory, 'r');
  try { fsyncSync(directory); } finally { closeSync(directory); }
}

function handlePresetRequest(request, response, pathname, role) {
  const json = (status, data) => response.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store',
  }).end(JSON.stringify(data));
  if (!role) { json(401, { error: 'Требуется вход' }); return; }
  const selecting = pathname === '/api/radio/presets/select';
  const ai = pathname === '/api/radio/presets/scan-ai';
  const scanning = ai || pathname === '/api/radio/presets/scan';
  if (!selecting && !scanning && request.method === 'GET') { json(200, presets.map(withPopularity)); return; }
  if (request.method !== 'POST' || request.headers['x-sdr-control'] !== '1'
      || request.headers['content-type'] !== 'application/json') {
    json(400, { error: 'Некорректный запрос' }); return;
  }
  if (!selecting && !scanning && role !== 'operator') { json(403, { error: 'Справочник меняет оператор' }); return; }
  if (ai && role !== 'operator') { json(403, { error: 'Scan AI управляет оператор' }); return; }
  if (ta1js && scanning) { json(409, {error:'TA1JS не поддерживает сканирование Dock'}); return; }
  if (ta1js && selecting && (radio.aprs || radio.view || radio.mode === 'TX')) {
    json(409, {error:'Отключите APRS и вернитесь на главный экран'}); return;
  }
  if (k5Viewer && (selecting || scanning)) {
    json(409, { error: 'F4HWN v4.3 поддерживает только просмотр экрана через K5Viewer' });
    return;
  }
  let body = '';
  request.on('data', chunk => {
    body += chunk;
    if (Buffer.byteLength(body) > (scanning ? 256000 : 1024)) request.destroy();
  });
  request.on('end', async () => {
    let input;
    try { input = JSON.parse(body); } catch { json(400, { error: 'Некорректный запрос' }); return; }
    if (!input || typeof input !== 'object' || Array.isArray(input)) {
      json(400, { error: 'Некорректный запрос' }); return;
    }
    if (scanning) {
      if (ai && input.action === 'stop') {
        scanAI.stop();
        json(202, scanAI.status);
        return;
      }
      if (scanAI.status.active) { json(409, { error: 'Работает Scan AI' }); return; }
      if (ai && !scanAI.enabled) { json(503, { error: 'Scan AI не настроен' }); return; }
      if (!radio.online || !bridge?.stdin.writable) { json(503, { error: 'Рация недоступна' }); return; }
      if (input.action === 'stop' && radio.channel_scan?.active) {
        bridge.stdin.write(JSON.stringify({ channel_scan_stop: true }) + '\n');
        json(202, { stopping: true });
        return;
      }
      if (input.action !== 'start' || (input.ids !== undefined && !Array.isArray(input.ids))) {
        json(400, { error: 'Некорректный запрос сканирования' }); return;
      }
      if (hfRequestId || radio.hf_pending || txSession || closingTx || radio.preset_busy || (ai && radio.spectrum?.active)) {
        json(409, { error: 'Рация занята' }); return;
      }
      const order = input.ids && new Map(input.ids.map((id, index) => [id, index]));
      const included = presets.filter(preset => (!preset.receiver || (ai && radio.hf
        && validSiFrequency(preset.mode, Math.round(preset.frequency_mhz * 1000))
        && (preset.mode !== 'WFM' || supportsWfm()))) && (!order || order.has(preset.id)));
      const locale = ['en', 'ru', 'fr', 'de', 'zh', 'es'].includes(input.locale) ? input.locale : 'ru';
      if (order) included.sort((a, b) => order.get(a.id) - order.get(b.id));
      else if (input.sort === 'name') included.sort((a, b) => a.name.localeCompare(b.name, locale, { numeric: true }));
      else if (input.sort === 'frequency') included.sort((a, b) => a.frequency_mhz - b.frequency_mhz);
      else if (input.sort === 'popularity') included.sort((a, b) =>
        scanAI.popularity(b.frequency_mhz) - scanAI.popularity(a.frequency_mhz) || a.frequency_mhz - b.frequency_mhz);
      let start = included.findIndex(preset => preset.id === input.start_id);
      if (start < 0) start = included.findIndex(preset => preset.id === radio.current_preset_id);
      const startId = included[start]?.id;
      const resume = !ai && startId && startId === radio.resume_after_preset_id && included.length > 1;
      const ordered = start < 0 ? included : [
        ...included.slice(start + (resume ? 1 : 0)),
        ...included.slice(0, start),
      ];
      const seen = new Set();
      const channels = [];
      for (const preset of ordered) {
        const key = ai ? `${preset.frequency_mhz}/${preset.mode}` : preset.frequency_mhz;
        if (seen.has(key)) continue;
        seen.add(key);
        channels.push([preset.id, preset.frequency_mhz, preset.mode, ...(preset.receiver ? [true] : [])]);
      }
      if (!channels.length) { json(400, { error: 'В списке нет частот' }); return; }
      if (ai) {
        scanAI.start(channels);
        json(202, scanAI.status);
        return;
      }
      if (radio.hf && radio.hf.mode !== 'off') {
        try { await switchReceiver('off'); }
        catch (error) { json(409, { error: error.message }); return; }
      }
      const run = randomUUID();
      radio.preset_busy = true;
      radio.channel_scan = { run, active: true, checked: 0, total: channels.length, current: channels[0][0] };
      bridge.stdin.write(JSON.stringify({ channel_scan: channels, run }) + '\n');
      publishRadio();
      json(202, radio.channel_scan);
      return;
    }
    const index = presets.findIndex(preset => preset.id === input.id);
    if (selecting) {
      if (scanAI.status.active) { json(409, { error: 'Работает Scan AI' }); return; }
      if (index < 0) { json(404, { error: 'Частота удалена из справочника' }); return; }
      const preset = presets[index];
      if (!radio.online || !bridge?.stdin.writable) { json(503, { error: 'Рация недоступна' }); return; }
      if (preset.receiver) {
        const khz = Math.round(preset.frequency_mhz * 1000);
        if (!hfCanTune(false, true) || !validSiFrequency(preset.mode, khz) || (preset.mode === 'WFM' && !supportsWfm())) {
          json(409, { error: 'Режим или частота SI4732 сейчас недоступны' }); return;
        }
        tuneHf(preset.mode, khz, preset.id);
        json(202, withPopularity(preset));
        return;
      }
      if (hfRequestId || radio.hf_pending || txSession || closingTx || (radio.preset_busy && !radio.channel_scan?.active)) {
        json(409, { error: 'Рация занята' }); return;
      }
      if (radio.hf && radio.hf.mode !== 'off') {
        try { await switchReceiver('off'); }
        catch (error) { json(409, { error: error.message }); return; }
      }
      radio.preset_busy = true;
      bridge.stdin.write(JSON.stringify({ preset_mhz: preset.frequency_mhz, modulation: preset.mode, preset_id: preset.id }) + '\n');
      publishRadio();
      json(202, withPopularity(preset));
      return;
    }
    const { action, frequency_mhz, mode } = input;
    const name = typeof input.name === 'string' ? input.name.trim() : '';
    if (!['add', 'update', 'delete'].includes(action)) { json(400, { error: 'Неизвестное действие' }); return; }
    if (action !== 'add' && index < 0) { json(404, { error: 'Частота удалена из справочника' }); return; }
    const previous = presets[index];
    const next = [...presets];
    if (action === 'delete') next.splice(index, 1);
    else {
      if (!name || name.length > 100) { json(400, { error: 'Укажите название до 100 символов' }); return; }
      const unchanged = frequency_mhz === previous?.frequency_mhz && mode === previous?.mode;
      const si = unchanged ? Boolean(previous?.receiver)
        : mode === 'WFM' || mode === 'LSB' || (frequency_mhz <= 30 && ['AM', 'USB'].includes(mode))
          || input.receiver === 'Si4732';
      if (si) {
        const khz = Math.round(frequency_mhz * 1000);
        if (!validSiFrequency(mode, khz) || frequency_mhz !== khz / 1000) {
          json(400, { error: 'SI4732 · AM/USB/LSB 0,150–30 МГц (1 кГц), WFM 64–108 МГц (10 кГц)' }); return;
        }
      } else if (!Number.isFinite(frequency_mhz) || frequency_mhz < 18 || frequency_mhz > 600
          || !['FM', 'AM', 'USB'].includes(mode)) {
        json(400, { error: 'Укажите частоту 18–600 МГц и модуляцию' }); return;
      }
      const frequency = Math.round(frequency_mhz * 100000) / 100000;
      if ((frequency !== previous?.frequency_mhz || mode !== previous?.mode || si !== Boolean(previous?.receiver))
          && presets.some(preset => preset.id !== previous?.id && preset.frequency_mhz === frequency
            && Boolean(preset.receiver) === si && (!si || preset.mode === mode))) {
        json(409, { code: 'duplicate_frequency', error: 'Эта частота уже есть в списке' }); return;
      }
      const updated = { ...previous, id: action === 'add' ? randomUUID() : input.id, name,
        frequency_mhz: frequency, mode };
      if (!unchanged) {
        if (previous?.receiver) {
          for (const key of ['slots', 'description', 'region', 'receiver', 'section']) delete updated[key];
        }
        if (si) {
          updated.receiver = 'Si4732';
          updated.custom = true;
          updated.section = mode === 'WFM' ? 'broadcast-fm' : frequency < 0.52 ? 'lw' : frequency < 1.8 ? 'mw' : 'sw';
        } else if (previous?.custom) {
          delete updated.custom;
        }
      }
      if (action === 'add') next.push(updated);
      else next[index] = updated;
    }
    try { savePresets(next); }
    catch (error) {
      console.error('Frequency presets:', error.message);
      json(500, { error: 'Не удалось сохранить справочник' });
      return;
    }
    json(200, presets.map(withPopularity));
  });
}

function stopTx(error) {
  const session = txSession;
  if (!session) return;
  txSession = null;
  if (bridge?.stdin.writable && radio.online) {
    closingTx = { id: session.id, deadline: Date.now() + 7000 };
    bridge.stdin.write(JSON.stringify({ ptt: 'stop', id: session.id }) + '\n');
  }
  if (!session.ready && !session.response.destroyed) {
    const message = error || 'Подготовка передачи прервана';
    console.warn('PTT preparation:', message);
    session.response.writeHead(503, {
      'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store',
    }).end(message);
  }
  publishRadio();
  session.encoder.stdin.end();
  session.encoder.kill();
}

function startTx(response) {
  const encoder = spawn('/usr/bin/ffmpeg', [
    '-nostdin', '-hide_banner', '-loglevel', 'error',
    '-probesize', '32', '-analyzeduration', '0',
    '-f', 's16le', '-ar', '22050', '-ac', '1', '-i', 'pipe:0',
    '-af', 'highpass=f=200,lowpass=f=3000,alimiter=limit=0.8',
    '-ar', '48000', '-ac', '2', '-sample_fmt', 's16', '-f', 'alsa', '-flush_packets', '1', txDevice,
  ], { stdio: ['pipe', 'ignore', 'inherit'] });
  const session = { id: randomBytes(16).toString('hex'), encoder, response, ready: false,
    startedAt: Date.now(), lastAudio: Date.now(), lastPtt: 0 };
  txSession = session;
  response.on('close', () => {
    if (!response.writableFinished && txSession === session) stopTx();
  });
  bridge.stdin.write(JSON.stringify({ ptt: 'prepare', id: session.id }) + '\n');
  publishRadio();
  encoder.on('error', error => { console.error('TX audio:', error.message); if (txSession === session) stopTx('Не запустилось аудио передачи'); });
  encoder.on('exit', () => { if (txSession === session) stopTx('Аудиопроцесс передачи остановился'); });
  encoder.stdin.on('error', error => { console.error('TX input:', error.message); if (txSession === session) stopTx('Потерян аудиоканал передачи'); });
}

setInterval(() => {
  if (txSession) {
    const now = Date.now();
    if (!radio.online) stopTx('Потеряна связь с рацией по UART');
    else if (!txAvailable()) stopTx('USB-аудиовыход недоступен');
    else if (radio.spectrum?.active) stopTx('Включён анализатор спектра');
    else if (!txSession.ready && now - txSession.startedAt > 6500) {
      stopTx('Рация не подтвердила подготовку PTT');
    } else if (txSession.ready && (now - txSession.lastAudio > 1500 || now - txSession.startedAt > 60000)) {
      stopTx();
    }
  }
  if (closingTx && Date.now() >= closingTx.deadline) {
    console.warn('PTT release: radio confirmation timed out');
    closingTx = null;
    publishRadio();
  }
}, 250).unref();

const autoProtocol = process.env.RADIO_PROTOCOL === 'auto' && !qdnhHost;
function startBridge() {
  bridgeBuffer = '';
  const script = autoProtocol || ta1js ? "./ta1js_bridge.py" : k5Viewer ? './k5viewer_bridge.py' : './dock_bridge.py';
  bridge = spawn('/usr/bin/python3', [fileURLToPath(new URL(script, import.meta.url)), qdnhHost ? 'QDNH' : serialDevice], {
    stdio: ['pipe', 'pipe', 'inherit'],
  });
  bridge.stdin.on('error', error => console.error('Radio bridge input:', error.message));
  bridge.stdout.setEncoding('utf8');
  bridge.stdout.on('data', chunk => {
    bridgeBuffer += chunk;
    while (bridgeBuffer.includes('\n')) {
      const index = bridgeBuffer.indexOf('\n');
      const line = bridgeBuffer.slice(0, index);
      bridgeBuffer = bridgeBuffer.slice(index + 1);
      try { radio = JSON.parse(line); } catch { continue; }
      if (autoProtocol) ta1js = Boolean(radio.firmware?.startsWith('TA1JS'));
      if (!radio.transport_connected || (radio.hf_request_id === hfRequestId && !radio.hf_pending)) hfRequestId = null;
      if (txSession && hfBlocksRadio()) stopTx('Передача отключена в режиме КВ');
      if (closingTx && (!radio.online || radio.ptt_released === closingTx.id)) closingTx = null;
      if (txSession && !txSession.ready) {
        if (radio.ptt_failed === txSession.id) {
          stopTx('Не удалось считать модуляцию рации для подготовки PTT');
        } else if (radio.ptt_ready === txSession.id) {
          txSession.ready = true;
          txSession.lastAudio = Date.now();
          txSession.response.writeHead(200, {
            'Content-Type': 'application/json', 'Cache-Control': 'no-store',
          }).end(JSON.stringify({ id: txSession.id }));
        }
      }
      publishRadio();
    }
    if (bridgeBuffer.length > 65536) bridgeBuffer = '';
  });
  bridge.on('exit', () => {
    stopTx('Остановился мост управления рацией');
    hfRequestId = null;
    closingTx = null;
    radio = { ...radio, online: false, transport_connected: false, screen_b64: null, channel_scan: { active: false, result: 'error' }, preset_busy: false };
    publishRadio();
    if (!shuttingDown) bridgeTimer = setTimeout(startBridge, 2000);
  });
  bridge.on('error', error => console.error('Radio bridge:', error.message));
}

function passwordMatches(role, supplied) {
  const expected = Buffer.from(passwords[role] || '');
  const actual = Buffer.from(supplied);
  return expected.length > 0 && actual.length === expected.length && timingSafeEqual(actual, expected);
}

function signedSession(role, expiry) {
  const payload = `${role}.${expiry}`;
  const signature = createHmac('sha256', passwords[role]).update(`sdr-v2:${payload}`).digest('hex');
  return `${payload}.${signature}`;
}

function requestRole(request) {
  const cookie = /(?:^|;\s*)sdr_role=(?:(operator|user)\.(\d{13})\.([a-f0-9]{64}))(?=;|$)/.exec(request.headers.cookie || '');
  if (cookie) {
    const [, role, timestamp, signature] = cookie;
    const expiry = Number(timestamp);
    if (passwords[role] && expiry > Date.now() && expiry <= Date.now() + sessionLifetimeMs
        && timingSafeEqual(Buffer.from(`${role}.${timestamp}.${signature}`), Buffer.from(signedSession(role, expiry)))) return role;
    return null;
  }
  const basic = /^Basic (.+)$/i.exec(request.headers.authorization || '');
  if (!basic) return null;
  const decoded = Buffer.from(basic[1], 'base64').toString('utf8');
  const split = decoded.indexOf(':');
  const role = decoded.slice(0, split);
  if (split > 0 && (role === 'operator' || role === 'user') && passwordMatches(role, decoded.slice(split + 1))) return role;
  return null;
}

function radioState(role) {
  const { ptt_ready, ptt_failed, ptt_released, hf_request_id, ...publicRadio } = radio;
  if (role !== 'operator') {
    delete publicRadio.aprs_revision;
    delete publicRadio.callsign;
    delete publicRadio.lat;
    delete publicRadio.lon;
  }
  const state = { ...publicRadio, autoProtocol, ta1js, aprs_tx: ta1js && role === 'operator' && txEnabled, screen_only: k5Viewer, audio_ready: audioReady,
    wfm_supported: supportsWfm(),
    hf_pending: Boolean(hfRequestId || radio.hf_pending),
    tx_enabled: role === 'operator' && !hfBlocksRadio() && txAvailable(), tx_active: Boolean(txSession),
    tx_preparing: Boolean(txSession && !txSession.ready),
    tx_restoring: Boolean(closingTx),
    scan_ai_enabled: !ta1js && scanAI.enabled, scan_ai: { ...scanAI.status, pending: scanAI.pending.length,
      processing: Boolean(scanAI.processing), workerError: scanAI.workerError },
    scan_ai_log_revision: scanAI.logRevision, popularity_revision: scanAI.revision };
  if (scanAI.status.active) {
    state.preset_busy = true;
    state.channel_scan = { active: false };
    state.spectrum = { ...radio.spectrum, active: false };
  }
  return state;
}

function writeRadioEvent(response, event) {
  if (!response.destroyed && !response.write(event)) response.destroy();
}

function publishRadio() {
  if (!radioStreams.size) return;
  const operator = JSON.stringify(radioState('operator'));
  if (operator === lastRadioEvent) return;
  lastRadioEvent = operator;
  const user = JSON.stringify(radioState('user'));
  for (const [response, {role}] of radioStreams) {
    writeRadioEvent(response, `data: ${role === 'operator' ? operator : user}\n\n`);
  }
}

const radioStreamHeartbeat = setInterval(() => {
  for (const [response, {request}] of radioStreams) {
    if (requestRole(request)) writeRadioEvent(response, ': keepalive\n\n');
    else response.end();
  }
}, 15000).unref();

function requireOperator(role, response) {
  if (role === 'operator') return true;
  response.writeHead(role ? 403 : 401, { 'Cache-Control': 'no-store' }).end();
  return false;
}

function txAvailable() {
  const hardware = /^hw:CARD=([\w-]+),DEV=(\d+)$/.exec(txDevice);
  return (!ta1js || (!radio.aprs && radio.modulation_applied === "FM")) && !k5Viewer && txEnabled && (!hardware || existsSync(`/proc/asound/${hardware[1]}/pcm${hardware[2]}p/info`));
}

function startEncoder() {
  const currentEncoder = spawn('/usr/bin/ffmpeg', [
    '-nostdin', '-hide_banner', '-loglevel', 'warning',
    '-f', 'alsa', '-ar', '48000', '-ac', '1', '-i', device,
    '-c:a', 'libmp3lame', '-b:a', '64k', '-ar', '48000',
    '-write_xing', '0', '-flush_packets', '1', '-f', 'mp3', 'pipe:1',
    ...(scanAI.enabled ? ['-map', '0:a:0', '-af', 'aresample=16000,asetpts=N/SR/TB', '-c:a', 'pcm_s16le', '-ac', '1',
      '-flush_packets', '1', '-f', 's16le', 'pipe:3'] : []),
  ], { stdio: ['ignore', 'pipe', 'inherit', ...(scanAI.enabled ? ['pipe'] : [])] });
  encoder = currentEncoder;
  encoder.stdio[3]?.on('data', chunk => {
    if (encoder === currentEncoder) scanAI.writePCM?.(chunk);
  });
  encoder.stdout.on('data', chunk => {
    if (!audioReady) {
      audioReady = true;
      publishRadio();
    }
    for (const response of listeners) {
      if (!response.write(chunk)) response.destroy();
    }
  });
  encoder.on('exit', (code, signal) => {
    if (shuttingDown || encoder !== currentEncoder) return;
    audioReady = false;
    publishRadio();
    console.error(`Audio encoder exited (${code ?? signal}); restarting`);
    for (const response of listeners) response.end();
    listeners.clear();
    restartTimer = setTimeout(startEncoder, 15000);
  });
  encoder.on('error', error => console.error('Audio encoder:', error.message));
}

function loginPage(error = false) { return `<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Вход · UV-K5</title><style>body{background:#181818;color:#f3f3f3;font:16px/1.5 system-ui,sans-serif;min-height:100vh;display:grid;place-items:center;margin:0;padding:24px}main{background:#272727;border:1px solid #414141;border-radius:16px;padding:32px;width:min(100%,420px)}h1{font-size:28px;margin:0 0 8px}p{color:#bdbdbd}label{display:grid;gap:8px;margin:24px 0 16px}input,button{font:inherit;border-radius:8px;padding:10px 12px;width:100%}input{background:#181818;border:1px solid #666;color:white}button{background:#a9c8ff;border:0;color:#111;cursor:pointer;font-weight:700}.error{color:#ffae92}</style><main><h1 data-login="0">Управление UV-K5</h1><p data-login="1">Введите пароль для доступа к пульту.</p>${error ? '<p class="error" data-login="2">Неверный пароль</p>' : ''}<form method="post" action="/login"><label><span data-login="3">Пароль</span><input type="password" name="password" autocomplete="current-password" required autofocus></label><button type="submit" data-login="4">Войти</button></form></main><script>
const loginLabels = {"en": ["UV-K5 control", "Enter the password to open the control panel.", "Incorrect password", "Password", "Sign in"], "ru": ["Управление UV-K5", "Введите пароль для доступа к пульту.", "Неверный пароль", "Пароль", "Войти"], "fr": ["Commande du UV-K5", "Saisissez le mot de passe pour accéder au panneau de commande.", "Mot de passe incorrect", "Mot de passe", "Se connecter"], "de": ["UV-K5-Steuerung", "Geben Sie das Passwort für die Steuerung ein.", "Falsches Passwort", "Passwort", "Anmelden"], "zh": ["UV-K5 控制面板", "请输入密码以打开控制面板。", "密码错误", "密码", "登录"], "es": ["Control del UV-K5", "Introduce la contraseña para abrir el panel de control.", "Contraseña incorrecta", "Contraseña", "Iniciar sesión"]};
const saved = localStorage.getItem('sdr-language') || navigator.language.split('-')[0];
const lang = Object.hasOwn(loginLabels, saved) ? saved : 'en';
document.documentElement.lang = lang;
document.title = loginLabels[lang][0];
document.querySelectorAll('[data-login]').forEach(element => {
  element.textContent = loginLabels[lang][Number(element.dataset.login)];
});
</script></html>`; }
const controlPage = readFileSync(new URL('./control.html', import.meta.url), 'utf8');
const txWorklet = readFileSync(new URL('./tx-worklet.js', import.meta.url));
const sessionCookie = 'Path=/; HttpOnly; Secure; SameSite=Lax';
const radioCommands = ['/api/radio/aprs', '/api/radio/bandwidth', '/api/radio/key', '/api/radio/scan', '/api/radio/tune', '/api/radio/modulation', '/api/radio/hf'];
const server = http.createServer((request, response) => {
  const pathname = new URL(request.url, 'http://localhost').pathname;
  const role = requestRole(request);
  if (pathname === '/api/radio/aprs/logs') {
    if (!requireOperator(role,response)) return;
    if (request.method !== 'GET') { response.writeHead(405).end(); return; }
    if (!ta1js || !radio.online || !radio.firmware?.startsWith('TA1JS')) { response.writeHead(409).end(); return; }
    const path = join(stateDirectory,'ta1js-packets.json');
    try {
      const log = existsSync(path) ? readFileSync(path) : '[]';
      response.writeHead(200,{'Content-Type':'application/json','Cache-Control':'no-store'}).end(log);
    } catch { response.writeHead(500).end(); }
    return;
  }
  if (pathname === '/api/radio/presets/scan-ai/logs') {
    if (!requireOperator(role, response)) return;
    if (request.method !== 'GET') { response.writeHead(405, { Allow: 'GET' }).end(); return; }
    const frequency = new URL(request.url, 'http://localhost').searchParams.get('frequency');
    const json = (status, data) => response.writeHead(status, {
      'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store',
    }).end(JSON.stringify(data));
    if (frequency !== null && (!Number.isFinite(Number(frequency)) || Number(frequency) < 0.15 || Number(frequency) > 600)) {
      json(400, { error: 'Некорректная частота' });
      return;
    }
    if (frequency === null) json(200, scanAI.history);
    else scanAI.logsFor(Number(frequency)).then(entries => json(200, entries), error => {
      console.error('Scan AI log:', error.message);
      json(500, { error: 'Не удалось прочитать журнал' });
    });
    return;
  }
  if (['/api/radio/presets', '/api/radio/presets/select', '/api/radio/presets/scan', '/api/radio/presets/scan-ai'].includes(pathname)) {
    handlePresetRequest(request, response, pathname, role);
    return;
  }
  if (['/', '/control', '/operator', '/user'].includes(pathname)
      && ['GET', 'HEAD'].includes(request.method)) {
    if (role && pathname !== `/${role}`) {
      response.writeHead(303, { Location: `/${role}`, 'Cache-Control': 'no-store' }).end();
      return;
    }
    const page = role ? controlPage.replace('data-role=""', `data-role="${role}"`) : loginPage();
    response.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
    response.end(request.method === 'HEAD' ? undefined : page);
    return;
  }
  if (pathname === '/logout' && request.method === 'POST') {
    response.writeHead(303, { Location: '/', 'Set-Cookie': `sdr_role=; Max-Age=0; ${sessionCookie}`,
      'Cache-Control': 'no-store' }).end();
    return;
  }
  if (pathname === '/api/radio/tx/worklet.js') {
    if (!requireOperator(role, response)) return;
    if (request.method !== 'GET') {
      response.writeHead(405, { Allow: 'GET' }).end();
      return;
    }
    response.writeHead(200, {
      'Content-Type': 'text/javascript; charset=utf-8', 'Cache-Control': 'no-store',
    }).end(txWorklet);
    return;
  }
  if (pathname.startsWith('/api/radio/tx/')) {
    if (!requireOperator(role, response)) return;
    if (request.method !== 'POST' || request.headers['x-sdr-control'] !== '1') {
      response.writeHead(405).end(); return;
    }
    if (pathname === '/api/radio/tx/start') {
      if (hfBlocksRadio()) { response.writeHead(409).end(); return; }
      if (!txAvailable()) {
        response.writeHead(503, { 'Content-Type': 'text/plain; charset=utf-8' }).end('USB-аудиовыход недоступен');
        return;
      }
      if (txSession || closingTx || scanAI.status.active || radio.preset_busy || !radio.online || radio.spectrum?.active || !bridge?.stdin.writable) {
        response.writeHead(409).end(); return;
      }
      startTx(response);
      return;
    }
    if (!txSession || request.headers['x-tx-id'] !== txSession.id) {
      response.writeHead(409).end(); return;
    }
    if (pathname === '/api/radio/tx/stop') {
      stopTx();
      response.writeHead(204).end(); return;
    }
    if (pathname === '/api/radio/tx/audio' && request.headers['content-type'] === 'application/octet-stream') {
      const chunks = [];
      let length = 0;
      request.on('data', chunk => {
        length += chunk.length;
        if (length > 16384) request.destroy();
        else chunks.push(chunk);
      });
      request.on('end', () => {
        if (length < 2 || length % 2 || !txSession || request.headers['x-tx-id'] !== txSession.id) {
          response.writeHead(400).end(); return;
        }
        const session = txSession;
        if (!session.encoder.stdin.write(Buffer.concat(chunks))) {
          stopTx(); response.writeHead(429).end(); return;
        }
        session.lastAudio = Date.now();
        if (bridge?.stdin.writable && session.lastAudio - session.lastPtt > 250) {
          bridge.stdin.write(JSON.stringify({ ptt: session.lastPtt ? 'keepalive' : 'start', id: session.id }) + '\n');
          session.lastPtt = session.lastAudio;
        }
        response.writeHead(204).end();
      });
      return;
    }
    response.writeHead(404).end(); return;
  }
  if (pathname === '/login' && request.method === 'POST') {
    if (request.headers['content-type'] !== 'application/x-www-form-urlencoded') { response.writeHead(415).end(); return; }
    let body = '';
    request.on('data', chunk => { body += chunk; if (body.length > 256) request.destroy(); });
    request.on('end', () => {
      const supplied = new URLSearchParams(body).get('password') || '';
      const loginRole = passwordMatches('operator', supplied) ? 'operator' : passwordMatches('user', supplied) ? 'user' : null;
      if (!loginRole) {
        response.writeHead(401, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' }).end(loginPage(true));
        return;
      }
      const token = signedSession(loginRole, Date.now() + sessionLifetimeMs);
      response.writeHead(303, { Location: `/${loginRole}`, 'Set-Cookie': `sdr_role=${token}; Max-Age=43200; ${sessionCookie}`, 'Cache-Control': 'no-store' }).end();
    });
    return;
  }
  if (pathname === '/api/radio/events' && request.method === 'GET') {
    if (!role) { response.writeHead(401, { 'Cache-Control': 'no-store' }).end(); return; }
    if (!radioStreams.size) lastRadioEvent = '';
    response.writeHead(200, { 'Content-Type': 'text/event-stream; charset=utf-8',
      'Cache-Control': 'no-store, no-transform', 'X-Accel-Buffering': 'no' });
    radioStreams.set(response, {request, role});
    response.on('close', () => radioStreams.delete(response));
    writeRadioEvent(response, `retry: 1000\ndata: ${JSON.stringify(radioState(role))}\n\n`);
    return;
  }
  if (pathname === '/api/radio' || radioCommands.includes(pathname)) {
    if (!role) { response.writeHead(401, { 'Cache-Control': 'no-store' }).end(); return; }
    if (pathname === '/api/radio' && request.method === 'GET') {
      response.writeHead(200, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
      response.end(JSON.stringify(radioState(role)));
      return;
    }
    if (radioCommands.includes(pathname) && request.method === 'POST') {
      if (!requireOperator(role, response)) return;
      if (request.headers['x-sdr-control'] !== '1' || request.headers['content-type'] !== 'application/json') {
        response.writeHead(400).end(); return;
      }
      if (k5Viewer) { response.writeHead(409).end(); return; }
      let body = '';
      request.on('data', chunk => { body += chunk; if (body.length > 256) request.destroy(); });
      request.on('end', () => {
        let command;
        try { command = JSON.parse(body); } catch { response.writeHead(400).end(); return; }
        if (!command || typeof command !== 'object' || Array.isArray(command)) {
          response.writeHead(400).end(); return;
        }
        if (ta1js && ['/api/radio/hf','/api/radio/scan','/api/radio/tune'].includes(pathname)) {
          response.writeHead(409).end(); return;
        }
        if (pathname === '/api/radio/hf') {
          const { mode, frequency_khz: khz } = command;
          if (mode !== 'off' && (!validSiFrequency(mode, khz))) {
            response.writeHead(400).end(); return;
          }
          if (!radio.online || !bridge?.stdin.writable) { response.writeHead(503).end(); return; }
          if (!hfCanTune(false, true) || (mode === 'WFM' && !supportsWfm())) { response.writeHead(409).end(); return; }
          tuneHf(mode, mode === 'off' ? 0 : khz);
          response.writeHead(202).end();
          return;
        }
        if (pathname === '/api/radio/scan' && radio.hf && radio.hf.mode !== 'off') {
          if (!radio.online || !bridge?.stdin.writable || !/0[._]32[._]21y$/.test(radio.firmware)) {
            response.writeHead(409).end(); return;
          }
          if (command.action === 'stop' && radio.spectrum?.hf) {
            bridge.stdin.write('{"scan":"stop"}\n');
          } else if (command.action === 'start' && hfCanTune() && !radio.hf_error) {
            const { bins, step } = command;
            if (!Number.isInteger(bins) || bins < 3 || bins > 127 || !(bins % 2) || ![1,2,5,10].includes(step)) {
              response.writeHead(400).end(); return;
            }
            bridge.stdin.write(JSON.stringify({hf_scan: bins, step}) + '\n');
          } else { response.writeHead(409).end(); return; }
          response.writeHead(202).end(); return;
        }
        if (hfBlocksRadio()) { response.writeHead(409).end(); return; }
        if (pathname === '/api/radio/aprs' || pathname === '/api/radio/bandwidth') {
          if (!ta1js || !radio.online || !radio.firmware?.startsWith('TA1JS') || txSession || radio.mode === 'TX') { response.writeHead(409).end(); return; }
          const {action, to, text, bandwidth} = command;
          if (pathname.endsWith('/bandwidth') && [0,1].includes(bandwidth)) {
            command = {bandwidth};
          } else if (!pathname.endsWith('/aprs')) {
            response.writeHead(400).end(); return;
          } else if (action === 'settings') {
            const {callsign,ssid,interval,lat,lon} = command;
            if (radio.aprs || radio.view !== 0) { response.writeHead(409).end(); return; }
            if (typeof callsign !== 'string' || !/^[A-Z0-9]{3,6}$/.test(callsign)
                || !Number.isInteger(ssid) || ssid<0 || ssid>15
                || !Number.isInteger(interval) || interval<0 || interval>60
                || !Number.isFinite(lat) || Math.abs(lat)>90 || !Number.isFinite(lon) || Math.abs(lon)>180) {
              response.writeHead(400).end(); return;
            }
            command = {aprs:action,callsign,ssid,interval,lat,lon};
          } else if (action === 'off' || (action === 'on' && (txEnabled || radio.callsign === 'N0CALL'))) {
            command = {aprs:action};
          } else if (!txEnabled || !radio.callsign || radio.callsign === 'N0CALL' || !radio.aprs) {
            response.writeHead(403).end(); return;
          } else if (action === 'beacon') {
            command = {aprs:action};
          } else if (action === 'message' && typeof to === 'string' && /^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?$/.test(to)
                     && typeof text === 'string' && /^[ -~]{1,30}$/.test(text) && text.trim()) {
            command = {aprs:action,to,text};
          } else { response.writeHead(400).end(); return; }
        } else if (pathname === '/api/radio/tune') {
          const frequency = command.frequency_mhz;
          if (!Number.isFinite(frequency) || frequency < 50 || frequency > 600
              || !radio.spectrum?.active || txSession) { response.writeHead(400).end(); return; }
          command = { tune_mhz: frequency };
        } else if (pathname === '/api/radio/modulation') {
          if (!['FM', 'AM', 'USB'].includes(command.mode) || radio.spectrum?.active || txSession) {
            response.writeHead(400).end(); return;
          }
          command = { modulation: command.mode };
        } else if (pathname === '/api/radio/key') {
          if (!allowedKeys.has(command.key) || radio.spectrum?.active || txSession) { response.writeHead(400).end(); return; }
          command = { key: command.key, held: ta1js && command.held === true };
        } else if (command.action === 'stop') {
          command = { scan: 'stop' };
        } else if (command.action === 'start') {
          if (txSession) { response.writeHead(409).end(); return; }
          const center = command.center_mhz, span = command.span_mhz, bins = command.bins ?? 25;
          if (!Number.isFinite(center) || ![0.25, 0.5, 1, 2].includes(span)
              || !Number.isInteger(bins) || bins < 3 || bins > 767 || bins % 2 !== 1
              || center - span / 2 < 50 || center + span / 2 > 600) {
            response.writeHead(400).end(); return;
          }
          command = { scan: 'start', center_mhz: center, span_mhz: span, bins };
        } else { response.writeHead(400).end(); return; }
        if (!radio.online || !bridge?.stdin.writable) { response.writeHead(503).end(); return; }
        if (closingTx || scanAI.status.active || (radio.preset_busy && !(command.scan === 'stop' && radio.spectrum?.preparing))) {
          response.writeHead(409).end(); return;
        }
        bridge.stdin.write(JSON.stringify(command) + '\n');
        response.writeHead(202).end();
      });
      return;
    }
    response.writeHead(405, { Allow: radioCommands.includes(pathname) ? 'POST' : 'GET, HEAD' }).end();
    return;
  }
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    response.writeHead(405, { Allow: 'GET, HEAD' }).end();
    return;
  }
  if (pathname === '/healthz') {
    response.writeHead(200, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
    response.end(JSON.stringify({ online: radio.online, audio: audioReady, listeners: listeners.size }));
  } else if (pathname === '/live.mp3') {
    if (!role) { response.writeHead(401, { 'Cache-Control': 'no-store' }).end(); return; }
    if (!audioReady) {
      response.writeHead(503, { 'Retry-After': '2' }).end();
      return;
    }
    response.writeHead(200, { 'Content-Type': 'audio/mpeg', 'Cache-Control': 'no-store, no-transform', 'X-Accel-Buffering': 'no' });
    if (request.method === 'HEAD') { response.end(); return; }
    listeners.add(response);
    response.on('close', () => listeners.delete(response));
  } else {
    response.writeHead(404).end();
  }
});
server.listen(port, '127.0.0.1', () => console.log(`SDR audio ready on 127.0.0.1:${port}`));
startBridge();
startEncoder();
for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => {
  shuttingDown = true;
  scanAI.stop();
  stopTx();
  clearTimeout(restartTimer);
  clearTimeout(bridgeTimer);
  clearInterval(radioStreamHeartbeat);
  for (const response of radioStreams.keys()) response.end();
  radioStreams.clear();
  for (const response of listeners) response.end();
  listeners.clear();
  encoder?.removeAllListeners('exit');
  encoder?.kill();
  bridge?.removeAllListeners('exit');
  bridge?.kill();
  server.close();
  server.closeAllConnections();
  setTimeout(() => process.exit(0), 2000).unref();
});
