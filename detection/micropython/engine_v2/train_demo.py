"""Demo-mode model: recordings played through a small loudspeaker in a corridor.

Same features and MLP as the field model, trained on the v7 cache where a third of the CV
recordings are rendered through a loudspeaker (2nd-order high-pass 100-300 Hz) and a room
(RT60 0.4-1.5 s), plus synthetic mains hum / ventilation.  Speaker sessions get SPK_W times
the weight of the others.  Thresholds come from out-of-fold decisions on *speaker* negatives
(nature, weather, passing machines played through the same speaker), so they describe the demo.

    TG_SPK_W=3 TG_H=64 python train_demo.py            -> CV report
    TG_SPK_W=3 TG_H=64 python train_demo.py export     -> model_pokaz.json
"""

import json
import os
import sys
from pathlib import Path

import numpy as np

import cache
import features
import metrics
import train_eval as te

TAG = 'v7'
H = int(os.environ.get('TG_H', '64'))
SPK_W = float(os.environ.get('TG_SPK_W', '3'))
SEED = int(os.environ.get('TG_SEED', '11'))
FP_HIGH = float(os.environ.get('TG_FP_HIGH', '0.03'))   # demo: alarm at once
FP_SUSP = float(os.environ.get('TG_FP_SUSP', '0.20'))   # demo: suspicious, confirmed by a 2nd look after 15 s


def load():
    z = np.load(cache.devsim.DATA / 'cache' / ('sessions_%s.npz' % TAG))
    M = {k[2:]: z[k] for k in z.files if k.startswith('m_')}
    X = np.load(cache.devsim.DATA / 'cache' / ('sfeat_%s.npy' % TAG))     # (n, 90)
    assert X.shape == (len(M['cls']), len(features.NAMES))
    return X, M


def is_spk(M):
    return np.char.find(M['cls'].astype(str), '+spk') >= 0


class SpkMLP:
    """MLP whose sample weights are scaled up for loudspeaker sessions."""
    M = None

    def __init__(self):
        self.m = te.MLP(H=H, seed=SEED)

    def fit(self, X, y, w=None):
        return self.m.fit(X, y, w)

    def decision(self, X):
        return self.m.decision(X)


_BASE_WEIGHTS = te.class_weights


def weighted_class_weights(M, idx):
    w = _BASE_WEIGHTS(M, idx)
    s = is_spk(M)[idx]
    w[s] *= SPK_W
    return w / w.mean()


def spk_negatives(M):
    cv = ((M['src'] == 'esc50') | (M['src'] == 'soc2') | ((M['src'] == 'fsd') & (M['fold'] != '0')))
    return cv & is_spk(M) & (M['label'] == '0') & np.isin(M['kind'], ('forest', 'mech'))


def main(export=False):
    X, M = load()
    te.class_weights = weighted_class_weights          # cross_val uses it for every fold
    try:
        dec, _ = te.cross_val(X, M, SpkMLP)
    finally:
        te.class_weights = _BASE_WEIGHTS
    neg = spk_negatives(M)
    t_high = float(np.quantile(dec[neg], 1 - FP_HIGH))
    t_susp = float(np.quantile(dec[neg], 1 - FP_SUSP))
    y = M['label'] == '1'
    s = is_spk(M)
    cv = ((M['src'] == 'esc50') | (M['src'] == 'soc2') | (M['src'] == 'synth') | ((M['src'] == 'fsd') & (M['fold'] != '0')))
    print('==== demo model H=%d SPK_W=%g seed=%d  T_HIGH %.2f  T_SUSP %.2f  AUC spk %.3f  AUC all %.3f'
          % (H, SPK_W, SEED, t_high, t_susp, metrics.auc(dec[cv & s], y[cv & s]), metrics.auc(dec[cv], y[cv])))

    def row(nm, m):
        print('  %-30s n=%4d  susp %5.1f%%  high %5.1f%%' % (nm, m.sum(), 100 * (dec[m] >= t_susp).mean(), 100 * (dec[m] >= t_high).mean()))
    for sp, lab in ((True, 'speaker'), (False, 'direct')):
        k = cv & (s == sp)
        row('%s: machines soc2' % lab, k & y & (M['src'] == 'soc2'))
        row('%s: engines ESC+FSD' % lab, k & y & np.isin(M['src'], ('esc50', 'fsd')) & (M['kind'] == 'engine'))
        row('%s: NEG nature/weather' % lab, k & ~y & (M['kind'] == 'forest'))
        row('%s: NEG passing machines' % lab, k & ~y & (M['kind'] == 'mech'))
    row('synth hum/vent', cv & (M['src'] == 'synth'))
    np.save(cache.devsim.DATA / 'cache' / ('dec_pokaz_H%d_w%g_s%d.npy' % (H, SPK_W, SEED)), dec)
    if not export:
        return
    tr = np.where((cv | (M['src'] == 'ice')) & ~((M['kind'] == 'engine_mix') & np.isin(M['snr'], ('-3.0', '3.0'))))[0]
    m = te.MLP(H=H, seed=SEED).fit(X[tr], y[tr].astype(float), weighted_class_weights(M, tr))
    W1, B1, W2, B2 = m.P
    s1, s2 = float(np.abs(W1).max() / 127.0), float(np.abs(W2).max() / 127.0)
    mm = dict(MU=m.mu.tolist(), SD=m.sd.tolist(), W1=np.round(W1.T / s1).astype(int).reshape(-1).tolist(), S1=s1,
              B1=B1.tolist(), W2=np.round(W2 / s2).astype(int).tolist(), S2=s2, B2=float(B2[0]))
    out = dict(names=list(features.NAMES), models=[mm], T_HIGH=t_high, T_SUSP=t_susp,
               note='demo model (loudspeaker), MLP 90-%d-1, SPK_W %g; thresholds from OOF speaker negatives' % (H, SPK_W))
    Path(__file__).with_name('model_pokaz.json').write_text(json.dumps(out))
    print('saved model_pokaz.json')


if __name__ == '__main__':
    main(len(sys.argv) > 1 and sys.argv[1] == 'export')
