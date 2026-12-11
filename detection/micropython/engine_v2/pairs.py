"""Pairs (engine + background, background alone) for ranking loss and paired metrics.

A mixture session in the cache is engine item E plus background clip B (cache.all_items).
The cache stores only B's class, so the background path is recovered by rebuilding the item
list (deterministic, seed 2026) and matching rows on (path, start, snr, background class, level).
The partner is the cached session of B alone at the same level (label 0, no hum overlay).

    python pairs.py v5      -> $TG_DATA/cache/pairs_v5.npy, int array (n_pairs, 2): mix row, bg row
"""

import sys

import numpy as np

import cache


def build(tag='v5'):
    z = np.load(cache.devsim.DATA / 'cache' / ('sessions_%s.npz' % tag))
    M = {k[2:]: z[k] for k in z.files if k.startswith('m_')}
    bgpath = {}
    for it in cache.all_items(tag):
        if it.get('kind') == 'engine_mix' and it['bg'][0] != 'synth':
            key = (str(it['path']), str(it['start']), str(it['snr']), str(it['bg'][1]))
            bgpath[key] = it['bg'][0]
    alone = {}
    for i in np.where((M['label'] == '0') & (M['kind'] != 'engine_mix'))[0]:
        if '+hum' in M['cls'][i] or '+spk' in M['cls'][i]:
            continue
        alone.setdefault((M['path'][i], M['level'][i]), i)
    out, miss = [], 0
    for i in np.where(M['kind'] == 'engine_mix')[0]:
        key = (M['path'][i], M['start'][i], M['snr'][i], M['bg'][i])
        if key not in bgpath:
            continue                                   # synthetic background (ICE)
        j = alone.get((bgpath[key], M['level'][i]))
        if j is None:
            miss += 1
            continue
        out.append((i, j))
    P = np.array(out, dtype=np.int64)                  # (n_pairs, 2)
    assert (M['fold'][P[:, 0]] == M['fold'][P[:, 1]]).mean() > 0.95 or tag not in ('v5', 'v7')
    np.save(cache.devsim.DATA / 'cache' / ('pairs_%s.npy' % tag), P)
    print('pairs', len(P), 'unmatched', miss, 'same fold %.3f' % (M['fold'][P[:, 0]] == M['fold'][P[:, 1]]).mean())
    return P


def load(tag='v5'):
    return np.load(cache.devsim.DATA / 'cache' / ('pairs_%s.npy' % tag))


STORMY_BG = ('rain', 'wind', 'thunderstorm', 'fsd_Rain', 'fsd_Raindrop', 'fsd_Wind', 'fsd_Thunderstorm', 'fsd_Thunder')


def report(dec, M, P, t_susp, title=''):
    """Paired metrics on out-of-fold decisions: does the engine raise the score above its own background?"""
    i, j = P[:, 0], P[:, 1]
    d = dec[i] - dec[j]                                # (n_pairs,) logit added by the engine
    storm = np.isin(M['bg'][i], STORMY_BG)
    print('--- pairs %s (n=%d)' % (title, len(P)))
    print('%-22s %5s %8s %9s %10s %10s' % ('group', 'n', 'win %', 'med gain', 'mix>=TS %', 'bg>=TS %'))
    for snr in ('6.0', '3.0', '0.0', '-3.0'):
        for nm, msk in (('nature/weather', ~storm), ('storm/rain/wind', storm)):
            m = (M['snr'][i] == snr) & msk
            if m.sum() < 10:
                continue
            print('%-22s %5d %7.1f%% %9.2f %9.1f%% %9.1f%%' % ('%s dB %s' % (snr, nm), m.sum(), 100 * (d[m] > 0).mean(),
                  np.median(d[m]), 100 * (dec[i][m] >= t_susp).mean(), 100 * (dec[j][m] >= t_susp).mean()))
    print('ALL win %.1f%%  median gain %.2f' % (100 * (d > 0).mean(), np.median(d)))
    return float((d > 0).mean())


if __name__ == '__main__':
    build(sys.argv[1] if len(sys.argv) > 1 else 'v5')
