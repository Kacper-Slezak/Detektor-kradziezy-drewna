"""Demo model v2: the demo model's training set plus people/music as negatives and board
recordings of the demo engine sound as positives (deliberately fitted to the demo setup).

Inputs
  $TG_DATA/cache/sessions_v7.npz, sfeat_v7.npy     base sessions (see train_demo.py)
  $TG_DATA/cache/people_feats.npz                   FSD50K eval speech/crowd/singing/music, 10 s
  board WAVs (16 kHz mono, recorded by the board's INMP441): TG_BOARD="a.wav:1:28,b.wav:0:30"
      path:engine_start_s:engine_end_s; seconds after engine_end_s + 2 are the quiet room.
  demo engine files played from the speaker: TG_SPK_POS="a.wav,b.wav" -> rendered through the
      simulated speaker + room (eval_corridor), first 2/3 train, last 1/3 holdout.
Holdouts (never trained): 25% of people clips, the last third of every board engine part,
FSD fold 0 and the external `soc` recordings.

    TG_BOARD=... python train_demo_people.py            -> report
    TG_BOARD=... python train_demo_people.py export     -> model_pokaz2.json
"""
import json
import os
import sys
import wave
from pathlib import Path

import numpy as np

import cache
import features
import train_demo as td
import train_eval as te

H, SEED = 64, 11
W_PEOPLE = float(os.environ.get('TG_W_PEOPLE', '0.3'))   # share of total weight for people/music
W_BOARD = float(os.environ.get('TG_W_BOARD', '0.15'))    # share of total weight for board engine
W_SPKPOS = float(os.environ.get('TG_W_SPKPOS', '0.3'))   # share of total weight for demo engine files


def spk_sessions(path, rng, n_tr=80, n_te=30):
    """10 s device sessions of one engine file through the simulated speaker and room."""
    import devsim
    import eval_corridor as ec
    x, fs = devsim.read_wav(path)
    fsim = ec.FS_SIM
    idx = np.clip(np.round(np.arange(int(len(x) * fsim / fs)) * fs / fsim).astype(int), 0, len(x) - 1)
    x = x[idx]                                                                   # (n,) at FS_SIM
    cut = 2 * len(x) // 3
    parts = {'tr': x[:cut], 'te': x[cut:]}

    def one(part):
        part = np.tile(part, -(-11 * fsim // len(part)))
        a = rng.integers(0, len(part) - 11 * fsim + 1)
        y = ec.speaker_room(part[a:a + 11 * fsim], fsim, rng.uniform(100, 300), rng)
        if rng.random() < 0.5:
            b = ec.corridor_noise(len(y), fsim, rng, 'vent')
            y = y + b * y.std() * 10 ** (-rng.uniform(10, 25) / 20)
        y = devsim.highpass(y, fsim)
        c = devsim.to_adc(devsim.decimate_no_filter(y, fsim, jitter_us=2.0, rng=rng), rng.uniform(40, 300), rng)
        return features.session_features(c[:40000])
    return {'tr': np.array([one(parts['tr']) for _ in range(n_tr)]),
            'te': np.array([one(parts['te']) for _ in range(n_te)])}


def board_sessions(path, a, b, rng, n_tr=60, n_te=30):
    """Board-like 10 s sessions: 1 s blocks every ~3 s (compute gap), looping inside a pool."""
    with wave.open(path) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), '<i2').astype(np.int64)    # (n,) 16 kHz
    c = np.clip((x[::4] >> 4) + 2048, 0, 4095).astype(float)                    # (n/4,) 12-bit codes
    nb = len(c) // 4000
    cut = a + 2 * (b - a) // 3
    pools = {'tr': list(range(a, cut)), 'te': list(range(cut, b))}
    quiet = list(range(min(b + 2, nb), nb))

    def sess(pool):
        st = rng.integers(len(pool))
        step = rng.integers(2, 5)
        return features.session_features(np.concatenate([c[pool[(st + i * step) % len(pool)] * 4000:
                                                            (pool[(st + i * step) % len(pool)] + 1) * 4000] for i in range(10)]))
    out = {'tr': np.array([sess(pools['tr']) for _ in range(n_tr)]),
           'te': np.array([sess(pools['te']) for _ in range(n_te)])}
    out['quiet'] = np.array([sess(quiet) for _ in range(20)]) if len(quiet) >= 3 else np.zeros((0, len(features.NAMES)))
    return out


def main(export=False):
    rng = np.random.default_rng(SEED)
    X, M = td.load()                                                             # (n, 90)
    y = (M['label'] == '1').astype(float)
    cv = ((M['src'] == 'esc50') | (M['src'] == 'soc2') | (M['src'] == 'synth') | ((M['src'] == 'fsd') & (M['fold'] != '0')))
    tr = np.where((cv | (M['src'] == 'ice')) & ~((M['kind'] == 'engine_mix') & np.isin(M['snr'], ('-3.0', '3.0'))))[0]
    w0 = td.weighted_class_weights(M, tr)                                        # mean 1
    z = np.load(cache.devsim.DATA / 'cache' / 'people_feats.npz')
    P, grp = z['X'], z['meta'][:, 1]
    hold = rng.random(len(P)) < 0.25
    B = {'tr': [], 'te': [], 'quiet': []}
    for spec in [s for s in os.environ.get('TG_BOARD', '').split(',') if s]:
        p, a, b = spec.rsplit(':', 2)
        for k, v in board_sessions(p, int(a), int(b), rng).items():
            B[k].append(v)
    B = {k: np.concatenate(v) if v else np.zeros((0, X.shape[1])) for k, v in B.items()}
    SP = {}
    for p in [s for s in os.environ.get('TG_SPK_POS', '').split(',') if s]:
        SP[Path(p).stem] = spk_sessions(p, rng)
    SPtr = np.concatenate([v['tr'] for v in SP.values()]) if SP else np.zeros((0, X.shape[1]))
    tot = w0.sum()
    Xtr = np.concatenate([X[tr], P[~hold], B['tr'], B['quiet'], SPtr])
    ytr = np.concatenate([y[tr], np.zeros((~hold).sum()), np.ones(len(B['tr'])), np.zeros(len(B['quiet'])),
                          np.ones(len(SPtr))])
    wtr = np.concatenate([w0, np.full((~hold).sum(), W_PEOPLE * tot / max(1, (~hold).sum())),
                          np.full(len(B['tr']), W_BOARD * tot / max(1, len(B['tr']))),
                          np.full(len(B['quiet']), 0.02 * tot / max(1, len(B['quiet']))),
                          np.full(len(SPtr), W_SPKPOS * tot / max(1, len(SPtr)))])
    m = te.MLP(H=H, seed=SEED).fit(Xtr, ytr, wtr)
    d = m.decision
    s = td.is_spk(M)
    f0 = (M['src'] == 'fsd') & (M['fold'] == '0')
    neg_hold = np.concatenate([d(P[hold])])
    groups = [
        ('HOLDOUT board engine (last third)', d(B['te']) if len(B['te']) else np.zeros(0)),
    ] + [('HOLDOUT spk %s' % k[:28], d(v['te'])) for k, v in SP.items()] + [
        ('HOLDOUT people (speech/crowd/song)', d(P[hold & (grp == 'people')])),
        ('HOLDOUT music', d(P[hold & (grp == 'music')])),
        ('HOLDOUT FSD fold0 engines spk', d(X[f0 & s & (y == 1)])),
        ('HOLDOUT FSD fold0 nature spk', d(X[f0 & s & (M['kind'] == 'forest')])),
        ('HOLDOUT FSD fold0 nature direct', d(X[f0 & ~s & (M['kind'] == 'forest')])),
        ('HOLDOUT external soc engines', d(X[(M['src'] == 'soc') & (y == 1)])),
        ('HOLDOUT external forest ambience', d(X[(M['src'] == 'sample') & (y == 0)])),
        ('train  board quiet room', d(B['quiet']) if len(B['quiet']) else np.zeros(0)),
    ]
    ths = (2.0, 0.0, -1.0, -2.0)
    print('W_PEOPLE %.2f W_BOARD %.2f W_SPKPOS %.2f  board train %d  people train %d  speaker-engine train %d'
          % (W_PEOPLE, W_BOARD, W_SPKPOS, len(B['tr']), (~hold).sum(), len(SPtr)))
    print('%-38s %5s %7s ' % ('group', 'n', 'median') + ' '.join('>=%5.1f' % t for t in ths))
    for nm, v in groups:
        if len(v):
            print('%-38s %5d %7.2f ' % (nm, len(v), np.median(v)) + ' '.join('%6.1f%%' % (100 * (v >= t).mean()) for t in ths))
    if export:
        W1, B1, W2, B2 = m.P
        s1, s2 = float(np.abs(W1).max() / 127.0), float(np.abs(W2).max() / 127.0)
        mm = dict(MU=m.mu.tolist(), SD=m.sd.tolist(), W1=np.round(W1.T / s1).astype(int).reshape(-1).tolist(), S1=s1,
                  B1=B1.tolist(), W2=np.round(W2 / s2).astype(int).tolist(), S2=s2, B2=float(B2[0]))
        out = dict(names=list(features.NAMES), models=[mm], T_HIGH=float(os.environ.get('TG_T_HIGH', '0')),
                   T_SUSP=float(os.environ.get('TG_T_SUSP', '-2')),
                   note='demo model 2: + people/music negatives, + board engine (%s), + speaker engines (%s)'
                        % (os.environ.get('TG_BOARD', ''), os.environ.get('TG_SPK_POS', '')))
        Path(__file__).with_name('model_pokaz2.json').write_text(json.dumps(out))
        print('saved model_pokaz2.json')


if __name__ == '__main__':
    main(len(sys.argv) > 1 and sys.argv[1] == 'export')
