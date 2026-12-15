import { randomUUID } from 'node:crypto';
import { createReadStream, existsSync } from 'node:fs';
import { appendFile, mkdir, readdir } from 'node:fs/promises';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { setTimeout as delay } from 'node:timers/promises';

const sampleRate = 16000;
const clipSeconds = 60;
const clipBytes = clipSeconds * sampleRate * 2;
const maxPending = 8;
const historyLimit = 200;
const validConfidence = value => Number.isFinite(value) && value >= 0 && value <= 1;
const frequencyKey = frequency => frequency.toFixed(5);

function wav(pcm) {
  const header = Buffer.alloc(44);
  header.write('RIFF');
  header.writeUInt32LE(pcm.length + 36, 4);
  header.write('WAVEfmt ', 8);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20); // PCM
  header.writeUInt16LE(1, 22); // Mono
  header.writeUInt32LE(sampleRate, 24);
  header.writeUInt32LE(sampleRate * 2, 28);
  header.writeUInt16LE(2, 32);
  header.writeUInt16LE(16, 34);
  header.write('data', 36);
  header.writeUInt32LE(pcm.length, 40);
  return Buffer.concat([header, pcm]);
}

export class ScanAI {
  constructor({ stateDirectory, port, minimumConfidence, connection, publish }) {
    this.enabled = Number.isInteger(port) && port > 0 && port <= 65535;
    this.baseURL = `http://127.0.0.1:${port}`;
    this.minimumConfidence = validConfidence(minimumConfidence) ? minimumConfidence : 0.75;
    this.directory = join(stateDirectory, 'scan-ai');
    this.connection = connection;
    this.publish = publish;
    this.counts = new Map();
    this.revision = randomUUID();
    this.status = { active: false };
    this.pending = [];
    this.history = [];
    this.logFrequencies = new Set();
    this.logRevision = randomUUID();
  }

  async load() {
    if (this.enabled) await mkdir(this.directory, { recursive: true, mode: 0o700 });
    if (!existsSync(this.directory)) return;
    for (const name of await readdir(this.directory)) {
      if (!/^\d{1,3}\.\d{5}\.jsonl$/.test(name)) continue;
      const lines = createInterface({ input: createReadStream(join(this.directory, name)), crlfDelay: Infinity });
      let count = 0;
      for await (const line of lines) {
        try {
          const entry = JSON.parse(line);
          if (entry?.accepted === true) count++;
          if (typeof entry?.text === 'string' && typeof entry.timestamp === 'string') this.remember(entry);
        } catch { console.warn('Scan AI: неполная строка журнала', name); }
      }
      this.counts.set(name.slice(0, -6), count);
    }
  }

  remember({ timestamp, frequency_mhz, mode, text, confidence, score, accepted, duration_seconds }) {
    this.logFrequencies.add(frequencyKey(frequency_mhz));
    this.history.push({ timestamp, frequency_mhz, mode, text, confidence, score, accepted, duration_seconds });
    this.history.sort((a, b) => b.timestamp.localeCompare(a.timestamp));
    if (this.history.length > historyLimit) this.history.pop();
  }

  async logsFor(frequency) {
    const key = frequencyKey(frequency);
    if (!this.logFrequencies.has(key)) return [];
    const recent = [];
    const lines = createInterface({ input: createReadStream(join(this.directory, key + '.jsonl')), crlfDelay: Infinity });
    for await (const line of lines) {
      try {
        const { timestamp, frequency_mhz, mode, text, confidence, score, accepted } = JSON.parse(line);
        if (!Number.isFinite(Date.parse(timestamp)) || typeof text !== 'string') continue;
        recent.push({ timestamp, frequency_mhz, mode, text, confidence, score, accepted });
        if (recent.length > historyLimit) recent.shift();
      } catch { /* An interrupted write may leave an incomplete line. */ }
    }
    return recent.sort((a, b) => b.timestamp.localeCompare(a.timestamp));
  }

  enqueue(clip) {
    this.pending.push(clip);
    if (!this.processing) void this.processQueue();
    this.publish();
  }

  async processQueue() {
    this.processing = true;
    try {
      while (this.pending.length) {
        const { channel, pcm, timestamp } = this.pending.shift();
        this.publish();
        try {
          await this.transcribe(channel, pcm, timestamp);
          this.workerError = null;
        } catch (error) {
          this.workerError = error.message;
          console.warn('Scan AI transcription:', error.message);
        }
      }
    } finally {
      this.processing = false;
      this.publish();
    }
  }

  popularity(frequency) {
    return this.counts.get(frequencyKey(frequency)) ?? 0;
  }

  update(fields) {
    Object.assign(this.status, fields);
    this.publish();
  }

  start(channels) {
    this.controller = new AbortController();
    this.status = { active: true, phase: 'waiting', cycle: 0, checked: 0, total: channels.length };
    this.publish();
    this.run(channels, this.controller.signal).catch(error => {
      if (!this.controller.signal.aborted) console.error('Scan AI:', error.message);
    }).finally(async () => {
      await this.restoreSquelch();
      this.update({ active: false, phase: 'stopped' });
    });
  }

  stop() {
    if (!this.status.active) return;
    this.update({ phase: 'stopping' });
    this.controller.abort();
  }

  async restoreSquelch() {
    if (this.connection().radio.scan_sql_previous == null) return;
    const { bridge } = this.connection();
    if (!bridge?.stdin.writable) return;
    bridge.stdin.write(JSON.stringify({ scan_squelch_restore: true }) + '\n');
    const deadline = Date.now() + 6000;
    while (Date.now() < deadline) {
      const current = this.connection();
      if (current.bridge !== bridge || !current.radio.online
          || current.radio.scan_sql_previous == null) return;
      await delay(80);
    }
  }

  async run(channels, signal) {
    while (!signal.aborted) {
      this.update({ phase: 'waiting', current: null, checked: 0 });
      try {
        if (!this.connection().radio.online || !this.connection().audioReady) {
          throw Error('Рация или аудиовход недоступны');
        }

        this.update({ cycle: this.status.cycle + 1, error: null });
        for (let offset = 0; offset < channels.length;) {
          const { radio, switchReceiver } = this.connection();
          let channel = channels[offset];
          if (channel[3]) {
            this.update({ phase: 'signal', current: channel[0], checked: offset + 1 });
            await this.restoreSquelch();
            await switchReceiver(channel[2], Math.round(channel[1] * 1000), channel[0], signal);
            offset++;
          } else {
            if (radio.hf && radio.hf.mode !== 'off') await switchReceiver('off', 0, null, signal);
            let end = offset + 1;
            while (end < channels.length && !channels[end][3]) end++;
            const result = await this.probe(channels.slice(offset, end), offset, signal);
            if (!result.checked) break;
            offset += result.checked;
            if (result.result !== 'found') continue;
            channel = channels[offset - 1];
            if (!channel || result.found !== channel[0]) throw Error('Рация вернула другую частоту');
          }
          if (this.pending.length >= maxPending) {
            this.update({ skipped: (this.status.skipped ?? 0) + 1 });
            continue;
          }
          this.update({ phase: 'recording', current: channel[0] });
          await delay(350, undefined, { signal });
          const timestamp = new Date().toISOString();
          const pcm = await this.capture(channel, signal);
          if (pcm) this.enqueue({ channel, pcm, timestamp });
        }
        await delay(300, undefined, { signal });
      } catch (error) {
        signal.throwIfAborted();
        this.update({ phase: 'waiting', error: error.message });
        console.warn('Scan AI:', error.message);
        await delay(5000, undefined, { signal });
      }
    }
  }

  async probe(channels, offset, signal) {
    signal.throwIfAborted();
    const { bridge, radio } = this.connection();
    if (!bridge?.stdin.writable || !radio.online || radio.preset_busy) throw Error('Рация недоступна или занята');
    const run = randomUUID();
    const send = command => bridge.stdin.write(JSON.stringify(command) + '\n');
    this.update({ phase: 'signal', current: channels[0][0], error: null });
    send({ channel_scan: channels, run, keep_squelch_open: true });
    const deadline = AbortSignal.any([signal, AbortSignal.timeout(12000 + channels.length * 3500)]);
    try {
      while (true) {
        deadline.throwIfAborted();
        const current = this.connection();
        if (current.bridge !== bridge || !current.radio.online) throw Error('Связь с рацией потеряна');
        const status = current.radio.channel_scan;
        if (status?.run === run) {
          this.update({ current: status.current, checked: offset + status.checked });
          if (!status.active && !current.radio.preset_busy) {
            if (status.result === 'error') throw Error('Рация не смогла измерить уровень сигнала');
            if (status.result === 'found' || status.result === 'quiet') return status;
            throw Error('Проверка сигнала прервана');
          }
        }
        await delay(80, undefined, { signal: deadline });
      }
    } catch (error) {
      if (this.connection().bridge === bridge && bridge.stdin.writable) {
        send({ channel_scan_stop: true });
        const until = Date.now() + 5500;
        while (Date.now() < until) {
          const current = this.connection();
          if (current.bridge !== bridge || !current.radio.online) break;
          const status = current.radio.channel_scan;
          if (status?.run === run && !status.active && !current.radio.preset_busy) break;
          await delay(80);
        }
      }
      throw error;
    }
  }

  async capture([id, , mode, si], signal) {
    const tuned = r => r.current_preset_id === id && (si ? r.hf?.mode : r.modulation_applied) === mode;
    const captureSignal = AbortSignal.any([signal, AbortSignal.timeout((clipSeconds + 15) * 1000)]);
    const { radio, bridge, pcmStream } = this.connection();
    if (!pcmStream || !radio.online || !tuned(radio)) {
      throw Error('Аудиовход недоступен или рация не завершила настройку');
    }
    const buffer = Buffer.alloc(clipBytes);
    let offset = 0;
    try {
      return await new Promise((resolve, reject) => {
        this.writePCM = chunk => {
          const current = this.connection();
          if (!current.audioReady || current.pcmStream !== pcmStream || current.bridge !== bridge
              || !current.radio.online || !tuned(current.radio)) {
            reject(Error('Приём на выбранной частоте прерван'));
            return;
          }
          const before = offset;
          offset += chunk.copy(buffer, offset);
          // SI4732 has no Dock RSSI. Skip near-silence after one second of PCM.
          if (si && before < sampleRate * 2 && offset >= sampleRate * 2) {
            let sum = 0, squares = 0;
            for (let i = 0; i < sampleRate; i++) {
              const sample = buffer.readInt16LE(2 * i);
              sum += sample;
              squares += sample * sample;
            }
            if (squares / sampleRate - (sum / sampleRate) ** 2 < 64) return resolve(null);
          }
          if (offset === clipBytes) resolve(buffer);
        };
        captureSignal.addEventListener('abort', () => reject(captureSignal.reason), { once: true });
        if (captureSignal.aborted) reject(captureSignal.reason);
      });
    } finally {
      this.writePCM = null;
    }
  }

  async transcribe([id, frequency, mode], pcm, timestamp) {
    const response = await fetch(this.baseURL + '/v1/transcribe', {
      method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: wav(pcm),
      signal: AbortSignal.timeout(180000), redirect: 'error',
    });
    if (!response.ok) throw Error(`gigastt /v1/transcribe: HTTP ${response.status}`);
    const result = await response.json();
    if (typeof result?.text !== 'string') throw Error('gigastt вернул ответ без поля text');
    if (!result.text.trim()) return;

    const confidence = validConfidence(result.confidence) ? result.confidence : null;
    const words = Array.isArray(result.words) ? result.words : [];
    const scores = words.map(word => word?.confidence).filter(validConfidence);
    const score = confidence ?? (scores.length ? scores.reduce((sum, value) => sum + value, 0) / scores.length : null);
    const russianWords = result.text.match(/[а-яё]{3,}/giu) ?? [];
    const accepted = score !== null && score >= this.minimumConfidence
      && russianWords.some(word => new Set(word.toLowerCase()).size > 1);
    const key = frequencyKey(frequency);
    const entry = { timestamp, preset_id: id, frequency_mhz: frequency, mode, text: result.text, confidence,
      words, score, accepted, duration_seconds: clipSeconds };
    await appendFile(join(this.directory, key + '.jsonl'), JSON.stringify(entry) + '\n', { mode: 0o600, flush: true });
    this.remember(entry);
    this.logRevision = randomUUID();
    if (accepted) {
      this.counts.set(key, this.popularity(frequency) + 1);
      this.revision = randomUUID();
    }
    this.publish();
  }
}
