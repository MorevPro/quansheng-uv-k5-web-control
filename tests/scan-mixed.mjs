import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ScanAI } from '../scan-ai.mjs';

test('Mixed scan skips silence, records audio and returns to the main radio', { timeout: 5000 }, async () => {
  const calls = [];
  const controller = new AbortController();
  const radio = { online: true, hf: { mode: 'off' } };
  const state = {
    radio, audioReady: true, pcmStream: {},
    async switchReceiver(mode, khz, id) {
      calls.push([mode, khz]);
      radio.hf = { mode };
      radio.current_preset_id = id;
    },
  };
  const scan = new ScanAI({ stateDirectory: '.', connection: () => state, publish() {} });
  scan.probe = async channels => {
    calls.push(channels.map(c => c[0]));
    if (channels[0][0] === 'end') controller.abort();
    return { checked: channels.length, result: 'quiet' };
  };
  scan.enqueue = ({channel, pcm}) => calls.push([channel[0], pcm.length]);
  const timer = setInterval(() => {
    const pcm = Buffer.alloc(32000);
    if (radio.current_preset_id === 'music') pcm.fill(Buffer.from([0, 0, 255, 0]));
    scan.writePCM?.(pcm);
  }, 5);
  try {
    await assert.rejects(scan.run([
      ['start', 145, 'FM'], ['quiet', 0.153, 'AM', true],
      ['music', 98, 'WFM', true], ['end', 433, 'FM'],
    ], controller.signal), { name: 'AbortError' });
    assert.deepEqual(calls, [['start'], ['AM', 153], ['WFM', 98000], ['music', 1920000], ['off', 0], ['end']]);
  } finally { clearInterval(timer); }
});
