import http from 'node:http';
import { spawn } from 'node:child_process';
import { createHmac, randomBytes, timingSafeEqual } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const port = Number(process.env.PORT || 8090);
const device = process.env.ALSA_DEVICE || 'hw:CARD=Device,DEV=0';
const listeners = new Set();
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
const qdnhHost = process.env.QDNH_HOST;
const allowedKeys = new Set(['0','1','2','3','4','5','6','7','8','9','UP','DOWN','MENU','EXIT','SCAN','FN','SIDE1','SIDE2']);
const txEnabled = process.env.TX_ENABLED === '1';
const txDevice = process.env.TX_ALSA_DEVICE || 'hw:CARD=Device,DEV=0';
let txSession = null;
function stopTx() {
  const session = txSession;
  if (!session) return;
  txSession = null;
  session.encoder.stdin.end();
  session.encoder.kill();
  if (bridge?.stdin.writable) bridge.stdin.write(JSON.stringify({ ptt: 'stop' }) + '\n');
}

function startTx() {
  const encoder = spawn('/usr/bin/ffmpeg', [
    '-nostdin', '-hide_banner', '-loglevel', 'error',
    '-f', 's16le', '-ar', '22050', '-ac', '1', '-i', 'pipe:0',
    '-af', 'highpass=f=200,lowpass=f=3000,alimiter=limit=0.8',
    '-ar', '48000', '-ac', '2', '-sample_fmt', 's16', '-f', 'alsa', txDevice,
  ], { stdio: ['pipe', 'ignore', 'inherit'] });
  const session = { id: randomBytes(16).toString('hex'), encoder, startedAt: Date.now(), lastAudio: Date.now(), lastPtt: 0 };
  txSession = session;
  encoder.on('error', error => { console.error('TX audio:', error.message); if (txSession === session) stopTx(); });
  encoder.on('exit', () => { if (txSession === session) stopTx(); });
  encoder.stdin.on('error', error => { console.error('TX input:', error.message); if (txSession === session) stopTx(); });
  return session.id;
}

setInterval(() => {
  if (txSession && (Date.now() - txSession.lastAudio > 1500 || Date.now() - txSession.startedAt > 60000
      || !radio.online || radio.spectrum?.active)) stopTx();
}, 250).unref();

function startBridge() {
  bridge = spawn('/usr/bin/python3', [fileURLToPath(new URL('./dock_bridge.py', import.meta.url)), qdnhHost ? 'QDNH' : serialDevice], {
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
      try { radio = JSON.parse(line); } catch { /* discard incomplete telemetry */ }
    }
    if (bridgeBuffer.length > 65536) bridgeBuffer = '';
  });
  bridge.on('exit', () => {
    stopTx();
    radio = { ...radio, online: false, transport_connected: false, screen_b64: null };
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

function requireOperator(role, response) {
  if (role === 'operator') return true;
  response.writeHead(role ? 403 : 401, { 'Cache-Control': 'no-store' }).end();
  return false;
}

function txAvailable() {
  const hardware = /^hw:CARD=([\w-]+),DEV=(\d+)$/.exec(txDevice);
  return txEnabled && (!hardware || existsSync(`/proc/asound/${hardware[1]}/pcm${hardware[2]}p/info`));
}

function startEncoder() {
  const currentEncoder = spawn('/usr/bin/ffmpeg', [
    '-nostdin', '-hide_banner', '-loglevel', 'warning',
    '-f', 'alsa', '-ar', '48000', '-ac', '1', '-i', device,
    '-c:a', 'libmp3lame', '-b:a', '64k', '-ar', '48000',
    '-write_xing', '0', '-flush_packets', '1', '-f', 'mp3', 'pipe:1',
  ], { stdio: ['ignore', 'pipe', 'inherit'] });
  encoder = currentEncoder;
  encoder.stdout.on('data', chunk => {
    audioReady = true;
    for (const response of listeners) {
      if (!response.write(chunk)) response.destroy();
    }
  });
  encoder.on('exit', (code, signal) => {
    if (shuttingDown || encoder !== currentEncoder) return;
    audioReady = false;
    console.error(`Audio encoder exited (${code ?? signal}); restarting`);
    for (const response of listeners) response.end();
    listeners.clear();
    restartTimer = setTimeout(startEncoder, 15000);
  });
  encoder.on('error', error => console.error('Audio encoder:', error.message));
}

function loginPage(error = false) { return `<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Вход · UV-K5</title><style>body{background:#181818;color:#f3f3f3;font:16px/1.5 system-ui,sans-serif;min-height:100vh;display:grid;place-items:center;margin:0;padding:24px}main{background:#272727;border:1px solid #414141;border-radius:16px;padding:32px;width:min(100%,420px)}h1{font-size:28px;margin:0 0 8px}p{color:#bdbdbd}label{display:grid;gap:8px;margin:24px 0 16px}input,button{font:inherit;border-radius:8px;padding:10px 12px;width:100%}input{background:#181818;border:1px solid #666;color:white}button{background:#a9c8ff;border:0;color:#111;cursor:pointer;font-weight:700}.error{color:#ffae92}</style><main><h1>Управление UV-K5</h1><p>Введите пароль для доступа к пульту.</p>${error ? '<p class="error">Неверный пароль</p>' : ''}<form method="post" action="/login"><label>Пароль<input type="password" name="password" autocomplete="current-password" required autofocus></label><button type="submit">Войти</button></form></main></html>`; }
const controlPage = readFileSync(new URL('./control.html', import.meta.url), 'utf8');
const sessionCookie = 'Path=/; HttpOnly; Secure; SameSite=Lax';
const radioCommands = ['/api/radio/key', '/api/radio/scan', '/api/radio/tune', '/api/radio/modulation'];
const server = http.createServer((request, response) => {
  const pathname = new URL(request.url, 'http://localhost').pathname;
  const role = requestRole(request);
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
  if (pathname.startsWith('/api/radio/tx/')) {
    if (!requireOperator(role, response)) return;
    if (request.method !== 'POST' || request.headers['x-sdr-control'] !== '1') {
      response.writeHead(405).end(); return;
    }
    if (pathname === '/api/radio/tx/start') {
      if (!txAvailable()) { response.writeHead(503).end('Аудиовыход недоступен'); return; }
      if (txSession || !radio.online || radio.spectrum?.active || !bridge?.stdin.writable) {
        response.writeHead(409).end(); return;
      }
      const id = startTx();
      response.writeHead(200, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }).end(JSON.stringify({ id }));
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
          bridge.stdin.write(JSON.stringify({ ptt: session.lastPtt ? 'keepalive' : 'start' }) + '\n');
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
  if (pathname === '/api/radio' || radioCommands.includes(pathname)) {
    if (!role) { response.writeHead(401, { 'Cache-Control': 'no-store' }).end(); return; }
    if (pathname === '/api/radio' && request.method === 'GET') {
      response.writeHead(200, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
      response.end(JSON.stringify({ ...radio, tx_enabled: role === 'operator' && txAvailable(), tx_active: Boolean(txSession) }));
      return;
    }
    if (radioCommands.includes(pathname) && request.method === 'POST') {
      if (!requireOperator(role, response)) return;
      if (request.headers['x-sdr-control'] !== '1' || request.headers['content-type'] !== 'application/json') {
        response.writeHead(400).end(); return;
      }
      let body = '';
      request.on('data', chunk => { body += chunk; if (body.length > 256) request.destroy(); });
      request.on('end', () => {
        let command;
        try { command = JSON.parse(body); } catch { response.writeHead(400).end(); return; }
        if (!command || typeof command !== 'object' || Array.isArray(command)) {
          response.writeHead(400).end(); return;
        }
        if (pathname === '/api/radio/tune') {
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
          command = { key: command.key };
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
  stopTx();
  clearTimeout(restartTimer);
  clearTimeout(bridgeTimer);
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
