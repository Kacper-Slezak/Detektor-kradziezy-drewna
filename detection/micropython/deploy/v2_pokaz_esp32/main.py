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
MIN_TRAFIEN_DRGAN = 1       # Ile z nich musi przekroczyc PROG_DRGAN
PROG_DZWIEKU = 1500      # Peak (16-bit, DC removed) that starts a 10 s analysis. Low on purpose:
                         # the model decides. Set it ~1.5x the background peak from [TEST MIC].
PROG_OKIEN = 8           # ...in at least this many of the last 16 windows (8 ms each): a sustained
                         # sound starts the analysis, a single click/clap/door does not. Board
                         # recording, speaker 60%: engine triggers within 0.34 s, quiet room never.
LOGI = True              # detailed logs in the terminal (mpremote / Thonny)
LOG_CO_MS = 1000         # [MIC] line every this many ms while waiting
OKNO_POTWIERDZENIA_MS = 120   # Okno (ms) na zlapanie drugiego czujnika po wybudzeniu
CZAS_WYGASZANIA_MS = 2000     # Martwy czas po wyslaniu alarmu (ms)

# --- pozostale parametry V2 / audio ---
MIKROFON = "I2S"
PIN_MIC_ADC = 39
I2S_PRZESUNIECIE = 4
KALIBRACJA_TLA = False
DRUGA_SESJA = True        # suspicious (not high) session -> listen once more at once; alarm if
                          # suspicious again (two in a row). Speaker tests: ~50% -> ~90% detected
ZAPIS_NAGRANIA = False    # True: each session's 12-bit codes -> /nagranie.raw (80 kB) for the PC:
                          #   mpremote connect COM4 cp :nagranie.raw .   then engine_v2/ocen_nagranie.py

I2S_CHANNEL = 0
OKRES_HEARTBEAT_MS = 180000
SOCKET_TIMEOUT_S = 20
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
NVS_PKT = "pkt_cnt"
_nvs = esp32.NVS("detektor")


def nastepny_boot_id():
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
    _nvs.set_i32(NVS_PKT, 0)
    _nvs.commit()
    return b


def odczytaj_boot_id():
    try:
        b = _nvs.get_i32(NVS_BOOT_ID)
    except OSError:
        b = 0
    return b if b >= MIN_BOOT_ID else nastepny_boot_id()


def _wez_i_zwieksz_licznik():
    try:
        licznik = _nvs.get_i32(NVS_PKT)
    except OSError:
        licznik = 0
    licznik = (licznik + 1) & 0xffff
    if licznik == 0:
        licznik = 1
    _nvs.set_i32(NVS_PKT, licznik)
    _nvs.commit()
    return licznik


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


def polacz_wifi():
    wlan = network.WLAN(network.STA_IF)
    if wlan.isconnected():
        return wlan
    Pin(21, Pin.OUT, value=0)  # Przelacznik anteny Wi-Fi na LoPy4 (0 = antena wewnetrzna)
    if hasattr(network, "country"):
        network.country("PL")
    wlan.active(False)
    time.sleep_ms(300)
    wlan.active(True)
    time.sleep_ms(500)
    try:
        wlan.config(pm=wlan.PM_NONE)
    except Exception:
        pass
    for proba in range(3):
        print("[WIFI] Connecting to '{}' (try {})".format(WIFI_SSID, proba + 1))
        wlan.connect(WIFI_SSID, WIFI_HASLO)
        for _ in range(30):  # ~15 s na probe
            time.sleep_ms(500)
            if wlan.isconnected():
                print("[WIFI] Connected", wlan.ifconfig()[0])
                time.sleep_ms(300)
                return wlan
        print("[WIFI] Try {} failed, status={}".format(proba + 1, wlan.status()))
        wlan.disconnect()
        time.sleep_ms(800)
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


def wyslij_payload(ramka, info=None):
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

    print("[DNS] Resolving", HOST, PORT)
    addr = socket.getaddrinfo(HOST, PORT)[0][-1]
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
        print("[HTTP] Status:", status, "| Body:", tresc.decode("utf-8", "ignore"))
        return 200 <= status < 300
    finally:
        s.close()


def wyslij_bezpiecznie(ramka, info=None):
    for proba in range(4):
        try:
            polacz_wifi()
            if not wyslij_payload(ramka, info=info):
                print("[TX] Rejected")
                return False
            print("[TX] OK")
            return True
        except Exception as e:
            print("[TX] Error (try {}):".format(proba + 1), type(e).__name__, e)
            time.sleep_ms(600)
    gc.collect()
    return False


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


# Demo thresholds, calibrated on the board with the speaker at 60% volume (2026-12-10):
# board sessions scored -2.14, -0.46, -0.45 (log) and -1.16..2.8 (recording, n=27), so T_HIGH -2.5
# alarms on the first session. Model thresholds were T_HIGH 2.0175 / T_SUSP -1.0763. Cost: after a
# sustained loud trigger, people sounds alarm ~13%, nature ~31%, passing machines ~48% (speaker sim).
V2_T_HIGH = -2.5
V2_T_SUSP = -4.0
V2_TRYB_POKAZ = True
V2_PO_ALARMIE_MS = 60000
V2_MODELS = (
    dict(MU=(0.0829001, 0.361223, 0.632654, 0.680167, 0.585609, 0.423948, 0.297029, 0.17188, 0.025602, -0.169954, -0.335873, -0.480564, -0.639751, -0.75689, -0.87798, 0.629918, 0.614105, 0.557009, 0.527941, 0.505688, 0.461679, 0.452478, 0.435247, 0.443642, 0.450444, 0.458874, 0.46392, 0.479845, 0.497166, 0.504501, 0.370258, 0.0627584, 0.470496, 0.100559, -0.152277, 0.356088, -0.718512, 0.659103, 0.219527, 0.0983926, 0.378311, 0.154404, 0.655408, 0.716665, 5.82163, 5.06526, 1.85935, 0.34385, 0.246328, 0.0807123, 0.510866, 0.446997, 1.52331, 4.81682, 2.74484, 1.02338, 404.003, 0.20716, 1.36322, 1.44898, 1.36103, 1.35857, 1.3712, 1.36654, 1.39665, 1.41387, 1.43374, 1.44084, 1.44122, 1.43057, 1.43167, 1.41104, 1.39252, 0.904085, 0.898628, 0.805424, 0.758674, 0.725745, 0.657563, 0.639691, 0.616193, 0.612607, 0.620185, 0.625392, 0.6269, 0.644273, 0.658539, 0.669885, 1.04947, 1.24855,), SD=(1.89599, 1.62558, 1.46165, 1.29765, 1.12336, 0.95613, 0.900688, 0.858373, 0.865149, 0.929205, 1.04466, 1.13692, 1.20381, 1.27477, 1.35264, 0.427423, 0.395512, 0.373907, 0.350577, 0.345, 0.319365, 0.329396, 0.327047, 0.354531, 0.362664, 0.36992, 0.36766, 0.381508, 0.40143, 0.408141, 0.115237, 0.0375316, 0.22173, 0.0762329, 0.649251, 0.273011, 1.84054, 0.552557, 0.210568, 0.0495468, 0.269935, 0.18719, 0.164899, 0.279883, 5.74762, 11.2139, 4.42638, 0.274079, 0.232923, 0.0878854, 0.565659, 0.498444, 1.47117, 7.65719, 8.30552, 1.81849, 468.205, 0.17694, 0.840711, 0.864877, 0.884363, 0.89827, 0.909272, 0.943296, 0.997293, 1.03075, 1.04744, 1.0528, 1.08312, 1.09072, 1.09098, 1.08484, 1.0914, 0.407013, 0.374423, 0.352212, 0.324869, 0.318718, 0.301072, 0.317821, 0.324948, 0.34243, 0.344267, 0.361224, 0.367794, 0.374834, 0.393106, 0.405224, 0.688288, 1.0232,), W1=binascii.a2b_base64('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'), S1=0.00455821, B1=(-0.0317925, -0.0600658, -0.179374, -0.191209, 0.118755, -0.161357, -0.166199, 0.0784991, -0.282943, -0.406031, -0.141273, -0.343843, -0.441744, 0.213934, 0.00237953, -0.217341, 0.0455441, -0.0600918, 0.325391, -0.400734, 0.19012, -0.235445, -0.131073, -0.0328113, -0.110143, 0.255371, 0.11032, -0.342636, 0.00254537, 0.198998, -0.590541, -0.181406, 0.0495929, -0.227711, -0.0223067, -0.130091, -0.369352, 0.0705197, 0.0961805, -0.163985, 0.29439, -0.217962, -0.362641, 0.0126627, -0.117232, -0.969308, -0.852729, -0.0942918, -0.0503758, -0.0538902, 0.235403, 0.376842, -0.0161753, -0.00652346, -0.663324, 0.0252023, 0.167653, 0.00472063, 0.361006, -0.164669, -0.221972, 0.192224, 0.420019, -0.0188862,), W2=binascii.a2b_base64('apNJkJhRaVW0WrCfvVqSVY2fxJeMU2Cup2KJlalwmaeyplmqqbJnWkqmt7tJvI6rWDSWgV8+k3lXiHmDnVtqHw=='), S2=0.0113666, B2=0.00887522),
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
    try:
        for blk in nagraj_audio():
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
            if LOGI:
                print("[BLOK {}] RMS={:.0f} clipped={} | compute {} ms (codes 12-bit, good RMS 40..400)".format(
                    n, math.sqrt(a / 4000), b, time.ticks_diff(time.ticks_ms(), t0)))
    finally:
        if plik is not None:
            plik.close()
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
    # Training levels: RMS 40..360 codes. Clipping > ~1% or RMS < 20 -> move the speaker.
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
        # Rozgrzewka I2S: odrzucenie trzasku startowego INMP441 (~300 ms)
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
                    wyslij_bezpiecznie(ramka, info=info)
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
