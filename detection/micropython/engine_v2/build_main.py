"""Build deploy/v2/main.py: Kiryl's standalone burst firmware with the v2 detector.

Takes deploy/burst/main.py (Wi-Fi, frames, sleep, ADC capture stay unchanged), replaces
`analizuj_sygnaly` with the v2 detector (tg_v2_device.py inlined + model_v2.json), and
replaces `main()` with a version that confirms a suspicious session with a second one
after a short timer sleep.

    python build_main.py              -> deploy/v2/main.py        (field, model_v2.json)
    TG_VARIANT=pokaz python build_main.py -> deploy/v2_pokaz/main.py (loudspeaker demo, model_pokaz.json)
    TG_VARIANT=pokaz_esp32 python build_main.py -> deploy/v2_pokaz_esp32/main.py
        (demo on a generic ESP32: Wi-Fi, protocol V3 and AES from firmware/main4.py, INMP441 I2S
         or analog microphone, continuous listening, vibration sensor optional)
"""

import json
import os
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / 'deploy' / 'burst' / 'main.py'
SRC_ESP32 = HERE.parents[2] / 'firmware' / 'main4.py'
VARIANT = os.environ.get('TG_VARIANT', '')
POKAZ = VARIANT == 'pokaz'
OUT = HERE.parent / 'deploy' / {'pokaz': 'v2_pokaz', 'pokaz_esp32': 'v2_pokaz_esp32'}.get(VARIANT, 'v2') / 'main.py'
MODEL = HERE / ('model_pokaz.json' if VARIANT in ('pokaz', 'pokaz_esp32') else 'model_v2.json')

ANALYSE = '''

V2_T_HIGH = {t_high!r}
V2_T_SUSP = {t_susp!r}
V2_TRYB_POKAZ = False          # True for the corridor demo: short confirm and lock-out
V2_CONFIRM_SLEEP_MS = 15000 if V2_TRYB_POKAZ else 120000   # 2nd look: machine still there?
V2_PO_ALARMIE_MS = 60000 if V2_TRYB_POKAZ else CZAS_SNU_SZTYWNEGO_MS
V2_NVS_KEY = "v2_conf"
V2_MODELS = {models}
V2_OSTATNI = [0.0, False]       # last session: mean logit, suspicious
V2_NVS_TLO = "v2_tlo"           # demo: logit of the corridor background, recorded at power-on
V2_MARGINES_SUSP = 1.5          # demo: suspicious only this far above the background
V2_MARGINES_HIGH = 2.5


def _v2_progi():
    """(T_SUSP, T_HIGH); in demo mode raised above the calibrated background."""
    if not V2_TRYB_POKAZ:
        return V2_T_SUSP, V2_T_HIGH
    try:
        v = pycom.nvs_get(V2_NVS_TLO)
    except Exception:
        v = None
    if not v:
        return V2_T_SUSP, V2_T_HIGH
    tlo = (v - 100000) / 100.0
    return max(V2_T_SUSP, tlo + V2_MARGINES_SUSP), max(V2_T_HIGH, tlo + V2_MARGINES_HIGH)


def _v2_sig(x):
    x = -30.0 if x < -30.0 else (30.0 if x > 30.0 else x)
    return 1.0 / (1.0 + math.exp(-x))


def analizuj_sygnaly(mic_aktywny, vib_aktywny, prog=None):
    """Record one session (nagraj_audio) and score it.
    Returns (czy_alarm, event_type, confidence); V2_OSTATNI holds the logit and whether
    the session is suspicious enough to be confirmed by a second one."""
    st = V2State()
    n = 0
    for blk in nagraj_audio():
        if len(blk) != 8000:
            raise ValueError("blk")
        st.add_block(blk)
        n += 1
    if n < 2:
        raise RuntimeError("No audio")
    vec = st.session_vector()
    st = None
    gc.collect()
    lg = 0.0
    for m in V2_MODELS:
        lg += score(vec, m)
    lg /= len(V2_MODELS)
    ts, th = _v2_progi()
    susp = lg >= ts
    V2_OSTATNI[0] = lg
    V2_OSTATNI[1] = susp
    hi = th if prog is None else prog
    czy = lg >= hi or (vib_aktywny and susp)
    conf = int(round(100.0 * _v2_sig(lg)))
    if vib_aktywny and czy:
        conf += 10
    conf = max(0, min(100, conf))
    return czy, (1 if czy else 0), conf


def v2_bench(n_blokow=10):
    """REPL: import main; main.v2_bench()  -> ms per 1 s block and free heap, no Wi-Fi."""
    gc.collect()
    print("V2_HEAP_START", gc.mem_free() if hasattr(gc, "mem_free") else -1)
    st = V2State()
    blk = bytearray(8000)
    x = 12345
    for i in range(4000):
        x = (1103515245 * x + 12345) & 0x7FFFFFFF
        v = 2048 + int(300.0 * math.sin(2.0 * math.pi * 45.0 * i / 4000.0)) + (x % 61) - 30
        blk[2 * i] = v & 0xFF
        blk[2 * i + 1] = (v >> 8) & 0xFF
    gc.collect()
    print("V2_HEAP_STATE", gc.mem_free() if hasattr(gc, "mem_free") else -1)
    for b in range(n_blokow):
        t0 = time.ticks_ms()
        st.add_block(blk)
        print("V2_BLOCK_MS", b, time.ticks_diff(time.ticks_ms(), t0))
    t0 = time.ticks_ms()
    vec = st.session_vector()
    lg = 0.0
    for m in V2_MODELS:
        lg += score(vec, m)
    print("V2_SCORE_MS", time.ticks_diff(time.ticks_ms(), t0), "logit", lg / len(V2_MODELS))
    gc.collect()
    print("V2_HEAP_END", gc.mem_free() if hasattr(gc, "mem_free") else -1)

'''

MAIN = '''def _v2_nvs_get(k):
    try:
        v = pycom.nvs_get(k)
        return 0 if v is None else v
    except (ValueError, OSError):
        return 0


def _v2_nvs_set(k, v):
    try:
        pycom.nvs_set(k, v)
    except Exception:
        pass


def _v2_alarm(conf, vib):
    sb = 1 | (2 if vib else 0)
    gc.collect()
    try:
        polacz_wifi()
        wyslij_payload(przygotuj_ramke_alarm(1, conf, 100, sb))
    except Exception as e:
        print("Alarm err:", e)


def main():
    wi = machine.wake_reason()
    pw = wi[0] if wi else -1
    if pw == machine.RTC_WAKE and _v2_nvs_get(V2_NVS_KEY):
        # second look at a suspicious session
        prev = _v2_nvs_get(V2_NVS_KEY)
        _v2_nvs_set(V2_NVS_KEY, 0)
        vib = (prev & 2) != 0 or (pin_vib is not None and pin_vib.value() == 1)
        print("Wake: RTC confirm")
        try:
            czy, et, conf = analizuj_sygnaly(True, vib, prog=_v2_progi()[0])
            print("Confirm result: alarm/conf/logit", czy, conf, V2_OSTATNI[0])
            if czy:
                _v2_alarm(conf, vib)
                idz_spac_na_sztywno(V2_PO_ALARMIE_MS)
                return
        except Exception as e:
            print("Det err:", e)
        idz_spac_na_czujniki()
    elif pw == machine.RTC_WAKE:
        print("Wake: RTC")
        gc.collect()
        try:
            polacz_wifi()
            wyslij_payload(przygotuj_ramke_heartbeat(100, 0, 0))
        except Exception as e:
            print("HB err:", e)
        idz_spac_na_czujniki()
    elif pw == machine.PIN_WAKE:
        print("Wake: GPIO", wi)
        pl = wi[1] if len(wi) > 1 and wi[1] else ()
        ids = [(p.id() if hasattr(p, "id") else str(p)) for p in pl]
        mic = (pin_mic is not None and pin_mic.value() == 1) or (PIN_MIKROFON_ID in ids)
        vib = (pin_vib is not None and pin_vib.value() == 1) or (PIN_DRGANIA_ID in ids)
        czy = False
        conf = 0
        try:
            print("Detection start: mic/vib", mic, vib)
            czy, et, conf = analizuj_sygnaly(mic, vib)
            print("Detection result: alarm/conf/logit/susp", czy, conf, V2_OSTATNI[0], V2_OSTATNI[1])
        except Exception as e:
            print("Det err:", e)
        gc.collect()
        if czy:
            _v2_alarm(conf, vib)
            idz_spac_na_sztywno(V2_PO_ALARMIE_MS)
        elif V2_OSTATNI[1]:
            _v2_nvs_set(V2_NVS_KEY, 1 | (2 if vib else 0))
            idz_spac_na_sztywno(V2_CONFIRM_SLEEP_MS)
        else:
            idz_spac_na_czujniki()
    else:
        print("Boot: wake reason", pw)
        _v2_nvs_set(V2_NVS_KEY, 0)
        if V2_TRYB_POKAZ:
            # demo: 10 s of the quiet corridor sets the background level (keep the speaker silent)
            _v2_nvs_set(V2_NVS_TLO, 0)
            try:
                analizuj_sygnaly(True, False)
                _v2_nvs_set(V2_NVS_TLO, int(round(V2_OSTATNI[0] * 100.0)) + 100000)
                print("Demo background logit", V2_OSTATNI[0], "thresholds", _v2_progi())
            except Exception as e:
                print("Calib err:", e)
        ramka = przygotuj_ramke_boot(_nvs_inc("boot_id", True), FIRMWARE_VER, 1, 100)
        gc.collect()
        try:
            polacz_wifi()
            wyslij_payload(ramka)
        except Exception as e:
            print("Boot err:", e)
        idz_spac_na_czujniki()


'''


ESP32_CONFIG = '''
# --- demo detector (v2, loudspeaker model) ---
MIKROFON = "I2S"          # "I2S": INMP441 (pins above); "ADC": analog microphone on PIN_MIC_ADC
PIN_MIC_ADC = 39          # analog output of the microphone (only for MIKROFON = "ADC")
I2S_PRZESUNIECIE = 4      # I2S: 16-bit sample >> this -> 12-bit code; lower = more gain
CZUJNIK_DRGAN = False     # True only with a vibration sensor on PIN_VIB_GPIO (GPIO 34-39 have
                          # no internal pull-down, an unconnected pin floats and reads random 1s)
KALIBRACJA_TLA = True     # first 10 s after power-on: quiet room, sets the background level
'''

ESP32_AUDIO = '''
pin_vib = Pin(PIN_VIB_GPIO, mode=Pin.IN) if CZUJNIK_DRGAN else None
V2_DRGANIA = [False]       # vibration seen during the current session
gc.collect()
_BUF_AUDIO = bytearray(ROZMIAR_BLOKU_PROBEK * 2)   # allocated once, early: 8000 B in one piece
_BUF_I2S = bytearray(128 * 8)


def _vib_teraz():
    return CZUJNIK_DRGAN and pin_vib is not None and pin_vib.value() == 1


def _nagraj_i2s(czas_s, blok_probek):
    chunk_frames = 128
    step = 8 * DECIMACJA
    if blok_probek % (chunk_frames // DECIMACJA):
        raise ValueError("Invalid audio block size")
    offset = I2S_CHANNEL * 4 + 2
    buf = _BUF_AUDIO
    chunk = _BUF_I2S
    view = memoryview(chunk)
    audio = I2S(0, sck=Pin(PIN_I2S_SCK), ws=Pin(PIN_I2S_WS),
                sd=Pin(PIN_I2S_SD), mode=I2S.RX, bits=32,
                format=I2S.STEREO, rate=CZESTOTLIWOSC_I2S_HZ, ibuf=8192)
    try:
        for block in range(czas_s):
            idx = 0
            while idx < len(buf):
                pos = 0
                while pos < len(chunk):
                    n = audio.readinto(view[pos:])
                    if not n or n % 8 or n > len(chunk) - pos:
                        raise OSError("Invalid I2S read")
                    pos += n
                for i in range(offset, len(chunk), step):
                    s = chunk[i] | (chunk[i + 1] << 8)
                    if s > 32767:
                        s -= 65536
                    c = (s >> I2S_PRZESUNIECIE) + 2048
                    c = 0 if c < 0 else (4095 if c > 4095 else c)
                    buf[idx] = c & 0xFF
                    buf[idx + 1] = c >> 8
                    idx += 2
            if _vib_teraz():
                V2_DRGANIA[0] = True
            yield buf
    finally:
        audio.deinit()


def _nagraj_adc(czas_s, blok_probek):
    adc = ADC(Pin(PIN_MIC_ADC))
    adc.atten(ADC.ATTN_11DB)
    try:
        adc.width(ADC.WIDTH_12BIT)
        rd = adc.read
    except Exception:
        rd = lambda: adc.read_u16() >> 4
    okres = 1000000 // (CZESTOTLIWOSC_I2S_HZ // DECIMACJA)
    buf = _BUF_AUDIO
    for _ in range(czas_s):
        tn = time.ticks_us()
        idx = 0
        for _ in range(blok_probek):
            v = rd()
            buf[idx] = v & 0xFF
            buf[idx + 1] = (v >> 8) & 0xFF
            idx += 2
            tn = time.ticks_add(tn, okres)
            while time.ticks_diff(tn, time.ticks_us()) > 0:
                pass
        if _vib_teraz():
            V2_DRGANIA[0] = True
        yield buf


def nagraj_audio(czas_s=CZAS_NAGRANIA_S, blok_probek=ROZMIAR_BLOKU_PROBEK):
    """10 blocks of 1 s at 4 kHz as little-endian 12-bit codes (0..4095), like the LoPy ADC."""
    gc.collect()
    V2_DRGANIA[0] = _vib_teraz()
    if MIKROFON == "ADC":
        return _nagraj_adc(czas_s, blok_probek)
    return _nagraj_i2s(czas_s, blok_probek)

'''

ESP32_ANALYSE_HEAD = '''

V2_T_HIGH = {t_high!r}
V2_T_SUSP = {t_susp!r}
V2_TRYB_POKAZ = True
V2_PO_ALARMIE_MS = 60000        # after an alarm: listen again only after this pause
V2_MODELS = {models}
V2_OSTATNI = [0.0, False]       # last session: mean logit, suspicious
V2_TLO = [None]                 # logit of the room background (calibrated at power-on)
V2_MARGINES_SUSP = 1.5          # suspicious only this far above the background
V2_MARGINES_HIGH = 2.5


def _v2_progi():
    """(T_SUSP, T_HIGH) raised above the calibrated background."""
    if V2_TLO[0] is None:
        return V2_T_SUSP, V2_T_HIGH
    t = V2_TLO[0]
    return max(V2_T_SUSP, t + V2_MARGINES_SUSP), max(V2_T_HIGH, t + V2_MARGINES_HIGH)


'''

ESP32_MAIN = '''

def v2_decyzja(lg, vib, poprzednia_podejrzana):
    """Alarm on sound alone (high logit, or two suspicious sessions in a row);
    vibration only adds evidence: suspicious sound + vibration -> alarm at once.
    Vibration without a suspicious sound never alarms.  Returns (alarm, suspicious, confidence)."""
    ts, th = _v2_progi()
    susp = lg >= ts
    alarm = lg >= th or (susp and (vib or poprzednia_podejrzana))
    conf = int(round(100.0 * _v2_sig(lg - th + 2.0)))
    if vib and susp:
        conf += 10
    return alarm, susp, max(0, min(100, conf))


def _v2_wyslij_alarm(conf, vib):
    try:
        ramka, info = ramka_alarm(odczytaj_boot_id(), 88, pewnosc=conf, czas_s=CZAS_NAGRANIA_S,
                                  energia=DOMYSLNA_ENERGIA, zrodla=1 | (2 if vib else 0), rodzaj=1)
        wyslij_bezpiecznie(ramka, info=info)
    except Exception as e:
        print("[ALARM] Error:", e)


def _v2_heartbeat_jesli_trzeba(ostatni_hb):
    now = time.ticks_ms()
    if time.ticks_diff(now, ostatni_hb) < OKRES_HEARTBEAT_MS:
        return ostatni_hb
    try:
        ramka, info = ramka_heartbeat(odczytaj_boot_id(), 88)
        wyslij_bezpiecznie(ramka, info=info)
    except Exception as e:
        print("[HEARTBEAT] Error:", e)
    return now


def main():
    print("[START] Demo detector v2, mic:", MIKROFON, "vibration sensor:", CZUJNIK_DRGAN)
    try:
        ramka, info = ramka_boot(boot_id=nastepny_boot_id(), bateria=88,
                                 firmware=FIRMWARE_VER, przyczyna=1)
        wyslij_bezpiecznie(ramka, info=info)
    except Exception as e:
        print("[BOOT] Error:", e)
    ostatni_hb = time.ticks_ms()
    if KALIBRACJA_TLA:
        print("[CALIB] 10 s of the quiet room, keep the speaker silent")
        try:
            analizuj_sygnaly(True, False)
            V2_TLO[0] = V2_OSTATNI[0]
            print("[CALIB] background logit", V2_TLO[0], "thresholds", _v2_progi())
        except Exception as e:
            print("[CALIB] Error:", e)
    poprzednia = False
    while True:
        ostatni_hb = _v2_heartbeat_jesli_trzeba(ostatni_hb)
        gc.collect()
        try:
            analizuj_sygnaly(True, False)
        except Exception as e:
            print("[DET] Error:", e)
            time.sleep_ms(1000)
            continue
        lg = V2_OSTATNI[0]
        vib = V2_DRGANIA[0]
        alarm, susp, conf = v2_decyzja(lg, vib, poprzednia)
        print("[DET] logit %.2f thresholds %s suspicious %s vibration %s -> %s"
              % (lg, _v2_progi(), susp, vib, "ALARM" if alarm else ("SUSPICIOUS" if susp else "background")))
        if alarm:
            _v2_wyslij_alarm(conf, vib)
            poprzednia = False
            t0 = time.ticks_ms()
            while time.ticks_diff(time.ticks_ms(), t0) < V2_PO_ALARMIE_MS:
                ostatni_hb = _v2_heartbeat_jesli_trzeba(ostatni_hb)
                time.sleep_ms(500)
        else:
            poprzednia = susp


if __name__ == "__main__":
    main()
'''


def build_esp32():
    """Demo firmware for a generic ESP32: firmware/main4.py up to the audio capture (Wi-Fi,
    protocol V3, AES, NVS boot_id), then our capture, the v2 detector and a listening loop.
    Credentials from main4.py are replaced by placeholders."""
    base = SRC_ESP32.read_text()
    head = base[:base.index('pin_vib = Pin(PIN_VIB_GPIO')]
    for k, v in (('WIFI_SSID', '"TWOJE_SSID"'), ('WIFI_HASLO', '"TWOJE_HASLO"'),
                 ('INGEST_KEY', '""'), ('AES_KEY', '"' + '0' * 32 + '"')):
        head, n = re.subn(r'(?m)^%s = .*$' % k, '%s = %s' % (k, v), head)
        assert n == 1, k
    head, n = re.subn(r'(?m)^FIRMWARE_VER = \d+$', 'FIRMWARE_VER = 3', head)
    assert n == 1
    i = head.index('\n', head.index('PIN_I2S_SD = ')) + 1
    head = head[:i] + ESP32_CONFIG + head[i:]
    model = json.loads(MODEL.read_text())
    models = '(\n    ' + ',\n    '.join(fmt_model(m) for m in model['models']) + ',\n)'
    analyse = (ESP32_ANALYSE_HEAD.format(t_high=round(model['T_HIGH'], 4), t_susp=round(model['T_SUSP'], 4),
                                         models=models)
               + ANALYSE[ANALYSE.index('def _v2_sig'):])
    head = head.replace('from machine import Pin, I2S', 'from machine import Pin, I2S, ADC', 1)
    out = head + ESP32_AUDIO + device_code() + analyse + ESP32_MAIN
    return out.replace('ubinascii.a2b_base64', 'binascii.a2b_base64')


def device_code():
    src = (HERE / 'tg_v2_device.py').read_text()
    lines = []
    for ln in src.splitlines():
        if ln.startswith('import math') or ln.startswith('from array import array'):
            continue
        lines.append(ln)
    return 'import math\nfrom array import array\n' + strip_comments('\n'.join(lines))


def fmt_model(m):
    def tup(v):
        return '(' + ', '.join('%.6g' % x for x in v) + ',)'

    def i8(v):
        import base64
        b = base64.b64encode(bytes((x + 256) % 256 for x in v)).decode()
        return 'ubinascii.a2b_base64(%r)' % b
    return ('dict(MU=%s, SD=%s, W1=%s, S1=%.6g, B1=%s, W2=%s, S2=%.6g, B2=%.6g)'
            % (tup(m['MU']), tup(m['SD']), i8(m['W1']), m['S1'], tup(m['B1']), i8(m['W2']),
               m['S2'], m['B2']))


def strip_comments(src):
    """Drop comment-only lines, docstrings and blank lines (smaller source on the LoPy)."""
    import ast
    tree = ast.parse(src)
    doc_lines = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Module)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(getattr(first, 'value', None), ast.Constant) \
                    and isinstance(first.value.value, str):
                doc_lines.update(range(first.lineno, first.end_lineno + 1))
    out = []
    for i, ln in enumerate(src.splitlines(), 1):
        if i in doc_lines or not ln.strip() or ln.strip().startswith('#'):
            continue
        out.append(ln)
    return '\n'.join(out) + '\n'


def build():
    if VARIANT == 'pokaz_esp32':
        return _write(build_esp32())
    base = SRC.read_text()
    a = base.index('def analizuj_sygnaly')
    b = base.index('def _nvs_inc')
    c = base.index('def main():')
    d = base.index('if __name__ == "__main__":')
    model = json.loads(MODEL.read_text())
    models = '(\n    ' + ',\n    '.join(fmt_model(m) for m in model['models']) + ',\n)'
    out = (base[:a] + device_code()
           + ANALYSE.format(t_high=round(model['T_HIGH'], 4), t_susp=round(model['T_SUSP'], 4),
                            models=models)
           + '\n' + base[b:c] + MAIN + base[d:])
    out = out.replace('FIRMWARE_VER = 1', 'FIRMWARE_VER = %d' % (3 if POKAZ else 2))
    if POKAZ:
        out = out.replace('V2_TRYB_POKAZ = False ', 'V2_TRYB_POKAZ = True  ', 1)
        assert 'V2_TRYB_POKAZ = True' in out
    _write(out)


def _write(out):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(out)
    compile(out, str(OUT), 'exec')
    import io
    import tokenize
    toks = tokenize.generate_tokens(io.StringIO(out).readline)
    assert not any(t.type == getattr(tokenize, 'FSTRING_START', -1) for t in toks), 'f-string'
    print('wrote', OUT, len(out.encode()), 'bytes')


if __name__ == '__main__':
    build()
