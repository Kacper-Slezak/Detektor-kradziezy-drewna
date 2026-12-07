# Standalone firmware: Generic ESP32 MicroPython v1.29.0
# Protocol V3 / AES-128 ECB (toggleable), INMP441, vibration loop (no deepsleep), Burst MLP.
import machine
from machine import Pin, I2S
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

I2S_CHANNEL = 0
OKRES_HEARTBEAT_MS = 180000
SOCKET_TIMEOUT_S = 20
MIN_BOOT_ID = 77
FIRMWARE_VER = 1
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
    # Naglowek wersji 3 (5 B): wersja|typ (1 B), boot_id (2 B), licznik (2 B)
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


def _skan_informacyjny(wlan):
    try:
        sieci = wlan.scan()
        for net in sieci:
            try:
                ssid = net[0].decode("utf-8", "ignore")
            except Exception:
                ssid = str(net[0])
            ch = net[2] if len(net) > 2 else -1
            rssi = net[3] if len(net) > 3 else -999
            if ssid == WIFI_SSID:
                print("[WIFI] Found '{}' (ch={}, rssi={})".format(ssid, ch, rssi))
                return
        print("[WIFI] '{}' not in scan ({} APs), calling connect() directly".format(WIFI_SSID, len(sieci)))
    except Exception as e:
        print("[WIFI] Scan warning:", e)


def polacz_wifi():
    wlan = network.WLAN(network.STA_IF)
    if wlan.isconnected():
        return wlan
    Pin(21, Pin.OUT, value=0)
    if hasattr(network, "country"):
        network.country("PL")
    wlan.active(False)
    time.sleep_ms(300)
    wlan.active(True)
    time.sleep_ms(500)
    _skan_informacyjny(wlan)
    time.sleep_ms(500)
    for proba in range(3):
        print("[WIFI] Connecting to '{}' (try {})".format(WIFI_SSID, proba + 1))
        wlan.connect(WIFI_SSID, WIFI_HASLO)
        for _ in range(50):  # ~25 s na probe
            if wlan.isconnected():
                print("[WIFI] Connected", wlan.ifconfig()[0])
                time.sleep_ms(300)
                return wlan
            time.sleep_ms(500)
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


pin_vib = Pin(PIN_VIB_GPIO, mode=Pin.IN)


def nagraj_audio(czas_s=CZAS_NAGRANIA_S, blok_probek=ROZMIAR_BLOKU_PROBEK):
    gc.collect()
    if I2S_CHANNEL not in (0, 1):
        raise ValueError("I2S_CHANNEL must be 0 or 1")
    chunk_frames = 128
    step = 8 * DECIMACJA
    if blok_probek % (chunk_frames // DECIMACJA):
        raise ValueError("Invalid audio block size")
    offset = I2S_CHANNEL * 4 + 2
    buf = bytearray(blok_probek * 2)
    chunk = bytearray(chunk_frames * 8)
    view = memoryview(chunk)
    audio = I2S(0, sck=Pin(PIN_I2S_SCK), ws=Pin(PIN_I2S_WS),
                sd=Pin(PIN_I2S_SD), mode=I2S.RX, bits=32,
                format=I2S.STEREO, rate=CZESTOTLIWOSC_I2S_HZ, ibuf=8192)
    print("[AUDIO] I2S start, blocks:", czas_s, "channel:", I2S_CHANNEL)
    try:
        for block in range(czas_s):
            idx = 0
            while idx < len(buf):
                pos = 0
                while pos < len(chunk):
                    n = audio.readinto(view[pos:])
                    if not n or n % 8 or n > len(chunk)-pos:
                        raise OSError("Invalid I2S read")
                    pos += n
                for i in range(offset, len(chunk), step):
                    buf[idx] = chunk[i]
                    buf[idx+1] = chunk[i+1]
                    idx += 2
            print("[AUDIO] Block", block+1, "/", czas_s)
            yield buf
    finally:
        audio.deinit()
        print("[AUDIO] I2S stopped")


def analizuj_sygnaly(vib_aktywny):
    N = 512
    B = 15
    INP = 32
    HID = 16
    TH = 0.84
    REQ = 2
    MN = (2.33041, 1.862249, 1.277732, 0.766236, 0.438646, 0.334615, 0.140322, -0.05325, -0.258494, -0.564463, -0.827131, -1.092074, -1.283409, -1.473083, -1.60918, 0.725765, 0.739235, 0.664465, 0.615682, 0.584126, 0.53152, 0.521938, 0.500388, 0.475254, 0.493085, 0.49285, 0.500509, 0.528777, 0.550158, 0.685384, 0.385582, -3.631901)
    IS = (0.396642, 0.532302, 0.735562, 0.840386, 0.918611, 0.863016, 1.050359, 1.131938, 1.10536, 1.039661, 0.994162, 0.850733, 0.758836, 0.73803, 0.64903, 2.08871, 2.303122, 2.54984, 2.79974, 2.97125, 3.110344, 2.815549, 2.944725, 2.927174, 2.562597, 2.350902, 2.139562, 1.988035, 1.940156, 1.713624, 1.359401, 0.529465)
    SC = (0.0103115, 0.0105673)
    BI = (-0.845143, -0.296848, 0.468891, 0.313998, 0.1661, 0.601917, 0.089784, 0.547218, 0.101929, 0.684029, 0.508327, -0.314188, 0.77284, 0.498411, 0.03797, 0.998465, 0.607969)
    WT = (
        b'\xdd,\x03%\x07\xfe\xe9\xeb\xfa\xa7\xf0#4\x01\xe4\xf4\xf1\x14\xfd\x10\xf5\xfb\x07\x01\x13\x06\x0f\xf9\xff\xed\xdcOU\xff\xea\x03\x06\xef\xfc\xee\xdd\x13\x1d\x11\xe7\xda\xe6\t\xfc\x00\xe9\x04\xf0\xf3\xe7\xe5\xe4\xd3\xf6\x02%+\x02\x8a\xf2\x07\x05\x0f\xda\x04\xcd\x11\xfe\x13\x14\xf6\x07\xfd\xfe)'
        b'\x18\xef\xf2\xf6\x06\xee\n\xdb\xf1\x12\xe5\x08\xf8\x02\x04\x19\xd9\xf9\x07*\x02\x0e\x0f\x14\xfa?\x1f=\x14\x05\x91\xff\xff\xee\xf5\xfd\x02\x03\x07\xf4\xec\x08\xf7\xf4\xcf\xe9\xf88\xea\xda\xe4\xea\xef\x13\xf2\xfb\x18\x1e \x1f\x14\x1c\x0b\x10\xfa\xfa\xff\xee\xf8\xf9\xff\xfd\n\x0e\xff\x02\xdd\xf3\x14\x1a'
        b'\xe9\r\xe3\xfe\xe0\xee\xfb\x02 \x02\x03\x12\x1e\x1d\t\xde\xdf\xf7\xf1\xf2\xfc\xff\xf7\x01\xef\xf6\x05\xf7\xeb\xe2\xd9\x1e\x04\x15\x14\x0e\xbc\xf6 \x00\xfe\x13\xeb\xf9\xf0\xfb\x05\xe4\xf1\x16\x18\x00\xf7\x10\x03\xf7\x1c\x06\x08\xee\xf4\xe8\x05\x00\x84\xe2\x08\x17\x08)\x00\x009\x05\xf8#:6:\x02'
        b'\x05\t\xfe\x04\xfd\xf5\xf6\xf5\xf2\t\xfa\xed\xdf\xfa"\xf9\xf8\x14\xf3\xf9\xfe\xf7\r\xff\x12\xf7\xfc\x07\x0e\t\x05\xf2\xee\xf5\x03\t\xf1\xf3\x12\x02\xe2\xf9\x0f\x11\x00\xfa\xed\x03\xa3\x13\x18\t\xf6\xf8\x0e\xfb\x1e\xfa\xff\x15,(\x18\x14\x02\x0e"\xf2\xfc\xfe\x0e\x17\x04\xfd\xfd\x18\x0f\x06\x00\xe6'
        b'\x00\n\xdc\xed\x13\xff\xee\xfc\x1a\x0b\x01\x1a\x11\x08\x06\t\xe4\xe7\x08\x06\x00\x02\xe2\xf3\xfa\xf6\xfd\x0c\xf8\x12\xec0\x7f\xd5\xd7\xc8\xe4\xdf\xfa\x14\x03\xef\t\x1f\xc2\xd6\x03(\x06\x01\x07\xfc\xf7\xfc\x04\xf2\xdf\xf6\xfb\xe4\x07\x02-\xcf\xee\xeb\xfd$\t\xec\xf3\x0c\x15\xf7\x12\xe0\x17\xfa\x01\xed'
        b'\x15\x1a\x01\x07\x1b\xd6\xe6\x01\x02*\x02\xed\xfe\xfd\xff\x12\xec\xf7\x06\x18\xeb\xd1%\x07\x08\xf9\x1f\x02\x16\x07\x0b\x04\r\x14\xe5\xf1\xd4\xfe\xf8\x05\xdf\xef \x00\xed\xed\xf7\x1c\x1a\xcb+\xec"\x1a\x10#\x11%\x02\xed\xb5\xce\x08\x05\xf4\xf8\xf9\x02\xff\xf9\x0e\xf5\xff\xf7\x05\x11\x1b$\xfc\x88'
        b'\xfc\x1d\xf2\xe4\xf0&\xfd\x12\x16\x14\xe9\xe0\n\xf5\x10\xfd\x1a\xf0\x08\xf6\r\x16\x00\xed\xf1\xef\xf0\xcc\xba\xf7\xdf \x97\xab>\xa1\xc0@A\x93&\xb7>\x88:<\x81F'
    )

    def _z(tc, sz):
        a = array(tc, range(sz))
        z = 0.0 if tc == 'f' else 0
        for i in range(sz):
            a[i] = z
        return a

    pcm = _z('h', N)
    re = _z('f', N)
    im = _z('f', N)
    hn = N // 2
    ct = _z('f', hn)
    st = _z('f', hn)
    hw = _z('f', N)
    rv = _z('H', N)
    for k in range(hn):
        ag = 2.0 * math.pi * k / N
        ct[k] = math.cos(ag)
        st[k] = -math.sin(ag)
    for i in range(N):
        hw[i] = 0.5 - 0.5 * math.cos(2.0 * math.pi * i / (N - 1))
    for i in range(1, N):
        rv[i] = (rv[i >> 1] >> 1) | ((i & 1) * hn)
    bins = (4, 9, 13, 19, 26, 34, 45, 57, 71, 88, 106, 127, 152, 178, 209, 244)
    fr = _z('f', 128)
    ft = _z('f', 32)
    xv = _z('f', INP)

    cur = 0
    vf = 0
    blks = 0
    pos = 0
    nsc = 0
    stk = 0
    mstk = 0
    msc = 0.0
    mcsc = 0.0
    imp = 0
    prms = None
    lend = None

    audio = nagraj_audio()
    try:
        for blk in audio:
            if len(blk) != 8000:
                raise ValueError("blk")
            ts = time.ticks_ms()
            if lend is not None and time.ticks_diff(ts, lend) - 1000 > 1500:
                cur = 0
                vf = 0
                stk = 0
            rsq = 0.0
            mxr = 0.0
            mnr = 1.0
            mxc = 0.0
            for f in range(4):
                bi = f * 2000
                sm = 0.0
                for i in range(N):
                    raw = blk[bi] | (blk[bi + 1] << 8)
                    bi += 2
                    sp = raw - 65536 if raw >= 32768 else raw
                    pcm[i] = sp
                    sm += sp
                mn = sm / float(N)
                msq = 0.0
                pk = 0.0
                for i in range(N):
                    v = float(pcm[i]) - mn
                    av = -v if v < 0.0 else v
                    if av > pk:
                        pk = av
                    msq += v * v
                    j = rv[i]
                    re[j] = v * hw[i]
                    im[j] = 0.0
                rp = math.sqrt(msq / float(N))
                nr = rp / 32768.0
                cr = pk / (rp + 1e-6)
                rsq += nr * nr
                if nr > mxr:
                    mxr = nr
                if nr < mnr:
                    mnr = nr
                if cr > mxc:
                    mxc = cr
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
                off = cur * 16
                ctr = 0.0
                for b in range(B):
                    a0 = bins[b]
                    a1 = bins[b + 1]
                    pw = 0.0
                    for k in range(a0, a1):
                        pw += re[k] * re[k] + im[k] * im[k]
                    vl = math.log(pw / (a1 - a0) + 1e-6)
                    ctr += vl
                    fr[off + b] = vl
                ctr /= 15.0
                for b in range(B):
                    ix = off + b
                    v = fr[ix] - ctr
                    fr[ix] = -10.0 if v < -10.0 else (10.0 if v > 10.0 else v)
                fr[off + B] = math.log(nr + 1e-7)
                cur = (cur + 1) & 7
                if vf < 8:
                    vf += 1

            blks += 1
            brms = math.sqrt(rsq * 0.25)
            if mxr >= 0.035:
                br = mnr if mnr > 1e-5 else 1e-5
                if prms is not None and prms < br:
                    br = prms if prms > 1e-5 else 1e-5
                if mxc >= 5.5 or (mxr / br) >= 3.0:
                    imp += 1
            prms = brms

            if vf == 8:
                for ch in range(16):
                    tot = 0.0
                    sq = 0.0
                    for k in range(8):
                        fv = fr[k * 16 + ch]
                        tot += fv
                        sq += fv * fv
                    mv = tot * 0.125
                    sv = math.sqrt(max(0.0, sq * 0.125 - mv * mv))
                    if ch < B:
                        ft[ch] = mv
                        ft[B + ch] = sv
                    else:
                        ft[30] = sv
                        ft[31] = mv
                for i in range(INP):
                    z = (ft[i] - MN[i]) * IS[i]
                    xv[i] = -6.0 if z < -6.0 else (6.0 if z > 6.0 else z)
                lg = 0.0
                sc0 = SC[0]
                for u in range(HID or 1):
                    wo = u * INP
                    ac = 0.0
                    for i in range(INP):
                        wb = WT[wo + i]
                        ac += xv[i] * (wb if wb < 128 else wb - 256)
                    vl = ac * sc0 + BI[u]
                    if HID:
                        if vl > 0.0:
                            wb2 = WT[HID * INP + u]
                            lg += vl * (wb2 if wb2 < 128 else wb2 - 256)
                    else:
                        lg = vl
                if HID:
                    lg = lg * SC[1] + BI[-1]
                lg = -30.0 if lg < -30.0 else (30.0 if lg > 30.0 else lg)
                sc = 1.0 / (1.0 + math.exp(-lg))
                nsc += 1
                if sc > msc:
                    msc = sc
                if sc >= TH:
                    pos += 1
                    stk += 1
                    if stk > mstk:
                        mstk = stk
                    if stk >= REQ and sc > mcsc:
                        mcsc = sc
                else:
                    stk = 0
            lend = time.ticks_ms()
    finally:
        audio.close()

    if blks == 0:
        raise RuntimeError("No audio")
    eng = mstk >= REQ
    czy_alarm = bool(eng)
    event_type = 1 if czy_alarm else 0
    if nsc == 0:
        confidence = 0
    elif not eng:
        r = msc / TH
        confidence = int(round((1.0 if r > 1.0 else r) * 40.0))
    else:
        rf = mcsc if mcsc > 0.0 else msc
        mg = (rf - TH) / max(1e-6, 1.0 - TH)
        mg = 0.0 if mg < 0.0 else (1.0 if mg > 1.0 else mg)
        cf = 55.0 + 25.0 * mg + 10.0 * (float(pos) / float(nsc))
        if imp > 0:
            cf += 5.0
        if vib_aktywny:
            cf += 5.0
        confidence = max(0, min(100, int(round(cf))))
    return czy_alarm, event_type, confidence


def _poczekaj_na_czujnik_lub_heartbeat(ostatni_hb_ms):
    uzbrojony = (pin_vib.value() == 0)
    if not uzbrojony:
        print("[LOOP] GPIO38 is HIGH on start — waiting for LOW before arming vibration trigger")
    else:
        print("[LOOP] Watching GPIO38 (no deepsleep)")

    while True:
        val = pin_vib.value()
        if not uzbrojony:
            if val == 0:
                uzbrojony = True
                print("[LOOP] GPIO38 returned to LOW — vibration trigger armed")
        elif val == 1:
            time.sleep_ms(30)
            if pin_vib.value() == 1:
                return "VIB", ostatni_hb_ms

        now = time.ticks_ms()
        if time.ticks_diff(now, ostatni_hb_ms) >= OKRES_HEARTBEAT_MS:
            return "HB", now

        time.sleep_ms(20)


def main():
    print("[START] Active loop (deepsleep disabled), min boot_id:", MIN_BOOT_ID)
    ostatni_hb = time.ticks_ms()
    try:
        nowy_id = nastepny_boot_id()
        print("[BOOT] boot_id:", nowy_id)
        ramka, info = ramka_boot(boot_id=nowy_id, bateria=88,
                                 firmware=FIRMWARE_VER, przyczyna=1)
        wyslij_bezpiecznie(ramka, info=info)
        ostatni_hb = time.ticks_ms()
    except Exception as e:
        print("[BOOT] Error:", e)

    while True:
        zdarzenie, ostatni_hb = _poczekaj_na_czujnik_lub_heartbeat(ostatni_hb)
        if zdarzenie == "VIB":
            print("[TRIGGER] VIBRATION GPIO38 (forced alarm test)")
            try:
                ramka, info = ramka_alarm(odczytaj_boot_id(), 88, pewnosc=90,
                                          czas_s=DOMYSLNY_CZAS_S, energia=DOMYSLNA_ENERGIA,
                                          zrodla=3, rodzaj=1)
                wyslij_bezpiecznie(ramka, info=info)
            except Exception as e:
                print("[ALARM] Error:", e)
            for _ in range(50):
                if pin_vib.value() == 0:
                    break
                time.sleep_ms(100)
        elif zdarzenie == "HB":
            print("[TIMER] HEARTBEAT")
            try:
                ramka, info = ramka_heartbeat(odczytaj_boot_id(), 88)
                wyslij_bezpiecznie(ramka, info=info)
            except Exception as e:
                print("[HEARTBEAT] Error:", e)

        gc.collect()
        print("[MEM] Free:", gc.mem_free())


if __name__ == "__main__":
    main()
