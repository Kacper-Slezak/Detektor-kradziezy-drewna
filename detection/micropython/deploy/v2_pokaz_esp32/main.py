# Standalone firmware: Generic ESP32 MicroPython v1.29.0 (Pycom LoPy4)
# Protocol V3 / AES-128 ECB, INMP441 + ADC trigger -> 10s V2 MLP analysis -> Alarm/Reject.
import machine
from machine import Pin, I2S, ADC
import esp32
import network
import socket
import time
import binascii
import struct
import gc
import math
from array import array

WIFI_SSID = 'ASUS_DAMIAN 1869'
WIFI_HASLO = '12345678'
DEVICE_ID = '70B3D57ED00D0009'
INGEST_KEY = 'vpjq97P5BP5bbGIJavWND5Sb1kiUW-jcJ3PzYoEVQXE'
USE_AES = True
AES_KEY = 'cbc4203c4a03f9481ef098d02d3113c8'
API_URL = "http://srv18.mikr.us:20376"
PIN_VIB_GPIO = 38
PIN_I2S_SCK = 26
PIN_I2S_WS = 25
PIN_I2S_SD = 34

# --- progi wybudzania (symulacja deepsleep w petli ciaglej) ---
CZUJNIK_DRGAN = False         # False = chwilowo wylaczony (urwany kabel); True po naprawie
PROG_DRGAN = 1000             # Prog drgan ADC (0..4095)
PROBKI_DRGAN = 20             # Ile probek ADC sprawdzic w jednym oknie
MIN_TRAFIEN_DRGAN = 1         # Ile z nich musi przekroczyc PROG_DRGAN
PROG_DZWIEKU = 1500           # Peak (16-bit, DC removed) that starts a 10 s analysis.
PROG_OKIEN = 8                # ...in at least this many of the last 16 windows (8 ms each)
RMS_BLOKU_MIN = 25            # a 1 s block counts as "sound" at this 12-bit RMS
GLOSNE_BLOKI_MIN = 7          # alarm only if at least this many of the session's blocks are "sound"
LOGI = True                   # detailed logs in the terminal (mpremote / Thonny)
LOG_CO_MS = 1000              # [MIC] line every this many ms while waiting
OKNO_POTWIERDZENIA_MS = 120   # Okno (ms) na zlapanie drugiego czujnika po wybudzeniu
CZAS_WYGASZANIA_MS = 2000     # Martwy czas po analizie/alarmie (ms)
MAX_KOLEJKA_ALARMOW = 10      # Ile nieudanych alarmow trzymac w pamieci RAM

# --- pozostale parametry V2 / audio ---
MIKROFON = "I2S"
PIN_MIC_ADC = 39
I2S_PRZESUNIECIE = 4
KALIBRACJA_TLA = False
DRUGA_SESJA = True
ZAPIS_NAGRANIA = False

I2S_CHANNEL = 0
OKRES_HEARTBEAT_MS = 30000    # Na pokaz: co 30 s zamiast 3 min
SOCKET_TIMEOUT_S = 7          # Szybszy timeout gniazda na pokazie
MIN_BOOT_ID = 2
FIRMWARE_VER = 3
CZAS_NAGRANIA_S = 10
CZESTOTLIWOSC_I2S_HZ = 16000
DECIMACJA = 4
ROZMIAR_BLOKU_PROBEK = 4000
DOMYSLNY_CZAS_S = 60
DOMYSLNA_ENERGIA = 200

WERSJA = 3
ALARM, HEARTBEAT, BOOT = 1, 2, 3
NVS_BOOT_ID = "boot_id"
_nvs = esp32.NVS("detektor")
_licznik_pkt = 0


def nastepny_boot_id():
    global _licznik_pkt
    try:
        b = _nvs.get_i32(NVS_BOOT_ID)
    except OSError:
        b = 0
    if b < MIN_BOOT_ID:
        b = MIN_BOOT_ID
    else:
        b = (b + 1) & 0xffff
        if b < MIN_BOOT_ID:
            b = MIN_BOOT_ID
    _nvs.set_i32(NVS_BOOT_ID, b)
    _nvs.commit()
    _licznik_pkt = 0
    return b


def odczytaj_boot_id():
    try:
        b = _nvs.get_i32(NVS_BOOT_ID)
    except OSError:
        b = 0
    return b if b >= MIN_BOOT_ID else nastepny_boot_id()


def _wez_i_zwieksz_licznik():
    global _licznik_pkt
    _licznik_pkt = (_licznik_pkt + 1) & 0xffff
    if _licznik_pkt == 0:
        _licznik_pkt = 1
    return _licznik_pkt


def naglowek(typ, boot_id):
    licznik = _wez_i_zwieksz_licznik()
    return struct.pack(">BHH", (WERSJA << 4) | typ, int(boot_id) & 0xffff, licznik), licznik


def ramka_boot(boot_id, bateria, firmware=FIRMWARE_VER, przyczyna=1):
    bid = int(boot_id) & 0xffff
    hdr, cnt = naglowek(BOOT, bid)
    fw = max(0, min(255, int(firmware)))
    prz = max(0, min(255, int(przyczyna)))
    bat = max(0, min(100, int(bateria)))
    info = {
        "typ": "BOOT",
        "wersja": WERSJA,
        "boot_id": bid,
        "licznik": cnt,
        "firmware": fw,
        "przyczyna": prz,
        "bateria": bat,
    }
    return hdr + struct.pack(">BBB", fw, prz, bat), info


def ramka_heartbeat(boot_id, bateria, odrzucone=0, flagi=0):
    bid = int(boot_id) & 0xffff
    hdr, cnt = naglowek(HEARTBEAT, bid)
    bat = max(0, min(100, int(bateria)))
    odr = max(0, min(255, int(odrzucone)))
    flg = max(0, min(255, int(flagi)))
    info = {
        "typ": "HEARTBEAT",
        "wersja": WERSJA,
        "boot_id": bid,
        "licznik": cnt,
        "bateria": bat,
        "odrzucone": odr,
        "flagi": flg,
    }
    return hdr + struct.pack(">BBB", bat, odr, flg), info


def ramka_alarm(boot_id, bateria, pewnosc=90, czas_s=DOMYSLNY_CZAS_S,
                energia=DOMYSLNA_ENERGIA, zrodla=3, rodzaj=1):
    bid = int(boot_id) & 0xffff
    hdr, cnt = naglowek(ALARM, bid)
    rodz = max(0, min(255, int(rodzaj)))
    zrd = max(0, min(255, int(zrodla)))
    pew = max(0, min(100, int(pewnosc)))
    czs = max(0, min(65535, int(czas_s)))
    eng = max(0, min(255, int(energia)))
    bat = max(0, min(100, int(bateria)))
    info = {
        "typ": "ALARM",
        "wersja": WERSJA,
        "boot_id": bid,
        "licznik": cnt,
        "rodzaj": rodz,
        "zrodla": zrd,
        "pewnosc": pew,
        "czas_s": czs,
        "energia": eng,
        "bateria": bat,
    }
    return hdr + struct.pack(">BBBHBB", rodz, zrd, pew, czs, eng, bat), info


KLUCZ_AES = binascii.unhexlify(AES_KEY)
if len(KLUCZ_AES) != 16:
    raise ValueError("AES_KEY must contain 32 hex digits")


def _szyfruj_aes128_ecb_pure(blok16, klucz16):
    SBOX = b'c|w{\xf2ko\xc50\x01g+\xfe\xd7\xabv\xca\x82\xc9}\xfaYG\xf0\xad\xd4\xa2\xaf\x9c\xa4r\xc0\xb7\xfd\x93&6?\xf7\xcc4\xa5\xe5\xf1q\xd81\x15\x04\xc7#\xc3\x18\x96\x05\x9a\x07\x12\x80\xe2\xeb\'\xb2u\t\x83,\x1a\x1bnZ\xa0R;\xd6\xb3)\xe3/\x84S\xd1\x00\xed \xfc\xb1[j\xcb\xbe9JLX\xcf\xd0\xef\xaa\xfbCM3\x85E\xf9\x02\x7fP<\x9f\xa8Q\xa3@\x8f\x92\x9d8\xf5\xbc\xb6\xda!\x10\xff\xf3\xd2\xcd\x0c\x13\xec_\x97D\x17\xc4\xa7~=d]\x19s`\x81O\xdc"*\x90\x88F\xee\xb8\x14\xde^\x0b\xdb\xe02:\nI\x06$\\\xc2\xd3\xacb\x91\x95\xe4y\xe7\xc87m\x8d\xd5N\xa9lV\xf4\xeaez\xae\x08\xbax%.\x1c\xa6\xb4\xc6\xe8\xddt\x1fK\xbd\x8b\x8ap>\xb5fH\x03\xf6\x0ea5W\xb9\x86\xc1\x1d\x9e\xe1\xf8\x98\x11i\xd9\x8e\x94\x9b\x1e\x87\xe9\xceU(\xdf\x8c\xa1\x89\r\xbf\xe6BhA\x99-\x0f\xb0T\xbb\x16'
    RCON = (1, 2, 4, 8, 16, 32, 64, 128, 27, 54)

    def xtime(a):
        return ((a << 1) ^ (0x1b if a & 0x80 else 0)) & 0xff

    rk = bytearray(176)
    rk[:16] = klucz16
    for i in range(16, 176, 4):
        t0, t1, t2, t3 = rk[i-4], rk[i-3], rk[i-2], rk[i-1]
        if i % 16 == 0:
            t0, t1, t2, t3 = SBOX[t1] ^ RCON[i//16-1], SBOX[t2], SBOX[t3], SBOX[t0]
        rk[i] = rk[i-16] ^ t0
        rk[i+1] = rk[i-15] ^ t1
        rk[i+2] = rk[i-14] ^ t2
        rk[i+3] = rk[i-13] ^ t3
    st = bytearray(blok16)
    for k in range(16):
        st[k] ^= rk[k]
    for rnd in range(1, 11):
        for k in range(16):
            st[k] = SBOX[st[k]]
        st[1], st[5], st[9], st[13] = st[5], st[9], st[13], st[1]
        st[2], st[6], st[10], st[14] = st[10], st[14], st[2], st[6]
        st[3], st[7], st[11], st[15] = st[15], st[3], st[7], st[11]
        if rnd != 10:
            for c in range(0, 16, 4):
                a, b, d, e = st[c], st[c+1], st[c+2], st[c+3]
                t = a ^ b ^ d ^ e
                st[c] = a ^ t ^ xtime(a ^ b)
                st[c+1] = b ^ t ^ xtime(b ^ d)
                st[c+2] = d ^ t ^ xtime(d ^ e)
                st[c+3] = e ^ t ^ xtime(e ^ a)
        for k in range(16):
            st[k] ^= rk[rnd*16+k]
    return bytes(st)


def zaszyfruj(ramka):
    if len(ramka) not in (8, 12):
        raise ValueError("Invalid V3 frame size")
    blok = ramka + b"\x00" * (16 - len(ramka))
    try:
        from cryptolib import aes
    except ImportError:
        try:
            from ucryptolib import aes
        except ImportError:
            return _szyfruj_aes128_ecb_pure(blok, KLUCZ_AES)
    return aes(KLUCZ_AES, 1).encrypt(blok)


def przygotuj_payload_bytes(ramka):
    if len(ramka) not in (8, 12):
        raise ValueError("Invalid V3 frame size")
    if USE_AES:
        return zaszyfruj(ramka)
    return ramka


def rozbierz_url(url):
    if not url.startswith("http://"):
        raise ValueError("API_URL must start with http://")
    r = url[7:]
    i = r.find("/")
    a, p = (r, "") if i < 0 else (r[:i], r[i:].rstrip("/"))
    j = a.find(":")
    return (a, 80, p) if j < 0 else (a[:j], int(a[j+1:]), p)


HOST, PORT, PREFIKS = rozbierz_url(API_URL)

_ostatni_addr = None
KOLEJKA_ALARMOW = []


def _pobierz_adres_serwera():
    global _ostatni_addr
    if _ostatni_addr is not None:
        return _ostatni_addr, True
    addr = socket.getaddrinfo(HOST, PORT)[0][-1]
    _ostatni_addr = addr
    return addr, False


def rozlacz_wifi():
    try:
        wlan = network.WLAN(network.STA_IF)
        try:
            wlan.disconnect()
        except Exception:
            pass
        time.sleep_ms(150)
        wlan.active(False)
        time.sleep_ms(200)
    except Exception:
        pass


def polacz_wifi(wymus_reset=False):
    wlan = network.WLAN(network.STA_IF)
    if wymus_reset or not wlan.isconnected():
        rozlacz_wifi()
        Pin(21, Pin.OUT, value=0)  # Przelacznik anteny Wi-Fi na LoPy4 (0 = antena wewnetrzna)
        if hasattr(network, "country"):
            network.country("PL")
        wlan.active(True)
        time.sleep_ms(400)
        try:
            wlan.config(pm=wlan.PM_NONE)
        except Exception:
            pass
        try:
            wlan.config(txpower=13)  # Mniejsze skoki pradu na USB (stabilniejszy handshake)
        except Exception:
            pass

    for proba in range(3):
        if wlan.isconnected() and not wymus_reset:
            return wlan
        wymus_reset = False
        print("[WIFI] Connecting to '{}' (try {})".format(WIFI_SSID, proba + 1))
        try:
            wlan.connect(WIFI_SSID, WIFI_HASLO)
        except Exception as e:
            print("[WIFI] connect() err:", e)
        for _ in range(24):  # ~12 s na probe
            time.sleep_ms(500)
            if wlan.isconnected():
                cfg = wlan.ifconfig()
                if cfg[0] != "0.0.0.0":
                    print("[WIFI] Connected", cfg[0])
                    time.sleep_ms(200)
                    return wlan
        print("[WIFI] Try {} failed, status={}".format(proba + 1, wlan.status()))
        rozlacz_wifi()
        wlan.active(True)
        time.sleep_ms(500)

    raise OSError("WiFi timeout (status={})".format(wlan.status()))


def odchunkuj(tresc):
    wynik = b""
    while True:
        j = tresc.find(b"\r\n")
        if j < 0:
            return wynik
        n = int(tresc[:j].split(b";")[0], 16)
        if n == 0:
            return wynik
        wynik += tresc[j + 2 : j + 2 + n]
        tresc = tresc[j + 2 + n + 2 :]


def _wyslij_po_socket(addr, ramka, info=None):
    raw_hex = binascii.hexlify(ramka).decode()
    payload_hex = binascii.hexlify(przygotuj_payload_bytes(ramka)).decode()
    print("[TX-DATA] device={} | aes={} | raw_hex={} | payload_hex={} | target={}:{}{}".format(
        DEVICE_ID, USE_AES, raw_hex, payload_hex, HOST, PORT, PREFIKS + "/api/v1/ingest"
    ))
    if info:
        print("[TX-DATA] fields:", info)
    body = '{"device": "' + DEVICE_ID + '", "payload_hex": "' + payload_hex + '"}'
    host = HOST if PORT == 80 else HOST + ":" + str(PORT)
    req = ("POST " + PREFIKS + "/api/v1/ingest HTTP/1.1\r\nHost: " + host
           + "\r\nUser-Agent: detektor-lopy\r\nConnection: close"
           + "\r\nContent-Type: application/json\r\nX-Ingest-Key: " + INGEST_KEY
           + "\r\nContent-Length: " + str(len(body)) + "\r\n\r\n" + body).encode()

    print("[TCP] Connecting to", addr)
    s = socket.socket()
    try:
        s.settimeout(SOCKET_TIMEOUT_S)
        s.connect(addr)
        while req:
            n = s.send(req)
            if not n:
                raise OSError("Socket send failed")
            req = req[n:]
        print("[HTTP] Sent, waiting for response...")
        resp = b""
        while len(resp) < 2048:
            try:
                part = s.recv(256)
            except OSError as e:
                print("[HTTP] recv ended:", e)
                break
            if not part:
                break
            resp += part
        print("[HTTP] Raw len:", len(resp), "preview:", resp[:120])
        i = resp.find(b"\r\n\r\n")
        if i < 0:
            raise OSError("Invalid HTTP response: " + repr(resp))
        naglowki, tresc = resp[:i], resp[i + 4:]
        line = naglowki.split(b"\r\n", 1)[0].split(b" ")
        if len(line) < 2 or not line[0].startswith(b"HTTP/"):
            raise OSError("Invalid HTTP status line: " + repr(naglowki))
        status = int(line[1])
        if b"transfer-encoding: chunked" in naglowki.lower():
            tresc = odchunkuj(tresc)
        body_str = tresc.decode("utf-8", "ignore")
        print("[HTTP] Status:", status, "| Body:", body_str)
        if '"duplicate"' in body_str or "duplicate" in body_str.lower():
            print("[HTTP] WARNING: DUPLICATE! Serwer ma wyzszy boot_id -> wywolaj reset-boot dla", DEVICE_ID)
            return False
        return 200 <= status < 300
    finally:
        s.close()


def _sprobuj_wyslac_raz(ramka, info=None):
    global _ostatni_addr
    addr, z_pamieci = _pobierz_adres_serwera()
    if z_pamieci:
        print("[DNS] Remembered:", addr)
    else:
        print("[DNS] Resolved", HOST, PORT, "->", addr)
    try:
        return _wyslij_po_socket(addr, ramka, info=info)
    except Exception:
        _ostatni_addr = None
        raise


def _oproznij_kolejke_alarmow():
    global KOLEJKA_ALARMOW
    if not KOLEJKA_ALARMOW:
        return
    pozostale = []
    for r_k, i_k in KOLEJKA_ALARMOW:
        try:
            if not _sprobuj_wyslac_raz(r_k, info=i_k):
                pozostale.append((r_k, i_k))
        except Exception as e:
            print("[QUEUE] Retry failed:", type(e).__name__, e)
            pozostale.append((r_k, i_k))
    KOLEJKA_ALARMOW = pozostale
    if KOLEJKA_ALARMOW:
        print("[QUEUE] Pending alarms:", len(KOLEJKA_ALARMOW))


def wyslij_bezpiecznie(ramka, info=None, kolejkowac_alarm=False):
    global KOLEJKA_ALARMOW
    wyslano = False
    for proba in range(4):
        try:
            polacz_wifi(wymus_reset=(proba > 0))
            if not _sprobuj_wyslac_raz(ramka, info=info):
                print("[TX] Rejected")
                return False
            print("[TX] OK")
            wyslano = True
            _oproznij_kolejke_alarmow()
            return True
        except Exception as e:
            print("[TX] Error (try {}):".format(proba + 1), type(e).__name__, e)
            rozlacz_wifi()
            time.sleep_ms(400)

    if kolejkowac_alarm:
        if len(KOLEJKA_ALARMOW) >= MAX_KOLEJKA_ALARMOW:
            KOLEJKA_ALARMOW.pop(0)
        KOLEJKA_ALARMOW.append((ramka, info))
        print("[QUEUE] Saved alarm for retry (queued={})".format(len(KOLEJKA_ALARMOW)))
    gc.collect()
    return wyslano


adc_vib = ADC(Pin(PIN_VIB_GPIO)) if CZUJNIK_DRGAN else None
if adc_vib is not None:
    adc_vib.atten(ADC.ATTN_11DB)
    adc_vib.width(ADC.WIDTH_12BIT)

V2_DRGANIA = [False]
gc.collect()
_BUF_AUDIO = bytearray(ROZMIAR_BLOKU_PROBEK * 2)   # prealokacja 8000 B
_BUF_I2S = bytearray(128 * 8)                      # prealokacja 1024 B


def _kalibruj_baze_adc(probki=64):
    if adc_vib is None:
        return 0
    suma = 0
    for _ in range(probki):
        suma += adc_vib.read()
        time.sleep_ms(2)
    return suma // probki


def _otworz_i2s_nasluch():
    return I2S(
        0,
        sck=Pin(PIN_I2S_SCK),
        ws=Pin(PIN_I2S_WS),
        sd=Pin(PIN_I2S_SD),
        mode=I2S.RX,
        bits=32,
        format=I2S.STEREO,
        rate=CZESTOTLIWOSC_I2S_HZ,
        ibuf=4096,
    )


def _zmierz_szczyt_audio(audio, view, offset):
    n = audio.readinto(view)
    if not n or n < 8:
        return 0
    limit = n - (n % 8)
    suma = 0
    cnt = 0
    for i in range(offset, limit, 16):
        raw = view[i] | (view[i + 1] << 8)
        sp = raw - 65536 if raw >= 32768 else raw
        suma += sp
        cnt += 1
    if cnt == 0:
        return 0
    dc = suma // cnt
    szczyt = 0
    for i in range(offset, limit, 16):
        raw = view[i] | (view[i + 1] << 8)
        sp = raw - 65536 if raw >= 32768 else raw
        amp = sp - dc
        if amp < 0:
            amp = -amp
        if amp > szczyt:
            szczyt = amp
    return szczyt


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
        # Odrzucenie pierwszych ~280 ms po wlaczeniu mikrofonu (trzask startowy INMP441)
        for _ in range(35):
            audio.readinto(view)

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
        yield buf


def nagraj_audio(czas_s=CZAS_NAGRANIA_S, blok_probek=ROZMIAR_BLOKU_PROBEK):
    """10 blocks of 1 s at 4 kHz as little-endian 12-bit codes (0..4095), like the LoPy ADC."""
    gc.collect()
    if MIKROFON == "ADC":
        return _nagraj_adc(czas_s, blok_probek)
    return _nagraj_i2s(czas_s, blok_probek)


V2_N = 512
V2_HALF = 256
V2_OFFS = (0, 1000, 2000, 3000)
V2_BINS = (4, 9, 13, 19, 26, 34, 45, 57, 71, 88, 106, 127, 152, 178, 209, 244)
V2_WH = 12
V2_LO0 = 4
V2_LO1 = 64
V2_HI1 = 244
V2_LAG0 = 36
V2_LAG1 = 171
V2_MAXB = 12
V2_LINE = 0.8
V2_MID0 = 20
V2_MID1 = 128
V2_HUM = bytearray(244)
for _k in range(1, 39):
    _b = int(50.0 * _k / 7.8125 + 0.5)
    if 4 <= _b < 244:
        V2_HUM[_b] = 1
_ITEM = {'f': 4, 'H': 2, 'B': 1, 'h': 2}


def _zeros(tc, n):
    return array(tc, bytearray(n * _ITEM[tc]))


class V2State:
    def __init__(self):
        N = V2_N
        hn = N // 2
        self.re = _zeros('f', N)
        self.im = _zeros('f', N)
        self.ct = _zeros('f', hn)
        self.st = _zeros('f', hn)
        self.hw = _zeros('f', N)
        self.rv = _zeros('H', N)
        for k in range(hn):
            ag = 2.0 * math.pi * k / N
            self.ct[k] = math.cos(ag)
            self.st[k] = -math.sin(ag)
        for i in range(N):
            self.hw[i] = 0.5 - 0.5 * math.cos(2.0 * math.pi * i / (N - 1))
        for i in range(1, N):
            self.rv[i] = (self.rv[i >> 1] >> 1) | ((i & 1) * hn)
        nl = V2_LAG1 - V2_LAG0 + 1
        self.wac = _zeros('f', nl)
        w0 = 0.0
        for i in range(N):
            w0 += self.hw[i] * self.hw[i]
        for t in range(nl):
            lag = V2_LAG0 + t
            s = 0.0
            for i in range(N - lag):
                s += self.hw[i] * self.hw[i + lag]
            self.wac[t] = s / w0
        self.P = _zeros('f', V2_HALF + 1)
        self.p1 = _zeros('f', V2_HALF + 1)
        self.L = _zeros('f', V2_HALF + 1)
        self.W = _zeros('f', V2_HALF + 1)
        self.Wp = _zeros('f', V2_HALF + 1)
        self.Wpp = _zeros('f', V2_LO1)
        self.per = _zeros('B', V2_LO1 - V2_LO0)
        self.tb2 = 0.0
        self.tbm = 0.0
        self.wf = _zeros('f', 4 * (V2_LO1 - V2_LO0))
        self.Wsum = _zeros('f', V2_HI1 - V2_LO0)
        self.B = _zeros('f', 15 * V2_MAXB)
        self.sc = _zeros('f', 5 * V2_MAXB)
        self.lv = _zeros('f', V2_MAXB)
        self.imp = 0.0
        self.frr = 0.0
        self.e = _zeros('f', 124)
        self.fbp = _zeros('f', 15)
        self.fbc = _zeros('f', 15)
        self.md1 = _zeros('f', 15)
        self.md2 = _zeros('f', 15)
        self.mr1 = _zeros('f', 15)
        self.mr2 = _zeros('f', 15)
        self.mrs = _zeros('f', 15)
        self.mls = 0.0
        self.mda = 0.0
        self.ml1 = 0.0
        self.ml2 = 0.0
        self.nf = 0
        self.es = _zeros('f', 124)
        self.nb = 0
        self.tb_lo = 0.0
        self.tb_hi = 0.0
        self.wsd = 0.0
        self.cosb = 0.0

    def _fft(self):
        re = self.re
        im = self.im
        ct = self.ct
        st = self.st
        N = V2_N
        w = 2
        while w <= N:
            h = w // 2
            sd = N // w
            for s0 in range(0, N, w):
                for k in range(h):
                    i = s0 + k
                    j = i + h
                    tw = k * sd
                    c = ct[tw]
                    s = st[tw]
                    u = re[j]
                    v = im[j]
                    r = c * u - s * v
                    q = s * u + c * v
                    re[j] = re[i] - r
                    im[j] = im[i] - q
                    re[i] += r
                    im[i] += q
            w *= 2

    def _whiten(self, src, dst, k0, k1):
        L = self.L
        a0 = k0 - V2_WH
        if a0 < 1:
            a0 = 1
        a1 = k1 - 1 + V2_WH
        if a1 > V2_HALF:
            a1 = V2_HALF
        for k in range(a0, a1 + 1):
            L[k] = math.log(src[k] + 1e-3)
        lo = k0 - V2_WH
        if lo < 1:
            lo = 1
        hi = k0 + V2_WH
        if hi > V2_HALF:
            hi = V2_HALF
        s = 0.0
        for k in range(lo, hi + 1):
            s += L[k]
        for k in range(k0, k1):
            dst[k] = L[k] - s / (hi - lo + 1)
            nlo = k + 1 - V2_WH
            if nlo < 1:
                nlo = 1
            nhi = k + 1 + V2_WH
            if nhi > V2_HALF:
                nhi = V2_HALF
            while lo < nlo:
                s -= L[lo]
                lo += 1
            while hi < nhi:
                hi += 1
                s += L[hi]

    @staticmethod
    def _corr(a, ao, b, bo, n):
        sa = 0.0
        sb = 0.0
        for i in range(n):
            sa += a[ao + i]
            sb += b[bo + i]
        ma = sa / n
        mb = sb / n
        sab = 0.0
        saa = 0.0
        sbb = 0.0
        for i in range(n):
            x = a[ao + i] - ma
            y = b[bo + i] - mb
            sab += x * y
            saa += x * x
            sbb += y * y
        return sab / (math.sqrt(saa * sbb) + 1e-9)

    def add_block(self, blk):
        if self.nb >= V2_MAXB:
            return
        N = V2_N
        re = self.re
        im = self.im
        hw = self.hw
        rv = self.rv
        P = self.P
        p1 = self.p1
        nlo = V2_LO1 - V2_LO0
        for k in range(V2_HALF + 1):
            P[k] = 0.0
        for fi in range(4):
            bi = V2_OFFS[fi] * 2
            sm = 0
            for i in range(N):
                sm += blk[bi + 2 * i] | (blk[bi + 2 * i + 1] << 8)
            mn = sm / N
            for i in range(N):
                v = (blk[bi + 2 * i] | (blk[bi + 2 * i + 1] << 8)) - mn
                j = rv[i]
                re[j] = v * hw[i]
                im[j] = 0.0
            self._fft()
            for k in range(V2_HALF + 1):
                pw = re[k] * re[k] + im[k] * im[k]
                p1[k] = pw
                P[k] += pw
            self._whiten_frame(fi)
            self._frame_mod()
        for k in range(V2_HALF + 1):
            P[k] *= 0.25
        b = self.nb
        ob = b * 15
        ctr = 0.0
        for q in range(15):
            a0 = V2_BINS[q]
            a1 = V2_BINS[q + 1]
            s = 0.0
            for k in range(a0, a1):
                s += P[k]
            vl = math.log(s / (a1 - a0) + 1e-6)
            self.B[ob + q] = vl
            ctr += vl
        ctr /= 15.0
        for q in range(15):
            v = self.B[ob + q] - ctr
            self.B[ob + q] = -10.0 if v < -10.0 else (10.0 if v > 10.0 else v)
        W = self.W
        self._whiten(P, W, V2_LO0, V2_HI1)
        for i in range(N):
            re[i] = 0.0
            im[i] = 0.0
        for k in range(4, 129):
            v = W[k]
            if v > 0.0:
                re[rv[k]] = v
                re[rv[N - k]] = v
        self._fft()
        r0 = re[0]
        best = 0.0
        for t in range(V2_LAG1 - V2_LAG0 + 1):
            v = re[V2_LAG0 + t] / (r0 * self.wac[t] + 1e-12)
            if v > best:
                best = v
        harm = best
        sl = 0.0
        sa = 0.0
        for k in range(4, 129):
            pk = P[k] + 1e-9
            sl += math.log(pk)
            sa += pk
        flat = math.exp(sl / 125.0) / (sa / 125.0)
        sm = 0
        for i in range(4000):
            sm += blk[2 * i] | (blk[2 * i + 1] << 8)
        mn = sm / 4000.0
        e = self.e
        es = 0.0
        for j in range(124):
            acc = 0.0
            o = j * 64
            for i in range(32):
                v = (blk[o + 2 * i] | (blk[o + 2 * i + 1] << 8)) - mn
                acc += v * v
            e[j] = acc / 32.0 + 1e-9
            es += e[j]
        em = es / 124.0
        ev = 0.0
        for j in range(124):
            d = e[j] - em
            ev += d * d
        env = math.log(math.sqrt(ev / 124.0) / em + 1e-3)
        es = self.es
        for j in range(124):
            es[j] = e[j]
        es = sorted(es)
        med = 0.5 * (es[61] + es[62])
        ni = 0
        for j in range(124):
            if e[j] > 4.0 * med:
                ni += 1
        self.imp += ni / 124.0
        self.lv[b] = 0.5 * math.log(em)
        qmx = 0.0
        qmn = 1e30
        for qq in range(4):
            s = 0.0
            for j in range(qq * 31, qq * 31 + 31):
                s += e[j]
            if s > qmx:
                qmx = s
            if s < qmn:
                qmn = s
        self.frr += math.log(qmx / qmn)
        lo = 0.0
        for k in range(4, 45):
            lo += P[k]
        hi = 0.0
        for k in range(45, 244):
            hi += P[k]
        lowhi = math.log((lo + 1e-9) / (hi + 1e-9))
        wf = self.wf
        tf = 0.0
        for j in range(3):
            tf += self._corr(wf, j * nlo, wf, (j + 1) * nlo, nlo)
        tf /= 3.0
        osc = b * 5
        self.sc[osc] = harm
        self.sc[osc + 1] = flat
        self.sc[osc + 2] = env
        self.sc[osc + 3] = lowhi
        self.sc[osc + 4] = tf
        sw = 0.0
        for k in range(V2_LO0, V2_HI1):
            self.Wsum[k - V2_LO0] += W[k]
        for k in range(V2_LO0, V2_LO1):
            sw += W[k]
        mw = sw / nlo
        vv = 0.0
        for k in range(V2_LO0, V2_LO1):
            d = W[k] - mw
            vv += d * d
        self.wsd += math.sqrt(vv / nlo)
        if b > 0:
            Wp = self.Wp
            self.tb_lo += self._corr(W, V2_LO0, Wp, V2_LO0, nlo)
            self.tb_hi += self._corr(W, V2_LO1, Wp, V2_LO1, V2_HI1 - V2_LO1)
            num = 0.0
            na = 0.0
            nb2 = 0.0
            op = (b - 1) * 15
            for q in range(15):
                x = self.B[ob + q]
                y = self.B[op + q]
                num += x * y
                na += x * x
                nb2 += y * y
            self.cosb += num / (math.sqrt(na) * math.sqrt(nb2) + 1e-9)
        if b > 0:
            self.tbm += self._corr(W, V2_MID0, self.Wp, V2_MID0, V2_MID1 - V2_MID0)
        if b > 1:
            self.tb2 += self._corr(W, V2_LO0, self.Wpp, V2_LO0, nlo)
        per = self.per
        for k in range(V2_LO0, V2_LO1):
            if b == 0:
                per[k - V2_LO0] = 1 if W[k] > V2_LINE else 0
            elif W[k] <= V2_LINE:
                per[k - V2_LO0] = 0
            self.Wpp[k] = self.Wp[k]
        for k in range(V2_HALF + 1):
            self.Wp[k] = W[k]
        self.nb = b + 1

    def _frame_mod(self):
        p1 = self.p1
        fbc = self.fbc
        fbp = self.fbp
        m = 0.0
        for q in range(15):
            a0 = V2_BINS[q]
            a1 = V2_BINS[q + 1]
            s = 0.0
            for k in range(a0, a1):
                s += p1[k]
            vl = math.log(s / (a1 - a0) + 1e-6)
            fbc[q] = vl
            m += vl
        m /= 15.0
        if self.nf == 0:
            self.mls = m
            for q in range(15):
                self.mrs[q] = fbc[q] - m
        x = m - self.mls
        self.ml1 += x
        self.ml2 += x * x
        for q in range(15):
            r = fbc[q] - m - self.mrs[q]
            self.mr1[q] += r
            self.mr2[q] += r * r
            if self.nf > 0:
                dd = fbc[q] - fbp[q]
                self.md1[q] += dd
                self.md2[q] += dd * dd
                self.mda += dd if dd > 0.0 else -dd
            fbp[q] = fbc[q]
        self.nf += 1

    def _whiten_frame(self, fi):
        nlo = V2_LO1 - V2_LO0
        W = self.W
        self._whiten(self.p1, W, V2_LO0, V2_LO1)
        o = fi * nlo
        for k in range(V2_LO0, V2_LO1):
            self.wf[o + k - V2_LO0] = W[k]

    def session_vector(self):
        nb = self.nb
        if nb < 2:
            return None
        v = []
        for q in range(15):
            s = 0.0
            for b in range(nb):
                s += self.B[b * 15 + q]
            v.append(s / nb)
        for q in range(15):
            m = v[q]
            s = 0.0
            for b in range(nb):
                d = self.B[b * 15 + q] - m
                s += d * d
            v.append(math.sqrt(s / nb))
        for c in range(5):
            s = 0.0
            for b in range(nb):
                s += self.sc[b * 5 + c]
            m = s / nb
            s = 0.0
            for b in range(nb):
                d = self.sc[b * 5 + c] - m
                s += d * d
            v.append(m)
            v.append(math.sqrt(s / nb))
        v.append(self.tb_lo / (nb - 1))
        v.append(self.tb_hi / (nb - 1))
        nlo = V2_LO1 - V2_LO0
        s = 0.0
        for i in range(nlo):
            s += self.Wsum[i] / nb
        m = s / nlo
        s = 0.0
        for i in range(nlo):
            d = self.Wsum[i] / nb - m
            s += d * d
        v.append(math.sqrt(s / nlo) / (self.wsd / nb + 1e-9))
        v.append(self.cosb / (nb - 1))
        n_l = 0
        prom = 0.0
        n_p = 0
        for i in range(nlo):
            wm = self.Wsum[i] / nb
            if wm > V2_LINE:
                n_l += 1
                prom += wm - V2_LINE
            n_p += self.per[i]
        v.append(float(n_l))
        v.append(prom)
        v.append(float(n_p))
        v.append(self.tb2 / (nb - 2) if nb > 2 else 0.0)
        v.append(self.tbm / (nb - 1))
        v.append(self.imp / nb)
        s = 0.0
        for b in range(nb):
            s += self.lv[b]
        m = s / nb
        s = 0.0
        da = 0.0
        for b in range(nb):
            d = self.lv[b] - m
            s += d * d
            if b > 0:
                d = self.lv[b] - self.lv[b - 1]
                da += d if d > 0.0 else -d
        v.append(math.sqrt(s / nb))
        v.append(da / (nb - 1))
        v.append(self.frr / nb)
        n_h = 0
        p_h = 0.0
        best = -1e30
        kb = 0
        for i in range(V2_HI1 - V2_LO0):
            wm = self.Wsum[i] / nb
            if wm > best:
                best = wm
                kb = i
            if i >= V2_LO1 - V2_LO0 and wm > V2_LINE:
                n_h += 1
                p_h += wm - V2_LINE
        v.append(float(n_h))
        v.append(p_h)
        v.append(math.log((prom + 0.1) / (p_h + 0.1)))
        v.append((kb + V2_LO0) * 7.8125)
        eh = 0.0
        et = 0.0
        for i in range(V2_HI1 - V2_LO0):
            x = self.Wsum[i] / nb - V2_LINE
            if x > 0.0:
                et += x
                if V2_HUM[i + V2_LO0]:
                    eh += x
        v.append((eh + 0.016) / (et + 0.1))
        nf = self.nf
        nd = nf - 1
        for q in range(15):
            mm = self.md1[q] / nd
            x = self.md2[q] / nd - mm * mm
            v.append(math.sqrt(x if x > 0.0 else 0.0))
        for q in range(15):
            mm = self.mr1[q] / nf
            x = self.mr2[q] / nf - mm * mm
            v.append(math.sqrt(x if x > 0.0 else 0.0))
        v.append(self.mda / (nd * 15))
        mm = self.ml1 / nf
        x = self.ml2 / nf - mm * mm
        v.append(math.sqrt(x if x > 0.0 else 0.0))
        return v


def score(vec, model):
    mu = model['MU']
    sd = model['SD']
    d = len(mu)
    W1 = model['W1']
    B1 = model['B1']
    W2 = model['W2']
    H = len(B1)
    z = [0.0] * d
    for i in range(d):
        x = (vec[i] - mu[i]) / sd[i]
        z[i] = -6.0 if x < -6.0 else (6.0 if x > 6.0 else x)
    out = 0.0
    s1 = model['S1']
    for u in range(H):
        acc = 0.0
        o = u * d
        for i in range(d):
            w = W1[o + i]
            acc += (w - 256 if w > 127 else w) * z[i]
        acc = acc * s1 + B1[u]
        if acc > 0.0:
            w = W2[u]
            out += acc * (w - 256 if w > 127 else w)
    return out * model['S2'] + model['B2']


# Demo model 2 (engine_v2/train_demo_people.py -> model_pokaz2.json): demo model
# + FSD50K speech/crowd/singing/music as negatives
# + demo engine files through the simulated speaker: catterpillar.wav, soundsofchanges.eu
#   tractor-ursus-c-342-engine and tractor-lanz-buldog-hl-12-engine-in-operation (CC BY 4.0)
# + the board recording of the engine (speaker 60%).
# Holdout (last third of each file / 25% of people clips): speaker engines 100% >= 0.0,
# board recording 90% >= -1.0 and 100% >= -2.0, people 6.8% >= -1.0 (n=455), music 12.1% (n=173).
# Raised after the board test 2026-12-10 (Kiryl): music alone (Stayin' Alive) scored +0.14 and
# alarmed at -1.0; Caterpillar at 60% scored 5.29 / 6.07. At 2.0 / 1.0 on the holdout: people
# 0.4% (n=455), music 2.3% (n=173), Caterpillar via speaker 93% at once, Ursus/Lanz 100%.
# 2026-12-11: crowd talk through the speaker scored 1.80 on the board (2.0/1.0 would start a
# second session and could alarm). Board engines: min 3.05 (Caterpillar 40% + talk), 4.40-6.07
# at 45-60%. Threshold in the middle of the gap; T_SUSP = T_HIGH switches the 2nd session off.
V2_T_HIGH = 2.4
V2_T_SUSP = 2.4
V2_TRYB_POKAZ = True
V2_PO_ALARMIE_MS = 60000
V2_MODELS = (
    dict(MU=(-0.0363158, 0.263763, 0.579029, 0.628842, 0.570151, 0.44029, 0.326757, 0.208296, 0.0708258, -0.129465, -0.297914, -0.445209, -0.606519, -0.723726, -0.848806, 0.633407, 0.61836, 0.564698, 0.536209, 0.516268, 0.474976, 0.467258, 0.450131, 0.457744, 0.462379, 0.468499, 0.471101, 0.48633, 0.502026, 0.509829, 0.370451, 0.0629311, 0.462029, 0.100319, -0.144128, 0.353308, -0.790694, 0.666912, 0.222628, 0.0990082, 0.381692, 0.164712, 0.657, 0.718302, 5.94473, 5.16107, 1.83448, 0.348466, 0.253959, 0.0827138, 0.507787, 0.451278, 1.56492, 5.41252, 3.21477, 0.961377, 410.933, 0.201756, 1.37789, 1.46121, 1.3678, 1.37799, 1.39039, 1.39179, 1.42277, 1.4398, 1.45913, 1.46394, 1.46082, 1.44945, 1.44919, 1.42803, 1.40877, 0.910972, 0.906183, 0.816655, 0.770249, 0.740005, 0.675125, 0.659112, 0.635029, 0.631569, 0.635843, 0.638041, 0.637012, 0.653032, 0.666076, 0.677349, 1.06664, 1.25123,), SD=(1.91059, 1.6565, 1.47798, 1.3191, 1.14002, 0.985518, 0.936395, 0.893532, 0.9016, 0.952504, 1.05891, 1.14462, 1.20665, 1.27925, 1.35459, 0.42462, 0.393521, 0.375793, 0.354014, 0.35211, 0.334933, 0.346334, 0.342765, 0.366307, 0.369607, 0.373239, 0.368599, 0.380816, 0.399689, 0.406374, 0.113678, 0.0368994, 0.222527, 0.07569, 0.643048, 0.2686, 1.86098, 0.551785, 0.208592, 0.0491408, 0.267547, 0.192385, 0.163755, 0.276166, 5.72724, 11.0457, 4.31941, 0.27249, 0.234479, 0.0886015, 0.557084, 0.501227, 1.48071, 8.4002, 9.35949, 1.81853, 467.892, 0.173475, 0.831854, 0.855123, 0.8771, 0.894063, 0.907171, 0.942945, 0.994352, 1.02495, 1.03917, 1.04232, 1.06919, 1.07611, 1.07671, 1.07141, 1.07804, 0.403984, 0.372983, 0.354899, 0.330585, 0.329676, 0.321872, 0.339836, 0.344695, 0.359755, 0.356344, 0.367918, 0.371071, 0.376006, 0.392904, 0.404456, 0.68519, 1.00808,), W1=binascii.a2b_base64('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'), S1=0.00392787, B1=(-0.0365131, 0.359725, -0.217678, -0.0446378, 0.994073, -0.0760028, -0.271878, 0.0480273, -0.0509894, -0.0329537, -0.256651, 0.0991257, -0.0950148, -0.0690318, -0.0261068, -0.0140838, 0.151333, 0.236022, 0.158279, -0.284574, 0.0460495, 0.046847, -0.199556, -0.321867, -0.140421, 0.150304, -0.47232, -0.137135, -0.128684, 0.642064, 0.0750442, 0.0318577, -0.247745, -0.0420632, -0.234759, -0.0893952, -0.128088, -0.181105, 0.0294287, -0.0368505, 0.0456248, 0.19634, -0.136726, -0.0938458, -0.225205, -0.0933368, -0.512203, 0.174962, -0.474569, -0.152478, -0.254688, -0.338843, -0.103965, -0.166915, -0.189143, 0.466356, 0.0625563, 0.125516, -0.504715, -0.0767498, -0.466311, 0.105118, 0.113333, -0.03758,), W2=binascii.a2b_base64('AIpVuYg80E/Ffqq9rjdfm52krIKtI3WfD1+moqx6r7Gw2KmWysdYWTDCzkOIXJqVlyWFhl5ls2xkiHypiX9oGQ=='), S2=0.0100699, B2=0.0619599),
)
V2_OSTATNI = [0.0, False]
V2_TLO = [None]
V2_MARGINES_SUSP = 1.5
V2_MARGINES_HIGH = 2.5


def _v2_progi():
    if V2_TLO[0] is None:
        return V2_T_SUSP, V2_T_HIGH
    t = V2_TLO[0]
    return max(V2_T_SUSP, t + V2_MARGINES_SUSP), max(V2_T_HIGH, t + V2_MARGINES_HIGH)


def _v2_sig(x):
    x = -30.0 if x < -30.0 else (30.0 if x > 30.0 else x)
    return 1.0 / (1.0 + math.exp(-x))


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


def _poziom_bloku(blk):
    """(sum of squares around 2048, clipped samples) of one block of 12-bit LE codes."""
    s2 = 0
    clip = 0
    for i in range(0, len(blk), 2):
        c = blk[i] | (blk[i + 1] << 8)
        if c <= 0 or c >= 4095:
            clip += 1
        c -= 2048
        s2 += c * c
    return s2, clip


def analizuj_sygnaly(mic_aktywny, vib_aktywny, prog=None, poprzednia_podejrzana=False):
    st = V2State()
    n = 0
    s2 = 0
    clip = 0
    plik = None
    if ZAPIS_NAGRANIA:
        try:
            plik = open("nagranie.raw", "wb")
        except Exception as e:
            print("[NAGRANIE] Error:", e)
    glosne = 0
    cicho_max = CZAS_NAGRANIA_S - GLOSNE_BLOKI_MIN
    przerwane = False
    zrodlo = nagraj_audio()
    try:
        for blk in zrodlo:
            if len(blk) != 8000:
                raise ValueError("blk")
            if plik is not None:
                plik.write(blk)
            a, b = _poziom_bloku(blk)
            s2 += a
            clip += b
            t0 = time.ticks_ms()
            st.add_block(blk)
            n += 1
            if math.sqrt(a / 4000) >= RMS_BLOKU_MIN:
                glosne += 1
            if LOGI:
                print("[BLOK {}] RMS={:.0f} clipped={} | compute {} ms (codes 12-bit, good RMS 40..400)".format(
                    n, math.sqrt(a / 4000), b, time.ticks_diff(time.ticks_ms(), t0)))
            if n - glosne > cicho_max:
                przerwane = True
                break
    finally:
        if plik is not None:
            plik.close()
        zamknij = getattr(zrodlo, "close", None)
        if zamknij is not None:
            zamknij()
    if przerwane:
        print("[ANALIZA] Only {}/{} blocks with sound (RMS>={}) -> not a continuous sound, no alarm".format(
            glosne, n, RMS_BLOKU_MIN))
        V2_OSTATNI[0] = -99.0
        V2_OSTATNI[1] = False
        return False, 0, 0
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
    print("[POZIOM] RMS={:.0f} (good 40..400) clipped={:.2f}% | logit={:.2f} susp>={:.2f} high>={:.2f}".format(
        math.sqrt(s2 / (n * 4000)), 100.0 * clip / (n * 4000), lg, ts, th))
    if prog is not None:
        th = prog
    czy, susp, conf = v2_decyzja(lg, vib_aktywny, poprzednia_podejrzana)
    czy = czy or lg >= th
    V2_OSTATNI[0] = lg
    V2_OSTATNI[1] = susp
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


def _poczekaj_na_czujniki_lub_heartbeat(ostatni_hb_ms, baza_adc):
    print("[LOOP] Watching ADC GPIO{} (drgania={}, thr={}) + Audio I2S (thr={})".format(
        PIN_VIB_GPIO, CZUJNIK_DRGAN, PROG_DRGAN, PROG_DZWIEKU
    ))
    offset = I2S_CHANNEL * 4 + 2
    view = memoryview(_BUF_I2S)
    audio = _otworz_i2s_nasluch()
    try:
        # Rozgrzewka I2S: odrzucenie trzasku startowego INMP441 (~320 ms)
        for _ in range(40):
            audio.readinto(view)

        ostatni_log = time.ticks_ms()
        max_audio_5s = 0
        n_okien = n_ponad = n_zero = 0
        historia = bytearray(16)   # 1 = window over PROG_DZWIEKU, ring buffer
        h_pos = 0
        h_suma = 0

        while True:
            max_delta = 0
            vib_hits = 0
            if CZUJNIK_DRGAN and adc_vib is not None:
                for _ in range(PROBKI_DRGAN):
                    delta = adc_vib.read() - baza_adc
                    if delta < 0:
                        delta = -delta
                    if delta > max_delta:
                        max_delta = delta
                    if delta >= PROG_DRGAN:
                        vib_hits += 1
                    time.sleep_ms(2)

            szczyt_audio = _zmierz_szczyt_audio(audio, view, offset)
            if szczyt_audio > max_audio_5s:
                max_audio_5s = szczyt_audio

            n_okien += 1
            if szczyt_audio == 0:
                n_zero += 1
            ponad = 1 if szczyt_audio >= PROG_DZWIEKU else 0
            n_ponad += ponad
            h_suma += ponad - historia[h_pos]
            historia[h_pos] = ponad
            h_pos = (h_pos + 1) & 15

            now = time.ticks_ms()
            if LOGI and time.ticks_diff(now, ostatni_log) >= LOG_CO_MS:
                print("[MIC] peak now={} max={} | windows={} over_thr={} zero={} | thr={}{}".format(
                    szczyt_audio, max_audio_5s, n_okien, n_ponad, n_zero, PROG_DZWIEKU,
                    " | vib max_delta={}".format(max_delta) if CZUJNIK_DRGAN else ""
                ))
                if n_zero == n_okien:
                    print("[MIC] !!! only zeros: microphone not connected / no I2S data")
                ostatni_log = now
                max_audio_5s = 0
                n_okien = n_ponad = n_zero = 0

            vib_hit = CZUJNIK_DRGAN and (vib_hits >= MIN_TRAFIEN_DRGAN)
            aud_hit = h_suma >= PROG_OKIEN

            if vib_hit or aud_hit:
                koniec_okna = time.ticks_add(time.ticks_ms(), OKNO_POTWIERDZENIA_MS)
                while time.ticks_diff(koniec_okna, time.ticks_ms()) > 0:
                    if CZUJNIK_DRGAN and adc_vib is not None:
                        okno_hits = 0
                        for _ in range(PROBKI_DRGAN):
                            delta = adc_vib.read() - baza_adc
                            if delta < 0:
                                delta = -delta
                            if delta > max_delta:
                                max_delta = delta
                            if delta >= PROG_DRGAN:
                                okno_hits += 1
                            time.sleep_ms(1)
                        if okno_hits >= MIN_TRAFIEN_DRGAN:
                            vib_hit = True
                    s_a = _zmierz_szczyt_audio(audio, view, offset)
                    if s_a > szczyt_audio:
                        szczyt_audio = s_a
                    if szczyt_audio >= PROG_DZWIEKU:
                        aud_hit = True

                return "TRIGGER", ostatni_hb_ms, (vib_hit, aud_hit, max_delta, szczyt_audio)

            if time.ticks_diff(now, ostatni_hb_ms) >= OKRES_HEARTBEAT_MS:
                return "HB", now, None
    finally:
        audio.deinit()


def _statystyki_kanalu(buf, n, off):
    """min, max, mean, RMS around the mean, zero count of the upper 16 bits of one I2S channel."""
    lo, hi, suma, s2, zera, k = 32767, -32768, 0, 0, 0, 0
    for i in range(off, n - 1, 8):
        v = buf[i] | (buf[i + 1] << 8)
        if v >= 32768:
            v -= 65536
        lo = v if v < lo else lo
        hi = v if v > hi else hi
        suma += v
        s2 += v * v
        if v == 0:
            zera += 1
        k += 1
    if k == 0:
        return 0, 0, 0, 0.0, 0, 0
    sr = suma / k
    var = s2 / k - sr * sr
    return lo, hi, sr, math.sqrt(var if var > 0 else 0.0), zera, k


def _test_mikrofonu(czas_ms=1000):
    """Power-on check of the INMP441: stats of both I2S channels and a verdict."""
    print("[TEST MIC] pins SCK={} WS={} SD={}, I2S_CHANNEL={}, {} Hz".format(
        PIN_I2S_SCK, PIN_I2S_WS, PIN_I2S_SD, I2S_CHANNEL, CZESTOTLIWOSC_I2S_HZ))
    view = memoryview(_BUF_I2S)
    try:
        audio = _otworz_i2s_nasluch()
    except Exception as e:
        print("[TEST MIC] !!! I2S open failed:", e)
        return
    try:
        for _ in range(40):
            audio.readinto(view)
        n = audio.readinto(view)
        print("[TEST MIC] read {} B, first frames (hex):".format(n),
              " ".join("{:02x}".format(_BUF_I2S[i]) for i in range(16)))
        wyniki = []
        for kanal in (0, 1):
            st = [32767, -32768, 0.0, 0.0, 0, 0]
            szczyt = 0
            t0 = time.ticks_ms()
            while time.ticks_diff(time.ticks_ms(), t0) < czas_ms // 2:
                n = audio.readinto(view)
                lo, hi, sr, rms, zera, k = _statystyki_kanalu(_BUF_I2S, n, kanal * 4 + 2)
                st[0] = min(st[0], lo)
                st[1] = max(st[1], hi)
                st[2] += sr * k
                st[3] += rms * rms * k
                st[4] += zera
                st[5] += k
                p = max(hi - sr, sr - lo)
                szczyt = p if p > szczyt else szczyt
            k = st[5] if st[5] else 1
            rms = math.sqrt(st[3] / k)
            print("[TEST MIC] channel {}{}: min={} max={} mean={:.0f} RMS={:.0f} peak={:.0f} zeros={:.0f}%".format(
                kanal, " (used)" if kanal == I2S_CHANNEL else "", st[0], st[1], st[2] / k, rms,
                szczyt, 100.0 * st[4] / k))
            wyniki.append((rms, st[4] / k, szczyt))
        rms, zera, szczyt = wyniki[I2S_CHANNEL]
        rms_inny = wyniki[1 - I2S_CHANNEL][0]
        if zera > 0.95 and rms_inny < 1:
            print("[TEST MIC] !!! no data on both channels: check SD wire (GPIO{}), VDD 3.3 V, GND".format(PIN_I2S_SD))
        elif rms < 1 and rms_inny >= 1:
            print("[TEST MIC] !!! signal on the OTHER channel: set I2S_CHANNEL = {} (or L/R pin)".format(1 - I2S_CHANNEL))
        elif rms < 1:
            print("[TEST MIC] !!! constant value: microphone not powered or WS/SCK swapped")
        else:
            print("[TEST MIC] OK. Quiet-room peak ~{:.0f} -> PROG_DZWIEKU ~{:.0f} (now {})".format(
                szczyt, 1.5 * szczyt, PROG_DZWIEKU))
            print("[TEST MIC] 12-bit RMS for the model ~{:.0f} (speaker should give 40..400)".format(
                rms / (1 << I2S_PRZESUNIECIE)))
    except Exception as e:
        print("[TEST MIC] !!! error:", e)
    finally:
        audio.deinit()


def main():
    try:
        machine.freq(240000000)   # MicroPython default is 160 MHz; features run ~1.5x faster
    except Exception as e:
        print("[START] freq:", e)
    print("[START] CPU {} MHz".format(machine.freq() // 1000000))
    print("[START] Trigger -> Analyze (V2 MLP) loop, min boot_id:", MIN_BOOT_ID)
    _test_mikrofonu()
    baza_adc = _kalibruj_baze_adc()
    print("[ADC] Baseline GPIO{}: {} (enabled={}, thr={})".format(
        PIN_VIB_GPIO, baza_adc, CZUJNIK_DRGAN, PROG_DRGAN
    ))

    try:
        ramka, info = ramka_boot(boot_id=nastepny_boot_id(), bateria=88,
                                 firmware=FIRMWARE_VER, przyczyna=1)
        wyslij_bezpiecznie(ramka, info=info)
    except Exception as e:
        print("[BOOT] Error:", e)

    ostatni_hb = time.ticks_ms()
    odrzucone = 0

    while True:
        zdarzenie, ostatni_hb, dane = _poczekaj_na_czujniki_lub_heartbeat(ostatni_hb, baza_adc)
        if zdarzenie == "TRIGGER":
            vib_hit, aud_hit, max_delta, szczyt_audio = dane
            print("[WAKE] Triggered (vib={}, audio_peak={}) -> starting {}s analysis...".format(
                vib_hit, szczyt_audio, CZAS_NAGRANIA_S
            ))
            try:
                czy_alarm, rodzaj, pewnosc = analizuj_sygnaly(aud_hit, vib_hit)
                lg = V2_OSTATNI[0]
                print("[ANALIZA] logit={:.2f} | alarm={} | pewnosc={}".format(
                    lg, czy_alarm, pewnosc
                ))
                if not czy_alarm and V2_OSTATNI[1] and DRUGA_SESJA:
                    print("[ANALIZA] Suspicious -> second session to confirm...")
                    czy_alarm, rodzaj, pewnosc = analizuj_sygnaly(aud_hit, vib_hit,
                                                                  poprzednia_podejrzana=True)
                    print("[ANALIZA] logit={:.2f} | alarm={} | pewnosc={}".format(
                        V2_OSTATNI[0], czy_alarm, pewnosc
                    ))
                if czy_alarm:
                    zrodla = (1 if aud_hit else 0) | (2 if vib_hit else 0)
                    ramka, info = ramka_alarm(odczytaj_boot_id(), 88, pewnosc=pewnosc,
                                              czas_s=CZAS_NAGRANIA_S, energia=DOMYSLNA_ENERGIA,
                                              zrodla=zrodla, rodzaj=rodzaj)
                    wyslij_bezpiecznie(ramka, info=info, kolejkowac_alarm=True)
                else:
                    odrzucone = min(255, odrzucone + 1)
                    print("[ANALIZA] Odrzucono (trzask/tlo) -> bez alarmu (odrzucone={})".format(odrzucone))
            except Exception as e:
                print("[ANALIZA] Error:", e)

            time.sleep_ms(CZAS_WYGASZANIA_MS)
            baza_adc = _kalibruj_baze_adc()

        elif zdarzenie == "HB":
            print("[TIMER] HEARTBEAT (odrzucone={})".format(odrzucone))
            try:
                ramka, info = ramka_heartbeat(odczytaj_boot_id(), 88, odrzucone=odrzucone)
                if wyslij_bezpiecznie(ramka, info=info):
                    odrzucone = 0
            except Exception as e:
                print("[HEARTBEAT] Error:", e)

        gc.collect()
        print("[MEM] Free:", gc.mem_free())


if __name__ == "__main__":
    main()
