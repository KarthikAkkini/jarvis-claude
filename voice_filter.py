"""Checks whether a "Hey Jarvis" sounds like the owner. A convenience filter, not a security lock.
voice.npz holds only learned numbers, never audio."""
import glob, os, warnings, wave
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "voice.npz")
BUSY = os.path.join(HERE, "setup.running")      # while this exists Jarvis ignores the wake word
HEARD = 0.2                                     # wake score from which a frame is worth checking


def features(model):
    return model.preprocessor.get_features(16).astype(np.float32).ravel()


class Filter:
    def __init__(self, path=FILE):
        d = np.load(path); self.mean, self.scale, self.w = d["mean"], d["scale"], d["w"]
        self.b, self.limit = float(d["b"]), float(d["limit"])

    def score(self, f):
        return float(1 / (1 + np.exp(-np.clip(((f - self.mean) / self.scale) @ self.w + self.b, -30, 30))))


def clip_features(model, audio):
    """Wake-like frames of one recording."""
    model.reset(); out = []
    a = np.concatenate([np.random.default_rng(0).normal(0, 20, 24000), audio, np.zeros(12800)])
    a = np.clip(a, -32768, 32767).astype(np.int16)
    for j in range(0, len(a) - 1280, 1280):
        if max(model.predict(a[j:j + 1280]).values()) >= HEARD:
            out.append(features(model))
    return np.array(out)


def vary(a, rng):
    """Same words at another volume, speed and noise level, so the filter learns the voice itself."""
    a = np.interp(np.arange(0, len(a), rng.uniform(.95, 1.05)), np.arange(len(a)), a) * rng.uniform(.1, .9)
    return a + rng.normal(0, rng.uniform(5, 40), len(a))


def other_voices(model, copies=4):
    res, rng = [], np.random.default_rng(1)
    for f in sorted(glob.glob(os.path.join(HERE, "other_voices", "*.wav"))):
        with wave.open(f) as w:
            a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float)
        x = [c for c in [clip_features(model, a)] + [clip_features(model, vary(a, rng)) for _ in range(copies)] if len(c)]
        if x:
            res.append(np.vstack(x))
    return res


def _fit(pos, neg):
    from sklearn.linear_model import LogisticRegression
    x = np.vstack(pos + neg); y = np.r_[np.ones(sum(map(len, pos))), np.zeros(sum(map(len, neg)))]
    mean, scale = x.mean(0), x.std(0) + 1e-3
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = LogisticRegression(C=0.01, class_weight="balanced", max_iter=2000).fit((x - mean) / scale, y)
    return dict(mean=mean, scale=scale, w=m.coef_[0], b=m.intercept_[0])


def _best(p, clip):
    z = ((clip - p["mean"]) / p["scale"]) @ p["w"] + p["b"]
    return float((1 / (1 + np.exp(-z))).max())


def train(mine, others, talk, path=FILE):
    """Each clip is scored by a filter that never saw it, so the numbers are honest."""
    extra = [talk] if len(talk) else []
    p_me = [_best(_fit(mine[:i] + mine[i + 1:], others + extra), c) for i, c in enumerate(mine)]
    p_ot = [_best(_fit(mine, others[:i] + others[i + 1:] + extra), c) for i, c in enumerate(others)]
    limit = float(np.clip(np.quantile(p_me, 0.1) * 0.8, 0.15, 0.5))
    me_ok, ot_ok = sum(p >= limit for p in p_me), sum(p >= limit for p in p_ot)
    good = me_ok >= 0.8 * len(mine) and ot_ok <= 0.5 * len(others)
    if good:
        np.savez(path, limit=limit, **_fit(mine, others + extra))
    return dict(good=good, me=me_ok, me_n=len(mine), others=ot_ok, others_n=len(others), limit=limit)
