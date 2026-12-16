import unittest
from unittest.mock import Mock, patch
from dock_bridge import frame
from ta1js_bridge import UART


class ProtocolTest(unittest.TestCase):
    def test_fragmented_stream(self):
        radio = UART(None)
        lcd = b'APRS:fake\r\n'.ljust(1024, b'\xab')
        stream = (b'APRS:TEST>APRS:hello\r\n' + frame(0x707,b'\x01')
                  + b'\xab\xed' + lcd + b'APRS:another\r\n')
        replies = []
        for byte in stream:
            radio.buf.append(byte)
            replies.extend(radio.parse())
        self.assertEqual([x[0] for x in replies], [0x707,0xa03])
        self.assertEqual(replies[1][1], lcd)
        self.assertEqual([x[20:] for x in radio.log], ['TEST>APRS:hello','another'])

    def test_keys(self):
        radio = UART(None)
        radio.rc = Mock()
        radio.tap(3,True)
        self.assertEqual([c.args[2] for c in radio.rc.call_args_list],[1,3,2])

    @patch('ta1js_bridge.time.sleep')
    def test_preset(self, sleep):
        radio = UART(None)
        radio.state = Mock(return_value=dict(channel=201,view=0,mode='RX',frequency_mhz=145.5))
        radio.tap = Mock()
        radio.rc = Mock()
        radio.preset(dict(preset_mhz=145.5, modulation='FM'))
        self.assertEqual([c.args[0] for c in radio.tap.call_args_list],[1,4,5,5,0,0])
        radio.rc.assert_called_once_with(0xb05,0)
        with self.assertRaises(ValueError):
            radio.preset(dict(preset_mhz=145.505, modulation='AM'))

    def test_partial_loss(self):
        radio = UART(None)
        radio.ask = Mock(side_effect=[TimeoutError(), b'OK'])
        self.assertEqual(radio.query(0xb02), b'OK')
        radio.ask = Mock(side_effect=TimeoutError())
        with self.assertRaises(TimeoutError):
            radio.rc(0xb01,10,1)
        self.assertEqual(radio.ask.call_count,1)

    def test_driver_choice(self):
        from ta1js_bridge import protocol_for
        self.assertEqual(protocol_for('TA1JS v1.3'), 'ta1js')
        for tag in ('EGZUMER0_32_21y','EGZUMER0.32.21q','QuanshengDock'):
            self.assertEqual(protocol_for(tag), 'dock')
        for tag in ('', 'EGZUMER', 'stock'):
            self.assertIsNone(protocol_for(tag))

    @patch('ta1js_bridge.os.write')
    def test_settings(self, send):
        radio = UART(None)
        pages = {0xe30:bytearray(16),0xf20:bytearray(range(16))}
        radio.state = Mock(return_value={'mode':'RX'})
        radio.page = lambda addr: pages[addr][:]
        def write(cmd,data,timeout):
            self.assertEqual(cmd,0x51d)
            pages[int.from_bytes(data[:2],'little')] = bytearray(data[8:])
        radio.ask = write
        fields = dict(callsign='TEST1',ssid=3,interval=0,lat=-32.001234,lon=111.005678)
        self.assertTrue(radio.save_settings(fields))
        self.assertEqual(radio.settings(), dict(aprs=False,**fields))
        self.assertEqual(pages[0xf20][4:],bytearray(range(4,16)))
        self.assertFalse(radio.save_settings(fields))
        send.assert_called_once_with(None,frame(0x5dd))
        pages[0xe30][0]=1
        with self.assertRaises(ValueError):
            radio.save_settings(fields)

    def test_persistent_packets(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            radio = UART(None,directory)
            radio.packet('TEST>APRS:hello')
            radio.packet('TEST>APRS:hello')
            self.assertEqual(UART(None,directory).log,radio.log)
            self.assertEqual(len(radio.log),2)
