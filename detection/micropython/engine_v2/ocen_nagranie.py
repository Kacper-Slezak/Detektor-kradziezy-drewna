"""Score a session recorded on the board (ZAPIS_NAGRANIA = True in deploy/v2_pokaz_esp32/main.py).

    mpremote connect COM4 cp :nagranie.raw .
    python ocen_nagranie.py nagranie.raw [model_pokaz.json]

nagranie.raw: 1 s blocks of 4000 little-endian uint16 12-bit codes (0..4095), 4 kHz.
Prints level, clipping, energy per band and the logit (same features as the board, so the
logit should match the [POZIOM] line printed by the board within rounding).
"""
import json
import sys
from pathlib import Path

import numpy as np

import eval_corridor as ec
import features

path = Path(sys.argv[1])
model = json.loads(Path(sys.argv[2] if len(sys.argv) > 2 else Path(__file__).with_name('model_pokaz.json')).read_text())
c = np.frombuffer(path.read_bytes(), '<u2').astype(float)           # (nb*4000,)
nb = len(c) // 4000
assert nb >= 2, 'need at least 2 s'
c = c[:nb * 4000]
x = c - c.mean()
print('%s: %d s, codes %d..%d, mean %.0f' % (path.name, nb, c.min(), c.max(), c.mean()))
print('RMS %.0f codes (training 40..360), clipped %.2f%%' % (x.std(), 100 * ((c <= 0) | (c >= 4095)).mean()))
f = np.fft.rfftfreq(4000, 1 / 4000)
P = (np.abs(np.fft.rfft(x.reshape(nb, 4000) * np.hanning(4000), axis=1)) ** 2).sum(0)  # (2001,)
tot = P[f >= 20].sum()
for lo, hi in ((20, 60), (60, 250), (250, 500), (500, 1000), (1000, 2000)):
    print('  %4d-%4d Hz: %5.1f%% energy' % (lo, hi, 100 * P[(f >= lo) & (f < hi)].sum() / tot))
top = f[np.argsort(P * (f >= 20))[::-1][:5]]
print('  strongest bins [Hz]:', ', '.join('%.0f' % v for v in top))
lgs = [ec.logit(features.session_features(c[:k * 4000]), m) for m in model['models'] for k in (nb,)]
lg = float(np.mean(lgs))
print('logit %.2f  (T_SUSP %.2f, T_HIGH %.2f) -> %s' % (
    lg, model['T_SUSP'], model['T_HIGH'],
    'ALARM' if lg >= model['T_HIGH'] else 'suspicious' if lg >= model['T_SUSP'] else 'background'))
