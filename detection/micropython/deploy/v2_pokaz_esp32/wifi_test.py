# Wi-Fi diagnostics for the demo board (generic ESP32, MicroPython 1.29). Does not change main.py.
# Uses main.py from the board for credentials, server address and the real HEARTBEAT frame,
# so it tests exactly the production send path (V3 + AES -> POST /api/v1/ingest).
#
#   mpremote connect COM4 run wifi_test.py          (Ctrl+C stops it; summary every minute)
#   mpremote connect COM4 cp :wifi_log.txt .        (full log saved on the board)
#
# Every OKRES_S seconds: link state + RSSI, DNS time, TCP connect time; every HB_CO-th cycle
# a real heartbeat. After a failure it tries, in order: A) the same step again after 1 s,
# B) full Wi-Fi reset (disconnect, radio off/on, reconnect) and the step again. The log
# says which one fixed it; that decides what to change in main.py.
import gc
import time
import socket
import network

gc.collect()
import main as fw  # noqa: E402  (credentials, HOST/PORT, frames, wyslij_payload)

OKRES_S = 10          # seconds between cycles
HB_CO = 3             # real heartbeat every this many cycles (others: DNS + TCP only)
CZAS_MIN = 10         # stop after this many minutes
PLIK = "wifi_log.txt"

_log = None
S = {"cykle": 0, "ok": 0, "bledy": {}, "naprawa_A": 0, "naprawa_B": 0, "nienaprawione": 0,
     "rozlaczenia": 0, "laczenia_ms": [], "rssi": [], "hb_ok": 0, "hb_bad": 0}


def log(*a):
    line = "{:>7.1f}s ".format(time.ticks_ms() / 1000) + " ".join(str(x) for x in a)
    print(line)
    try:
        _log.write(line + "\n")
        _log.flush()
    except Exception:
        pass


def blad(etap, e):
    k = "{}:{}".format(etap, (e.args[0] if getattr(e, "args", None) else type(e).__name__))
    S["bledy"][k] = S["bledy"].get(k, 0) + 1
    return k


def rssi(wlan):
    try:
        return wlan.status("rssi")
    except Exception:
        return None


def skan(wlan):
    try:
        sieci = wlan.scan()
    except Exception as e:
        log("[SCAN] error:", e)
        return
    log("[SCAN] {} networks (2.4 GHz only - ESP32 does not see 5 GHz)".format(len(sieci)))
    znal = False
    for n in sorted(sieci, key=lambda n: -n[3])[:8]:
        try:
            ssid = n[0].decode()
        except Exception:
            ssid = repr(n[0])
        mark = "  <== target" if ssid == fw.WIFI_SSID else ""
        znal = znal or bool(mark)
        log("[SCAN]   ch={:>2} rssi={:>4} auth={} '{}'{}".format(n[2], n[3], n[4], ssid, mark))
    if not znal:
        log("[SCAN] !!! '{}' not visible: hotspot off, 5 GHz only, or too far".format(fw.WIFI_SSID))


def polacz(wlan, pelny_reset=False):
    """Connect and measure; returns ms or raises."""
    if pelny_reset:
        try:
            wlan.disconnect()
        except Exception:
            pass
        wlan.active(False)
        time.sleep_ms(300)
        wlan.active(True)
        time.sleep_ms(500)
        try:
            wlan.config(pm=wlan.PM_NONE)
        except Exception:
            pass
    if wlan.isconnected():
        return 0
    t0 = time.ticks_ms()
    wlan.connect(fw.WIFI_SSID, fw.WIFI_HASLO)
    while time.ticks_diff(time.ticks_ms(), t0) < 20000:
        if wlan.isconnected():
            ms = time.ticks_diff(time.ticks_ms(), t0)
            S["laczenia_ms"].append(ms)
            log("[WIFI] connected in {} ms, ip={} rssi={}".format(ms, wlan.ifconfig()[0], rssi(wlan)))
            return ms
        time.sleep_ms(200)
    raise OSError("connect timeout status={}".format(wlan.status()))


def dns_tcp():
    """(dns_ms, tcp_ms) to the backend; raises on failure."""
    t0 = time.ticks_ms()
    addr = socket.getaddrinfo(fw.HOST, fw.PORT)[0][-1]
    t1 = time.ticks_ms()
    s = socket.socket()
    try:
        s.settimeout(10)
        s.connect(addr)
    finally:
        s.close()
    return time.ticks_diff(t1, t0), time.ticks_diff(time.ticks_ms(), t1)


def heartbeat():
    ramka, info = fw.ramka_heartbeat(fw.odczytaj_boot_id(), 88, odrzucone=0)
    t0 = time.ticks_ms()
    ok = fw.wyslij_payload(ramka, info=info)
    return ok, time.ticks_diff(time.ticks_ms(), t0)


def krok(wlan, nazwa, f):
    """Run f(); on failure try A (retry after 1 s) then B (full reset + retry)."""
    try:
        return f()
    except Exception as e:
        k = blad(nazwa, e)
        log("[FAIL] {} -> {} | isconnected={} status={} rssi={}".format(
            nazwa, k, wlan.isconnected(), wlan.status(), rssi(wlan)))
    time.sleep_ms(1000)
    try:
        polacz(wlan)
        r = f()
        S["naprawa_A"] += 1
        log("[FIX A] retry after 1 s worked")
        return r
    except Exception as e:
        log("[FIX A] failed:", blad(nazwa + "_A", e))
    try:
        polacz(wlan, pelny_reset=True)
        r = f()
        S["naprawa_B"] += 1
        log("[FIX B] full Wi-Fi reset worked")
        return r
    except Exception as e:
        S["nienaprawione"] += 1
        log("[FIX B] failed:", blad(nazwa + "_B", e))
    return None


def podsumowanie():
    r = [x for x in S["rssi"] if x is not None]
    lm = S["laczenia_ms"]
    log("===== SUMMARY after {} cycles =====".format(S["cykle"]))
    log("ok cycles {} | heartbeat ok {} bad {} | link drops seen {}".format(
        S["ok"], S["hb_ok"], S["hb_bad"], S["rozlaczenia"]))
    log("fixed by A (retry) {} | by B (full reset) {} | not fixed {}".format(
        S["naprawa_A"], S["naprawa_B"], S["nienaprawione"]))
    if r:
        log("rssi min {} avg {:.0f} max {} dBm (below -75: weak)".format(min(r), sum(r) / len(r), max(r)))
    if lm:
        log("connects {} | time min {} max {} ms".format(len(lm), min(lm), max(lm)))
    log("errors:", S["bledy"] if S["bledy"] else "none")


def run():
    global _log
    try:
        _log = open(PLIK, "a")
    except Exception:
        _log = None
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    try:
        wlan.config(pm=wlan.PM_NONE)
    except Exception:
        pass
    log("===== WIFI TEST ssid='{}' server={}:{} every {} s, heartbeat every {} cycles, {} min =====".format(
        fw.WIFI_SSID, fw.HOST, fw.PORT, OKRES_S, HB_CO, CZAS_MIN))
    skan(wlan)
    krok(wlan, "connect", lambda: polacz(wlan, pelny_reset=True))
    koniec = time.ticks_add(time.ticks_ms(), CZAS_MIN * 60000)
    ostatnie_pods = time.ticks_ms()
    try:
        while time.ticks_diff(koniec, time.ticks_ms()) > 0:
            S["cykle"] += 1
            t0 = time.ticks_ms()
            if not wlan.isconnected():
                S["rozlaczenia"] += 1
                log("[LINK] !!! not connected, status={}".format(wlan.status()))
            r = rssi(wlan)
            S["rssi"].append(r)
            wynik = krok(wlan, "dns_tcp", dns_tcp)
            linia = "[{:>3}] rssi={} ".format(S["cykle"], r)
            if wynik is not None:
                linia += "dns={} ms tcp={} ms".format(wynik[0], wynik[1])
            if S["cykle"] % HB_CO == 0:
                hb = krok(wlan, "heartbeat", heartbeat)
                if hb is not None and hb[0]:
                    S["hb_ok"] += 1
                    linia += " | heartbeat 201 in {} ms".format(hb[1])
                else:
                    S["hb_bad"] += 1
                    linia += " | heartbeat FAILED"
            if wynik is not None:
                S["ok"] += 1
            log(linia + " | free {}".format(gc.mem_free()))
            gc.collect()
            if time.ticks_diff(time.ticks_ms(), ostatnie_pods) >= 60000:
                podsumowanie()
                ostatnie_pods = time.ticks_ms()
            reszta = OKRES_S * 1000 - time.ticks_diff(time.ticks_ms(), t0)
            if reszta > 0:
                time.sleep_ms(reszta)
    except KeyboardInterrupt:
        log("stopped by Ctrl+C")
    podsumowanie()
    if _log:
        _log.close()


run()
