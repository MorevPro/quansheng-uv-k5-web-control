"""TA1JS UART RC. One reader multiplexes LCD, command replies and APRS lines."""
import base64
import json
import os
import select
from pathlib import Path
import signal
import struct
import dock_bridge
import sys
import time
from dock_bridge import KEYS, MODULATIONS, XOR, emit, frame, serial_open, usb_serial_ports

clock = time.monotonic
SESSION = bytes.fromhex('469c6f64')


class UART:
    def __init__(self, fd, directory=None):
        self.fd = fd
        self.buf = bytearray()
        self.log = []
        self.history = Path(directory)/'ta1js-packets.json' if directory else None
        self.revision = 0
        self.log_error = False
        if self.history and self.history.exists():
            self.log = json.loads(self.history.read_text())[-1000:]
            self.revision = self.history.stat().st_mtime_ns // 1000000

    def packet(self, text):
        self.log.append(time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())+' '+text)
        del self.log[:-1000]
        self.revision = max(self.revision+1,int(time.time()*1000))
        if self.history:
            tmp = self.history.with_suffix('.tmp')
            try:
                with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w') as f:
                    json.dump(self.log,f,ensure_ascii=False)
                tmp.replace(self.history)
                self.log_error = False
            except OSError as exc:
                self.log_error = True
                print('APRS log:',exc,file=sys.stderr)

    def parse(self):
        b = self.buf
        while b:
            if b.startswith(b'APRS:'):
                end = b.find(b'\n')
                if end < 0 and len(b) < 2048:
                    break
                if end >= 0:
                    self.packet(b[5:end].decode('ascii','replace').strip()[:300])
                    del b[:end+1]
                    continue
            if b.startswith(b'\xab\xed'):
                if len(b) < 1026:
                    break
                yield_data = bytes(b[2:1026])
                del b[:1026]
                yield 0xa03, yield_data
            elif b.startswith(b'\xab\xcd'):
                if len(b) < 4:
                    break
                n = int.from_bytes(b[2:4], 'little')
                if 4 <= n <= 512:
                    if len(b) < n+8:
                        break
                    if b[n+6:n+8] == b'\xdc\xba':
                        p = bytes(v ^ XOR[i%16] for i,v in enumerate(b[4:4+n]))
                        del b[:n+8]
                        yield int.from_bytes(p[:2], 'little'), p
                        continue
                del b[0]
            elif b'APRS:'.startswith(b) or b == b'\xab':
                break
            else:
                del b[0]

    def read(self):
        data = os.read(self.fd, 4096)
        if not data:
            raise ConnectionError()
        self.buf.extend(data)
        return list(self.parse())

    def ask(self, cmd, payload=b'', reply=None, timeout=.45):
        os.write(self.fd, frame(cmd, payload))
        deadline = clock()+timeout
        while select.select([self.fd], [], [], max(0, deadline-clock()))[0]:
            for code, p in self.read():
                if code == (reply or cmd+1):
                    return p
            if clock() >= deadline:
                break
        self.buf.clear()
        raise TimeoutError(hex(cmd))

    def query(self, cmd, *args, **kwargs):
        # Only read-only requests can be retried after a missing reply.
        for attempt in range(3):
            try:
                return self.ask(cmd, *args, **kwargs)
            except TimeoutError:
                if attempt == 2:
                    raise
                time.sleep(.04)

    def rc(self, cmd, *args):
        p = self.ask(cmd, bytes(args), 0xb81)
        if p[6:7] != b'\x01':
            raise ValueError('Команда отклонена')

    def tap(self, key, held=False):
        try:
            self.rc(0xb01, key, 1)
            if held:
                self.rc(0xb01, key, 3)
        finally:
            self.rc(0xb01, key, 2 if held else 0)

    def page(self, address):
        p = self.query(0x51b, struct.pack('<HH',address,16)+SESSION)
        if len(p) < 24 or p[4:7] != struct.pack('<HB',address,16):
            raise ValueError('Неверный ответ EEPROM')
        return bytearray(p[8:24])

    def settings(self):
        a,b = self.page(0xe30), self.page(0xf20)
        call = a[3:9].split(b'\0')[0].decode('ascii','ignore')
        if a[0]==255 or not call.isalnum():
            return dict(aprs=False,callsign='N0CALL',ssid=0,interval=10,lat=0,lon=0)
        return dict(aprs=a[0]==1,callsign=call,ssid=a[2]&15,interval=a[1],
                    lat=struct.unpack_from('<i',a,10)[0]/1e6,
                    lon=struct.unpack_from('<i',b)[0]/1e6)

    def save_settings(self,c):
        a,b = self.page(0xe30), self.page(0xf20)
        if a[0]==1 or self.state()['mode']=='TX':
            raise ValueError('Перед записью выключите APRS и передачу')
        original = {0xe30:a[:],0xf20:b[:]}
        a[:3] = bytes([0,c['interval'],c['ssid']])
        a[3:10] = c['callsign'].encode('ascii').ljust(7,b'\0')
        struct.pack_into('<i',a,10,round(c['lat']*1e6))
        struct.pack_into('<i',b,0,round(c['lon']*1e6))
        def write(addr,data):
            self.ask(0x51d,struct.pack('<HH',addr,16)+SESSION+data,timeout=2)
            if self.page(addr)!=data:
                raise ValueError('Ошибка проверки EEPROM')
        changed = []
        try:
            for addr,data in [(0xf20,b),(0xe30,a)]:
                if original[addr]!=data:
                    changed.append(addr)
                    write(addr,data)
        except (ValueError,OSError) as exc:
            try:
                for addr in reversed(changed):
                    write(addr,original[addr])
            except (ValueError,OSError):
                raise ValueError('Проверьте настройки APRS. Откат не подтверждён') from exc
            raise ValueError('Запись не удалась. Прежние настройки восстановлены') from exc
        if changed:
            os.write(self.fd,frame(0x5dd))
        return bool(changed)

    def state(self):
        p = self.query(0xb02, reply=0xb82)
        if len(p) < 26:
            raise ConnectionError()
        return dict(mode='TX' if p[7] else 'RX', view=p[5], channel=p[19],
                    frequency_mhz=int.from_bytes(p[8:12], 'little')/100000,
                    modulation_applied=dict(enumerate(MODULATIONS)).get(p[16]),
                    bandwidth=p[17], power=p[18], signal=int.from_bytes(p[22:24],'little'),
                    battery_v=int.from_bytes(p[24:26], 'little')/1000)

    def preset(self, cmd):
        state = self.state()
        if state['view'] or state['mode'] != 'RX':
            raise ValueError('Вернитесь на главный экран рации')
        if state['channel'] < 200:
            self.tap(3, True)
            time.sleep(.25)
            if self.state()['channel'] < 200:
                raise ValueError('Переключите рацию в VFO')
        freq = cmd['preset_mhz']
        for digit in f'{round(freq*1000):06d}':
            self.tap(int(digit))
            time.sleep(.045)
        time.sleep(.55)
        if abs(self.state()['frequency_mhz']-freq) > .000005:
            raise ValueError('Частота не совпала. Проверьте диапазон Amateur и шаг VFO')
        self.rc(0xb05, MODULATIONS.index(cmd['modulation']))


def protocol_for(firmware):
    if firmware.startswith('TA1JS'):
        return 'ta1js'
    if firmware.upper().replace('_','.').startswith(('EGZUMER0.32.21','QUANSHENGDOCK','DOCK')):
        return 'dock'
    return None


def run(u):
    firmware = u.query(0x514, SESSION)[4:].split(b'\0')[0].decode('ascii')
    if os.getenv('RADIO_PROTOCOL') == 'auto':
        protocol = protocol_for(firmware)
        if protocol == 'dock':
            os.close(u.fd)
            return dock_bridge.main(sys.argv[1])
        if not protocol:
            emit(dict(online=False,transport_connected=True,firmware=firmware,unknown_protocol=True))
            return
    if not firmware.startswith('TA1JS'):
        raise ValueError(firmware)
    s = dict(online=True, transport_connected=True, firmware=firmware,
             preset_busy=False, channel_scan={'active':False})
    check = poll = last_frame = 0
    session = None
    keyed = False
    pending = bytearray()

    def release():
        nonlocal session, keyed
        if keyed:
            u.rc(0xb01, 16, 0)
        s.update(ptt_released=session, ptt_ready=None)
        session = None
        keyed = False

    try:
        while True:
            if session and clock() >= expires:
                release()
            if not session and clock() >= check:
                s.update(u.settings())
                check = clock()+8
            if clock() >= poll:
                s.update(u.state(), aprs_revision=u.revision, aprs_log_error=u.log_error, last_seen=int(time.time()))
                if s['aprs']:
                    s.update(screen_b64=None, lcd_stale=False)
                elif not session:
                    try:
                        lcd = u.ask(0xa03, reply=0xa03, timeout=.65)
                        last_frame = clock()
                        s['lcd_stale'] = False
                        s['screen_b64'] = base64.b64encode(lcd).decode()
                    except TimeoutError:
                        check = 0
                        s['lcd_stale'] = clock()-last_frame > 3
                        if not last_frame:
                            s['screen_b64'] = None
                emit(s)
                poll = clock()+(.8 if s['aprs'] or session else .5)
            ready = select.select([0,u.fd],[],[],.08)[0]
            if u.fd in ready:
                u.read()
            if 0 in ready:
                data = os.read(0,8192)
                if not data:
                    return
                pending.extend(data)
            while b'\n' in pending:
                line, _, pending = pending.partition(b'\n')
                c = json.loads(line)
                action = c.get('ptt')
                if action:
                    if action == 'prepare' and not session:
                        if s['aprs'] or s['mode']=='TX' or s['modulation_applied']!='FM':
                            s['ptt_failed'] = c['id']
                        else:
                            session = s['ptt_ready'] = c['id']
                            expires = clock()+7
                    elif session == c['id']:
                        if action == 'stop':
                            release()
                        elif action in ('start','keepalive'):
                            expires = clock()+1.5
                            if action == 'start' and not keyed:
                                keyed = True
                                u.rc(0xb01,16,1)
                    elif action == 'stop':
                        s['ptt_released'] = c['id']
                    emit(s)
                    continue
                if session:
                    continue
                s['notice'] = ''
                try:
                    if 'aprs' in c:
                        act = c['aprs']
                        if act == 'settings':
                            if u.save_settings(c):
                                s.update(online=False,notice='Настройки проверены. Перезапуск рации…')
                                emit(s)
                                return
                            s['notice'] = 'Настройки не изменились'
                        elif act in ('on','off'):
                            u.ask(0x706, bytes([act=='on']))
                            check = 0
                        else:
                            if act == 'message':
                                body = c['to'].encode().ljust(10,b'\0') + c['text'].encode().ljust(30,b'\0')
                                u.ask(0x700,body,timeout=4)
                            else:
                                u.ask(0x702,timeout=4)
                            s['notice'] = 'Радиостанция подтвердила команду APRS. Передача в эфир не подтверждена.'
                    elif 'key' in c:
                        u.tap(KEYS[c['key']], c['key']=='BAND' or c.get('held',False))
                        s['current_preset_id'] = None
                    elif 'preset_mhz' in c:
                        s.update(preset_busy=True, current_preset_id=None)
                        emit(s)
                        u.preset(c)
                        s['current_preset_id'] = c['preset_id']
                    elif 'modulation' in c:
                        u.rc(0xb05, MODULATIONS.index(c['modulation']))
                    elif 'bandwidth' in c:
                        u.rc(0xb04,c['bandwidth'])
                except TimeoutError:
                    s['notice'] = 'Нет ответа от рации. Проверьте состояние перед повтором.'
                except ValueError as exc:
                    s['notice'] = str(exc)
                finally:
                    s['preset_busy'] = False
                poll = 0
    finally:
        if keyed:
            release()


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    ports = usb_serial_ports() if sys.argv[1]=='auto' else [sys.argv[1]]
    if len(ports)==1:
        try:
            run(UART(serial_open(ports[0]),os.getenv('STATE_DIRECTORY','/var/lib/sdr-audio')))
        except (OSError,ValueError) as exc:
            print('UART:',exc,file=sys.stderr)
    else:
        emit(dict(online=False,transport_connected=False,multiple_serial_ports=len(ports)>1))
