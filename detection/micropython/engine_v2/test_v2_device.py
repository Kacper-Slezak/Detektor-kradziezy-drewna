"""Parity: MicroPython-style tg_v2_device vs numpy features.py on simulated sessions.

    cd detection/micropython/engine_v2 && python -m unittest test_v2_device
"""
import unittest

import numpy as np

import features
import tg_v2_device as dev


def _session(seed, kind):
    rng = np.random.default_rng(seed)
    n = 10 * 4000
    t = np.arange(n) / 4000.0
    if kind == 'engine':
        f0 = 31.0 + 0.5 * np.sin(2 * np.pi * 0.1 * t)
        ph = 2 * np.pi * np.cumsum(f0) / 4000.0
        x = sum(np.cos(h * ph) / h for h in range(1, 25)) + 0.3 * rng.normal(0, 1, n)
    elif kind == 'hum':
        x = sum(np.sin(2 * np.pi * 50.0 * h * t) / h for h in range(1, 30)) + 0.05 * rng.normal(0, 1, n)
    else:
        x = np.cumsum(rng.normal(0, 1, n))
        x -= np.convolve(x, np.ones(200) / 200, 'same')
    x = x / x.std() * 150 + 2048
    return np.clip(np.round(x), 0, 4095).astype(np.int32)


def _blocks(codes):
    return [bytearray(codes[i * 4000:(i + 1) * 4000].astype('<u2').tobytes())
            for i in range(len(codes) // 4000)]


class ParityTest(unittest.TestCase):
    def check(self, codes):
        ref = features.session_features(codes)
        st = dev.V2State()
        for b in _blocks(codes):
            st.add_block(b)
        got = np.array(st.session_vector())
        self.assertEqual(got.shape, ref.shape)
        err = np.abs(got - ref) / (np.abs(ref) + 1.0)
        bad = [(features.NAMES[i], ref[i], got[i]) for i in np.where(err > 1e-4)[0]]
        self.assertFalse(bad, bad)

    def test_engine(self):
        self.check(_session(1, 'engine'))

    def test_noise(self):
        self.check(_session(2, 'noise'))

    def test_hum(self):
        self.check(_session(8, 'hum'))
        h = features.session_features(_session(8, 'hum'))[features.NAMES.index('hum50')]
        e = features.session_features(_session(1, 'engine'))[features.NAMES.index('hum50')]
        self.assertGreater(h, 0.4)
        self.assertLess(e, 0.3)

    def test_gain_invariance(self):
        c = _session(3, 'engine')
        a = features.session_features(c)
        c2 = np.clip(np.round((c - 2048) * 0.25 + 2048), 0, 4095).astype(np.int32)
        b = features.session_features(c2)
        i = [features.NAMES.index(n) for n in ('tb_lo', 'harm_mu', 'lowhi_mu', 'cos_bands')]
        np.testing.assert_allclose(a[i], b[i], atol=0.05)


if __name__ == '__main__':
    unittest.main()


class FirmwareTest(unittest.TestCase):
    """deploy/v2/main.py end to end (mocked Pycom) vs the numpy features + int8 model."""

    @classmethod
    def setUpClass(cls):
        import json
        from pathlib import Path
        import firmware_runner
        here = Path(__file__).resolve().parent
        cls.mod = firmware_runner.load_main(here.parent / 'deploy' / 'v2' / 'main.py')
        cls.run_fw = staticmethod(firmware_runner.run_session)
        cls.model = json.loads((here / 'model_v2.json').read_text())

    def numpy_logit(self, codes):
        mm = self.model['models'][0]
        H = len(mm['B1'])
        W1 = np.array(mm['W1']).reshape(H, -1) * mm['S1']
        W2 = np.array(mm['W2']) * mm['S2']
        v = features.session_features(codes)
        z = np.clip((v - np.array(mm['MU'])) / np.array(mm['SD']), -6, 6)
        return float(np.maximum(0, W1 @ z + np.array(mm['B1'])) @ W2 + mm['B2'])

    def test_logit_parity(self):
        for seed, kind in ((4, 'engine'), (5, 'noise')):
            c = _session(seed, kind)
            self.run_fw(self.mod, c)
            self.assertAlmostEqual(self.mod.V2_OSTATNI[0], self.numpy_logit(c), delta=1e-2)

    def test_bench_runs(self):
        self.mod.v2_bench(3)

    def test_engine_scores_above_noise(self):
        self.run_fw(self.mod, _session(6, 'engine'))
        e = self.mod.V2_OSTATNI[0]
        self.run_fw(self.mod, _session(7, 'noise'))
        n = self.mod.V2_OSTATNI[0]
        self.assertGreater(e, n)


class StateMachineTest(unittest.TestCase):
    """Wake logic of deploy/v2/main.py: suspicious -> 2 min timer sleep -> confirm -> alarm."""

    def setUp(self):
        import types
        from pathlib import Path
        import firmware_runner
        here = Path(__file__).resolve().parent
        self.m = firmware_runner.load_main(here.parent / 'deploy' / 'v2' / 'main.py', 'fw_sm')
        self.nvs = {}
        self.log = []
        m = self.m
        m.pycom = types.SimpleNamespace(nvs_get=lambda k: self.nvs.get(k),
                                        nvs_set=lambda k, v: self.nvs.__setitem__(k, v))
        m.idz_spac_na_sztywno = lambda ms: self.log.append(('timer', ms))
        m.idz_spac_na_czujniki = lambda: self.log.append(('gpio',))
        m._v2_alarm = lambda conf, vib: self.log.append(('alarm', conf, vib))
        m.polacz_wifi = lambda: None
        m.wyslij_payload = lambda r: self.log.append(('tx', r[0] & 0x0F))

    def wake(self, reason, logit):
        m = self.m
        m.machine.wake_reason = lambda: (reason, ['P19'] if reason == m.machine.PIN_WAKE else None)

        def fake(mic, vib, prog=None):
            m.V2_OSTATNI[0] = logit
            m.V2_OSTATNI[1] = logit >= m.V2_T_SUSP
            hi = m.V2_T_HIGH if prog is None else prog
            c = logit >= hi
            return c, int(c), 80
        m.analizuj_sygnaly = fake
        m.main()

    def test_direct_alarm(self):
        self.wake(self.m.machine.PIN_WAKE, self.m.V2_T_HIGH + 1)
        self.assertEqual(self.log[0][0], 'alarm')

    def test_confirmed_alarm(self):
        m = self.m
        self.wake(m.machine.PIN_WAKE, m.V2_T_SUSP + 0.1)
        self.assertEqual(self.log, [('timer', m.V2_CONFIRM_SLEEP_MS)])
        self.assertTrue(self.nvs[m.V2_NVS_KEY])
        self.wake(m.machine.RTC_WAKE, m.V2_T_SUSP + 0.1)
        self.assertEqual(self.log[1][0], 'alarm')
        self.assertEqual(self.nvs[m.V2_NVS_KEY], 0)

    def test_not_confirmed(self):
        m = self.m
        self.wake(m.machine.PIN_WAKE, m.V2_T_SUSP + 0.1)
        self.wake(m.machine.RTC_WAKE, m.V2_T_SUSP - 1.0)
        self.assertEqual(self.log[1], ('gpio',))
        self.assertNotIn('alarm', [e[0] for e in self.log])

    def test_quiet_session_goes_back_to_gpio_sleep(self):
        self.wake(self.m.machine.PIN_WAKE, -5.0)
        self.assertEqual(self.log, [('gpio',)])

    def test_heartbeat_unchanged(self):
        self.wake(self.m.machine.RTC_WAKE, 0.0)
        self.assertEqual(self.log[0], ('tx', 2))


class DemoFirmwareTest(FirmwareTest):
    """deploy/v2_pokaz/main.py: demo model + background calibration at power-on."""

    @classmethod
    def setUpClass(cls):
        import json
        from pathlib import Path
        import firmware_runner
        here = Path(__file__).resolve().parent
        cls.mod = firmware_runner.load_main(here.parent / 'deploy' / 'v2_pokaz' / 'main.py', 'fw_pokaz')
        cls.run_fw = staticmethod(firmware_runner.run_session)
        cls.model = json.loads((here / 'model_pokaz.json').read_text())

    def setUp(self):
        import types
        self.nvs = {}
        self.mod.pycom = types.SimpleNamespace(nvs_get=lambda k: self.nvs.get(k),
                                               nvs_set=lambda k, v: self.nvs.__setitem__(k, v))

    def test_demo_flag(self):
        self.assertTrue(self.mod.V2_TRYB_POKAZ)
        self.assertEqual(self.mod.V2_CONFIRM_SLEEP_MS, 15000)

    def test_thresholds_follow_background(self):
        m = self.mod
        self.assertEqual(m._v2_progi(), (m.V2_T_SUSP, m.V2_T_HIGH))      # not calibrated
        self.nvs[m.V2_NVS_TLO] = 100000 + 150                            # background logit 1.5
        ts, th = m._v2_progi()
        self.assertAlmostEqual(ts, max(m.V2_T_SUSP, 1.5 + m.V2_MARGINES_SUSP))
        self.assertAlmostEqual(th, max(m.V2_T_HIGH, 1.5 + m.V2_MARGINES_HIGH))

    def test_loud_background_blocks_suspicion(self):
        m = self.mod
        c = _session(6, 'engine')
        self.run_fw(m, c)
        lg = m.V2_OSTATNI[0]
        self.nvs[m.V2_NVS_TLO] = 100000 + int(round((lg - 1.0) * 100))  # background just below
        self.run_fw(m, c)
        self.assertFalse(m.V2_OSTATNI[1])

    def test_boot_calibrates(self):
        m = self.mod
        m.machine.wake_reason = lambda: (-1, None)
        m.idz_spac_na_czujniki = lambda: None
        m.polacz_wifi = lambda: None
        m.wyslij_payload = lambda r: None
        real = m.analizuj_sygnaly

        def fake(mic, vib, prog=None):
            m.V2_OSTATNI[0] = -0.7
            return False, 0, 30
        m.analizuj_sygnaly = fake
        try:
            m.main()
        finally:
            m.analizuj_sygnaly = real
        self.assertEqual(self.nvs[m.V2_NVS_TLO], 100000 - 70)


def load_esp32_main(path, name='fw_esp32'):
    """Load a generic-ESP32 main.py (firmware/main4.py style) with mocked machine/esp32/network."""
    import importlib.util
    import sys
    import time as _time
    import types

    class Pin:
        IN, OUT = 0, 1

        def __init__(self, *a, **k):
            self.v = 0

        def value(self, *a):
            return self.v

    class I2S:
        RX, STEREO = 0, 3

        def __init__(self, *a, **k):
            pass

        def readinto(self, view):                         # silent microphone: zeros
            view[:] = bytes(len(view))
            return len(view)

        def deinit(self):
            pass

    class NVS:
        def __init__(self, ns):
            self.d = {}

        def get_i32(self, k):
            if k not in self.d:
                raise OSError(k)
            return self.d[k]

        def set_i32(self, k, v):
            self.d[k] = v

        def commit(self):
            pass

    machine = types.ModuleType('machine')
    machine.freq = lambda *a: 160000000
    machine.Pin, machine.I2S, machine.ADC = Pin, I2S, object
    esp32 = types.ModuleType('esp32')
    esp32.NVS = NVS
    network = types.ModuleType('network')
    network.WLAN, network.STA_IF = object, 0
    for nm, fn in (('ticks_ms', lambda: int(_time.monotonic() * 1000)),
                   ('ticks_us', lambda: int(_time.monotonic() * 1e6)),
                   ('ticks_diff', lambda a, b: a - b), ('ticks_add', lambda a, b: a + b),
                   ('sleep_ms', lambda ms: None)):
        if not hasattr(_time, nm):
            setattr(_time, nm, fn)
    sys.modules.update(machine=machine, esp32=esp32, network=network)
    import gc
    if not hasattr(gc, 'mem_free'):
        gc.mem_free = lambda: -1
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Esp32DemoFirmwareTest(FirmwareTest):
    """deploy/v2_pokaz_esp32/main.py: main4.py transport (Wi-Fi, V3, AES) + demo detector."""

    @classmethod
    def setUpClass(cls):
        import json
        from pathlib import Path
        import firmware_runner
        here = Path(__file__).resolve().parent
        cls.path = here.parent / 'deploy' / 'v2_pokaz_esp32' / 'main.py'
        cls.mod = load_esp32_main(cls.path)
        cls.run_fw = staticmethod(firmware_runner.run_session)
        cls.model = json.loads((here / 'model_pokaz2.json').read_text())

    def setUp(self):
        m = self.mod
        m.V2_TLO[0] = None
        m.CZUJNIK_DRGAN = False

    def test_i2s_to_12bit_codes(self):
        m = self.mod
        rng = np.random.default_rng(3)
        s16 = rng.integers(-40000, 40000, 16000).clip(-32768, 32767)     # (16000,) 1 s at 16 kHz
        frames = np.zeros((16000, 4), dtype='<i2')                       # (L32, R32) as int16 halves
        frames[:, 1] = s16                                               # left channel, upper 16 bits
        raw = bytes(35 * 1024) + frames.tobytes()                       # warm-up reads come first

        class FakeI2S:
            RX, STEREO = 0, 3

            def __init__(self, *a, **k):
                self.pos = 0

            def readinto(self, view):
                n = min(len(view), len(raw) - self.pos)
                view[:n] = raw[self.pos:self.pos + n]
                self.pos += n
                return n

            def deinit(self):
                pass
        real, m.I2S = m.I2S, FakeI2S
        try:
            blk = bytes(next(m._nagraj_i2s(1, 4000)))
        finally:
            m.I2S = real
        got = np.frombuffer(blk, '<u2')                                  # (4000,)
        want = np.clip((s16[::4] >> m.I2S_PRZESUNIECIE) + 2048, 0, 4095)
        np.testing.assert_array_equal(got, want)

    def _mic_test_output(self, left, right):
        """Run _test_mikrofonu on a fake I2S with the given upper-16-bit samples per channel."""
        import contextlib
        import io
        m = self.mod
        frames = np.zeros((2048, 4), dtype='<i2')                       # (frames, L lo/hi, R lo/hi)
        frames[:, 1], frames[:, 3] = left, right
        raw = frames.tobytes()

        class FakeI2S:
            RX, STEREO = 0, 3

            def __init__(self, *a, **k):
                self.pos = 0

            def readinto(self, view):
                n = len(view)
                for i in range(n):
                    view[i] = raw[(self.pos + i) % len(raw)]
                self.pos += n
                return n

            def deinit(self):
                pass
        real, m.I2S = m.I2S, FakeI2S
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                m._test_mikrofonu(czas_ms=40)
        finally:
            m.I2S = real
        return out.getvalue()

    def test_mic_selftest(self):
        noise = np.random.default_rng(1).integers(-800, 800, 2048)
        self.assertIn('no data on both channels', self._mic_test_output(0, 0))
        self.assertIn('set I2S_CHANNEL = 1', self._mic_test_output(0, noise))
        ok = self._mic_test_output(noise, 0)
        self.assertIn('[TEST MIC] OK', ok)
        self.assertIn('PROG_DZWIEKU', ok)

    def _trigger_pos(self, s16):
        """Run the waiting loop on upper-16-bit samples; seconds of audio read at TRIGGER, None if none."""
        import contextlib
        import io
        m = self.mod
        frames = np.zeros((len(s16), 4), dtype='<i2')                   # (frames, L lo/hi, R lo/hi)
        frames[:, 1] = s16
        raw = frames.tobytes()
        seen = {}

        class End(Exception):
            pass

        class FakeI2S:
            RX, STEREO = 0, 3

            def __init__(self, *a, **k):
                self.pos = 0
                seen['f'] = self

            def readinto(self, view):
                n = len(view)
                if self.pos + n > len(raw):
                    raise End()
                view[:] = raw[self.pos:self.pos + n]
                self.pos += n
                return n

            def deinit(self):
                pass
        saved = (m.I2S, m.OKNO_POTWIERDZENIA_MS)
        m.I2S, m.OKNO_POTWIERDZENIA_MS = FakeI2S, 0       # PC reads faster than real time
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                m._poczekaj_na_czujniki_lub_heartbeat(m.time.ticks_ms(), 0)
            return seen['f'].pos / 8 / 16000
        except End:
            return None
        finally:
            m.I2S, m.OKNO_POTWIERDZENIA_MS = saved

    def test_trigger_needs_sustained_sound(self):
        rng = np.random.default_rng(5)
        quiet = rng.integers(-100, 100, 16000 * 2)                       # (32000,) 2 s quiet room
        click = quiet.copy()
        click[16000:16100] = 20000                                       # one ~6 ms click at 1 s
        loud = quiet.copy()
        loud[16000:] = rng.integers(-5000, 5000, 16000)                  # sustained sound from 1 s
        self.assertIsNone(self._trigger_pos(quiet))
        self.assertIsNone(self._trigger_pos(click))
        pos = self._trigger_pos(loud)
        self.assertIsNotNone(pos)
        self.assertLess(pos, 1.0 + 0.2)                                  # within 0.2 s of the onset

    def test_mostly_quiet_session_never_alarms(self):
        """Board log 2026-12-10: one loud block (singing) then quiet -> logit +0.32 -> false alarm."""
        import contextlib
        import io
        m = self.mod
        rng = np.random.default_rng(9)
        rms = (87, 3, 3, 2, 3, 7, 21, 8, 40, 12)                         # per-block RMS from the log
        blocks = [bytearray(np.clip(2048 + rng.normal(0, r, 4000), 0, 4095).astype('<u2').tobytes()) for r in rms]
        used = []

        def rec(*a, **k):
            for b in blocks:
                used.append(1)
                yield b
        saved = m.nagraj_audio
        m.nagraj_audio = rec
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                alarm, _, conf = m.analizuj_sygnaly(True, False)
        finally:
            m.nagraj_audio = saved
        self.assertFalse(alarm)
        self.assertFalse(m.V2_OSTATNI[1])                                # no second session either
        self.assertEqual(len(used), 5)                                   # aborted after 4 quiet blocks

    def test_vibration_optional(self):
        m = self.mod
        self.assertIsNone(m.adc_vib)                     # sensor disabled: ADC never opened
        self.assertEqual(m._kalibruj_baze_adc(), 0)

    def test_decision(self):
        m = self.mod
        saved = (m.V2_T_SUSP, m.V2_T_HIGH)
        m.V2_T_SUSP, m.V2_T_HIGH = -1.0, 2.0              # decision logic, not the demo config
        self.addCleanup(lambda: setattr(m, 'V2_T_SUSP', saved[0]) or setattr(m, 'V2_T_HIGH', saved[1]))
        ts, th = m._v2_progi()
        lo, mid, hi = ts - 1.0, (ts + th) / 2, th + 0.5
        self.assertFalse(m.v2_decyzja(lo, True, True)[0])     # vibration alone never alarms
        self.assertFalse(m.v2_decyzja(mid, False, False)[0])  # one suspicious session: wait
        self.assertTrue(m.v2_decyzja(mid, False, True)[0])    # two in a row: alarm on sound alone
        self.assertTrue(m.v2_decyzja(mid, True, False)[0])    # vibration confirms at once
        self.assertTrue(m.v2_decyzja(hi, False, False)[0])
        self.assertGreater(m.v2_decyzja(mid, True, False)[2], m.v2_decyzja(mid, False, True)[2])

    def test_end_to_end_alarm_frame(self):
        """Sound trigger -> suspicious session -> second session confirms -> ALARM frame the backend decodes."""
        import importlib.util
        from pathlib import Path
        dec_path = Path(__file__).resolve().parents[3] / 'backend' / 'app' / 'protocol' / 'decoder.py'
        spec = importlib.util.spec_from_file_location('be_decoder', str(dec_path))
        dec = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dec)
        m = self.mod
        import firmware_runner
        sessions = [_session(6, 'engine'), _session(6, 'engine')]
        sent = []
        trig = [0]

        def fake_wait(hb, base):
            trig[0] += 1
            if trig[0] > 1:
                raise KeyboardInterrupt                   # stop the endless loop
            return "TRIGGER", hb, (False, True, 0, 9000)

        def fake_rec(*a, **k):
            for b in firmware_runner.adc_blocks(sessions.pop(0)):
                yield b
        saved = (m.nagraj_audio, m.wyslij_bezpiecznie, m._poczekaj_na_czujniki_lub_heartbeat,
                 m.V2_T_HIGH, m.V2_T_SUSP)
        m.V2_T_HIGH, m.V2_T_SUSP = self.model['T_HIGH'], self.model['T_SUSP']   # model thresholds
        m.nagraj_audio = fake_rec
        m.wyslij_bezpiecznie = lambda ramka, info=None: sent.append((bytes(ramka), info)) or True
        m._poczekaj_na_czujniki_lub_heartbeat = fake_wait
        try:
            with self.assertRaises(KeyboardInterrupt):
                m.main()
        finally:
            (m.nagraj_audio, m.wyslij_bezpiecznie, m._poczekaj_na_czujniki_lub_heartbeat,
             m.V2_T_HIGH, m.V2_T_SUSP) = saved
        self.assertLessEqual(len(sessions), 1)            # alarm after one or two sessions
        frames = [dec.decode(r) for r, _ in sent]
        kinds = [f.header.msg_type.name for f in frames]
        self.assertEqual(kinds[0], 'BOOT')
        self.assertIn('ALARM', kinds)
        a = frames[kinds.index('ALARM')]
        self.assertEqual(a.header.version, 3)
        self.assertEqual(a.sources, ['microphone'])                  # no vibration sensor
        self.assertGreater(a.confidence, 50)
        self.assertEqual(len(m.przygotuj_payload_bytes(sent[kinds.index('ALARM')][0])), 16)  # AES block
