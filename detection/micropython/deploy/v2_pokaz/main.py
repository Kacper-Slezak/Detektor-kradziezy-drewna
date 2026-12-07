import machine
from machine import Pin, ADC
from network import WLAN
import usocket as socket
import time
import ubinascii
import struct
import gc

try:
    import pycom
except ImportError:
    pycom = None

try:
    pycom.heartbeat(False)
except Exception:
    pass

WIFI_SSID = "TWOJE_SSID"
WIFI_HASLO = "TWOJE_HASLO"
API_URL = "http://srv18.mikr.us:20376"
DEVICE_ID = "70B3D57ED00D0009"
INGEST_KEY = ""

PIN_MIKROFON_ID = 32
PIN_MIKROFON_ADC_ID = 39
PIN_DRGANIA_ID = 33
CZAS_SNU_SZTYWNEGO_MS = 600000
FIRMWARE_VER = 3

CZAS_NAGRANIA_S = 10
CZESTOTLIWOSC_HZ = 4000
ROZMIAR_BLOKU_PROBEK = 4000
DOMYSLNY_CZAS_S = 1
DOMYSLNA_ENERGIA = 120

PROTO_VERSION = 2
MSG_ALARM = 1
MSG_HEARTBEAT = 2
MSG_BOOT = 3


def rozbierz_url(url):
    if not url.startswith("http://"):
        raise ValueError("API_URL")
    r = url[7:]
    i = r.find("/")
    a, p = (r, "") if i < 0 else (r[:i], r[i:].rstrip("/"))
    j = a.find(":")
    return (a, 80, p) if j < 0 else (a[:j], int(a[j + 1:]), p)


HOST, PORT, PREFIKS = rozbierz_url(API_URL)


def polacz_wifi():
    wlan = WLAN(mode=WLAN.STA)
    if wlan.isconnected():
        return
    wlan.connect(WIFI_SSID, auth=(WLAN.WPA2, WIFI_HASLO), timeout=10000)
    for _ in range(20):
        if wlan.isconnected():
            return
        time.sleep(0.5)
    raise OSError("WiFi timeout")


def odchunkuj(t):
    w = b""
    while True:
        j = t.find(b"\r\n")
        if j < 0:
            return w
        try:
            n = int(t[:j].split(b";")[0], 16)
        except ValueError:
            return w
        if n == 0:
            return w
        w += t[j + 2:j + 2 + n]
        t = t[j + 2 + n + 2:]


def wyslij_payload(ramka):
    hx = ubinascii.hexlify(ramka).decode()
    body = '{"device": "' + DEVICE_ID + '", "payload_hex": "' + hx + '"}'
    h = HOST if PORT == 80 else HOST + ":" + str(PORT)
    req = (
        "POST " + PREFIKS + "/api/v1/ingest HTTP/1.1\r\nHost: " + h
        + "\r\nUser-Agent: detektor-lopy\r\nConnection: close"
        + "\r\nContent-Type: application/json\r\nX-Ingest-Key: " + INGEST_KEY
        + "\r\nContent-Length: " + str(len(body)) + "\r\n\r\n" + body
    )
    addr = socket.getaddrinfo(HOST, PORT)[0][-1]
    s = socket.socket()
    s.settimeout(15)
    try:
        s.connect(addr)
        d = req.encode()
        while d:
            n = s.send(d)
            if not n:
                raise OSError("send")
            d = d[n:]
        resp = b""
        while True:
            c = s.recv(512)
            if not c:
                break
            resp += c
    finally:
        try:
            s.close()
        except Exception:
            pass
    i = resp.find(b"\r\n\r\n")
    if i < 0:
        return False
    hdr, tr = resp[:i], resp[i + 4:]
    parts = hdr.split(b"\r\n", 1)[0].split(b" ")
    if len(parts) < 2:
        return False
    try:
        kod = int(parts[1])
    except ValueError:
        return False
    if b"transfer-encoding: chunked" in hdr.lower():
        tr = odchunkuj(tr)
    print("TX:", kod)
    return 200 <= kod < 300


def inicjalizuj_pin(pid):
    try:
        return Pin(pid, mode=Pin.IN, pull=Pin.PULL_DOWN)
    except ValueError:
        return Pin(pid, mode=Pin.IN, pull=None)


try:
    pin_mic = inicjalizuj_pin(PIN_MIKROFON_ID)
    pin_vib = inicjalizuj_pin(PIN_DRGANIA_ID)
except Exception as e:
    print("Pin err:", e)
    pin_mic = None
    pin_vib = None


def nagraj_audio(pin_id=PIN_MIKROFON_ADC_ID, czas_s=CZAS_NAGRANIA_S,
                 fs_hz=CZESTOTLIWOSC_HZ, blok_probek=ROZMIAR_BLOKU_PROBEK):
    gc.collect()
    nb = (czas_s * fs_hz) // blok_probek
    okres = 1000000 // fs_hz
    adc = ADC(Pin(pin_id))
    adc.atten(ADC.ATTN_11DB)
    adc.width(ADC.WIDTH_12BIT)
    apin = adc.read
    buf = bytearray(blok_probek * 2)
    for _ in range(nb):
        tn = time.ticks_us()
        idx = 0
        for _ in range(blok_probek):
            v = apin()
            buf[idx] = v & 0xFF
            buf[idx + 1] = (v >> 8) & 0xFF
            idx += 2
            tn = time.ticks_add(tn, okres)
            while time.ticks_diff(tn, time.ticks_us()) > 0:
                pass
        yield buf


import math
from array import array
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
def _zeros(tc, n):
    a = array(tc, range(n))
    z = 0.0 if tc == 'f' else 0
    for i in range(n):
        a[i] = z
    return a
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
        self.P = _zeros('f', V2_HALF + 1)          # Welch power of the current block
        self.p1 = _zeros('f', V2_HALF + 1)         # power of one frame
        self.L = _zeros('f', V2_HALF + 1)          # log power scratch
        self.W = _zeros('f', V2_HALF + 1)          # whitened log spectrum, current block
        self.Wp = _zeros('f', V2_HALF + 1)         # previous block
        self.Wpp = _zeros('f', V2_LO1)             # block before previous (LO only)
        self.per = _zeros('B', V2_LO1 - V2_LO0)    # bin above V2_LINE in every block so far
        self.tb2 = 0.0
        self.tbm = 0.0
        self.wf = _zeros('f', 4 * (V2_LO1 - V2_LO0))  # whitened LO of 4 frames
        self.Wsum = _zeros('f', V2_HI1 - V2_LO0)   # sum over blocks of W[4..243]
        self.B = _zeros('f', 15 * V2_MAXB)         # band shape per block
        self.sc = _zeros('f', 5 * V2_MAXB)         # harm, flat, env, lowhi, tf_lo per block
        self.lv = _zeros('f', V2_MAXB)             # log block RMS
        self.imp = 0.0
        self.frr = 0.0
        self.e = _zeros('f', 124)
        self.fbp = _zeros('f', 15)                 # previous frame band logs
        self.fbc = _zeros('f', 15)                 # current frame band logs
        self.md1 = _zeros('f', 15)                 # sum of d, d^2 per band
        self.md2 = _zeros('f', 15)
        self.mr1 = _zeros('f', 15)                 # sum of rel, rel^2 per band
        self.mr2 = _zeros('f', 15)
        self.mrs = _zeros('f', 15)                 # shift (first frame) for stable variance
        self.mls = 0.0
        self.mda = 0.0
        self.ml1 = 0.0
        self.ml2 = 0.0
        self.nf = 0
        self.es = _zeros('f', 124)                 # sorted copy for the median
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


V2_T_HIGH = 2.0175
V2_T_SUSP = -1.0763
V2_TRYB_POKAZ = False           # True for the corridor demo: short confirm and lock-out
V2_CONFIRM_SLEEP_MS = 15000 if V2_TRYB_POKAZ else 120000   # 2nd look: machine still there?
V2_PO_ALARMIE_MS = 60000 if V2_TRYB_POKAZ else CZAS_SNU_SZTYWNEGO_MS
V2_NVS_KEY = "v2_conf"
V2_MODELS = (
    dict(MU=(0.0829001, 0.361223, 0.632654, 0.680167, 0.585609, 0.423948, 0.297029, 0.17188, 0.025602, -0.169954, -0.335873, -0.480564, -0.639751, -0.75689, -0.87798, 0.629918, 0.614105, 0.557009, 0.527941, 0.505688, 0.461679, 0.452478, 0.435247, 0.443642, 0.450444, 0.458874, 0.46392, 0.479845, 0.497166, 0.504501, 0.370258, 0.0627584, 0.470496, 0.100559, -0.152277, 0.356088, -0.718512, 0.659103, 0.219527, 0.0983926, 0.378311, 0.154404, 0.655408, 0.716665, 5.82163, 5.06526, 1.85935, 0.34385, 0.246328, 0.0807123, 0.510866, 0.446997, 1.52331, 4.81682, 2.74484, 1.02338, 404.003, 0.20716, 1.36322, 1.44898, 1.36103, 1.35857, 1.3712, 1.36654, 1.39665, 1.41387, 1.43374, 1.44084, 1.44122, 1.43057, 1.43167, 1.41104, 1.39252, 0.904085, 0.898628, 0.805424, 0.758674, 0.725745, 0.657563, 0.639691, 0.616193, 0.612607, 0.620185, 0.625392, 0.6269, 0.644273, 0.658539, 0.669885, 1.04947, 1.24855,), SD=(1.89599, 1.62558, 1.46165, 1.29765, 1.12336, 0.95613, 0.900688, 0.858373, 0.865149, 0.929205, 1.04466, 1.13692, 1.20381, 1.27477, 1.35264, 0.427423, 0.395512, 0.373907, 0.350577, 0.345, 0.319365, 0.329396, 0.327047, 0.354531, 0.362664, 0.36992, 0.36766, 0.381508, 0.40143, 0.408141, 0.115237, 0.0375316, 0.22173, 0.0762329, 0.649251, 0.273011, 1.84054, 0.552557, 0.210568, 0.0495468, 0.269935, 0.18719, 0.164899, 0.279883, 5.74762, 11.2139, 4.42638, 0.274079, 0.232923, 0.0878854, 0.565659, 0.498444, 1.47117, 7.65719, 8.30552, 1.81849, 468.205, 0.17694, 0.840711, 0.864877, 0.884363, 0.89827, 0.909272, 0.943296, 0.997293, 1.03075, 1.04744, 1.0528, 1.08312, 1.09072, 1.09098, 1.08484, 1.0914, 0.407013, 0.374423, 0.352212, 0.324869, 0.318718, 0.301072, 0.317821, 0.324948, 0.34243, 0.344267, 0.361224, 0.367794, 0.374834, 0.393106, 0.405224, 0.688288, 1.0232,), W1=ubinascii.a2b_base64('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'), S1=0.00455821, B1=(-0.0317925, -0.0600658, -0.179374, -0.191209, 0.118755, -0.161357, -0.166199, 0.0784991, -0.282943, -0.406031, -0.141273, -0.343843, -0.441744, 0.213934, 0.00237953, -0.217341, 0.0455441, -0.0600918, 0.325391, -0.400734, 0.19012, -0.235445, -0.131073, -0.0328113, -0.110143, 0.255371, 0.11032, -0.342636, 0.00254537, 0.198998, -0.590541, -0.181406, 0.0495929, -0.227711, -0.0223067, -0.130091, -0.369352, 0.0705197, 0.0961805, -0.163985, 0.29439, -0.217962, -0.362641, 0.0126627, -0.117232, -0.969308, -0.852729, -0.0942918, -0.0503758, -0.0538902, 0.235403, 0.376842, -0.0161753, -0.00652346, -0.663324, 0.0252023, 0.167653, 0.00472063, 0.361006, -0.164669, -0.221972, 0.192224, 0.420019, -0.0188862,), W2=ubinascii.a2b_base64('apNJkJhRaVW0WrCfvVqSVY2fxJeMU2Cup2KJlalwmaeyplmqqbJnWkqmt7tJvI6rWDSWgV8+k3lXiHmDnVtqHw=='), S2=0.0113666, B2=0.00887522),
)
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


def _nvs_inc(k, skip_zero=False):
    try:
        v = pycom.nvs_get(k)
        v = 0 if v is None else v
    except (ValueError, OSError):
        v = 0
    v = (v + 1) & 0xFFFF
    if skip_zero and v == 0:
        v = 1
    try:
        pycom.nvs_set(k, v)
    except Exception:
        pass
    return v


def _naglowek(mt):
    return struct.pack(">BH", ((PROTO_VERSION & 0x0F) << 4) | (mt & 0x0F), _nvs_inc("pkt_cnt"))


def przygotuj_ramke_alarm(event_type=1, confidence=100, battery_pct=100,
                          source_bits=0, duration_s=DOMYSLNY_CZAS_S, energy=DOMYSLNA_ENERGIA):
    return _naglowek(MSG_ALARM) + struct.pack(
        ">BBBHBB",
        max(0, min(255, int(event_type))),
        max(0, min(255, int(source_bits))),
        max(0, min(100, int(confidence))),
        max(0, min(65535, int(duration_s))),
        max(0, min(255, int(energy))),
        max(0, min(100, int(battery_pct))),
    )


def przygotuj_ramke_heartbeat(battery_pct=100, rejected_events=0, flags=0):
    return _naglowek(MSG_HEARTBEAT) + struct.pack(
        ">BBB",
        max(0, min(100, int(battery_pct))),
        max(0, min(255, int(rejected_events))),
        max(0, min(255, int(flags))),
    )


def przygotuj_ramke_boot(boot_id, firmware_version=FIRMWARE_VER, reset_reason=1, battery_pct=100):
    return _naglowek(MSG_BOOT) + struct.pack(
        ">BBBH", firmware_version, reset_reason, max(0, min(100, int(battery_pct))), boot_id
    )


def idz_spac_na_sztywno(czas_ms):
    try:
        machine.pin_sleep_wakeup(None, machine.WAKEUP_ANY_HIGH, False)
    except Exception:
        try:
            machine.pin_sleep_wakeup([], machine.WAKEUP_ANY_HIGH, False)
        except Exception:
            pass
    print("Sleep: timer ms", czas_ms)
    time.sleep(0.05)
    machine.deepsleep(czas_ms)


def idz_spac_na_czujniki():
    for _ in range(20):
        if not ((pin_mic and pin_mic.value() == 1) or (pin_vib and pin_vib.value() == 1)):
            break
        time.sleep(0.1)
    if (pin_mic and pin_mic.value() == 1) or (pin_vib and pin_vib.value() == 1):
        print("Sensor stuck HIGH")
        idz_spac_na_sztywno(CZAS_SNU_SZTYWNEGO_MS)
        return
    bez = ("P13", "P14", "P15", "P16", "P17", "P18")
    pull = (PIN_MIKROFON_ID not in bez) and (PIN_DRGANIA_ID not in bez)
    try:
        machine.pin_sleep_wakeup([PIN_MIKROFON_ID, PIN_DRGANIA_ID], mode=machine.WAKEUP_ANY_HIGH, enable_pull=pull)
    except Exception as e:
        print("Wake cfg err:", e)
        idz_spac_na_sztywno(CZAS_SNU_SZTYWNEGO_MS)
        return
    print("Sleep: GPIO P19/P20")
    time.sleep(0.05)
    machine.deepsleep()


def _v2_nvs_get(k):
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


if __name__ == "__main__":
    print("Detection test started")

    while True:
        gc.collect()
        print("\nFree RAM:", gc.mem_free(), "bytes")
        print("Recording and analyzing...")

        start = time.ticks_ms()

        try:
            vib = pin_vib is not None and pin_vib.value() == 1
            print("Vibration:", vib)

            alarm, event_type, confidence = analizuj_sygnaly(True, vib)

            logit = V2_OSTATNI[0]
            suspicious = V2_OSTATNI[1]

            if alarm:
                result = "ENGINE"
            elif suspicious:
                result = "SUSPICIOUS"
            else:
                result = "BACKGROUND"

            print("----------------------------")
            print("Result:", result)
            print("Alarm:", alarm)
            print("Confidence:", confidence)
            print("Logit:", logit)
            print("Suspicious:", suspicious)
            print("Duration:", time.ticks_diff(time.ticks_ms(), start), "ms")
            print("----------------------------")

        except Exception as e:
            print("Detection error:", e)
            break

        gc.collect()
        time.sleep(2)
    
