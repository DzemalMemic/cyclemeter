import numpy as np
from constants import WEIGHTS


# Require four positive cycle counts to keep a quartet. Mask out the whole 16-window group when
# fewer than three quartets are complete.
def mask(d):
    q = (d[:, :, :, 0] > 0).reshape(-1, 48, 4, 4).all(axis=-1)
    return np.repeat(q & (q.sum(axis=2, keepdims=True) >= 3), 4, axis=2)


# Center signed log ratios from valid adjacent A/B transitions with five Cauchy reweighting steps.
# Clip the fitted correction to a quarter of the scale before converting to percent.
def evaluate(d, s, h):
    n = len(d)
    valid = mask(d)
    y = np.log(np.maximum(1, d[:, :, :, 0]))
    ok = valid[:, :, 1:] & valid[:, :, :-1] & (np.diff(s, axis=2) != 0)
    x = np.where(ok, np.diff(y, axis=2) * s[:, :, 1:], np.nan).reshape(n, -1)
    level = np.where(ok, (y[:, :, 1:] + y[:, :, :-1]) * 0.5, np.nan).reshape(n, -1)
    level -= np.nanmedian(level, axis=1, keepdims=True)
    m = np.nanmedian(x, axis=1, keepdims=True)
    scale = 0.015 if h == "intel" else 0.003
    for _ in range(5):
        a = 1 / (1 + ((x - m) / scale) ** 2)
        m = np.nansum(a * x, axis=1, keepdims=True) / np.nansum(
            a, axis=1, keepdims=True
        )
    z = x - m

    coef = WEIGHTS[h]
    effect = 0
    for i in range(0, 15, 3):
        t = (
            coef[i]
            + coef[i + 1] / (1 + np.maximum(0, level / 0.005) ** 2)
            + coef[i + 2] / (1 + np.maximum(0, (level + 0.007) / 0.005) ** 2)
        )
        effect += t / (1 + (z / (scale * 0.35 * 2 ** (i // 3))) ** 2)
    step = np.nansum(z * np.maximum(effect, 0), axis=1) / np.isfinite(x).sum(axis=1)
    return 100 * np.expm1(m[:, 0] + np.clip(step, -scale * 0.25, scale * 0.25))


def perturb(events, signs, phase):
    """Slow either every eighth group or the slowest eighth of eligible B windows."""
    selected = mask(events) & (signs > 0)
    if phase == "tail":
        for valid, counts in zip(selected, events[..., 0]):
            slots = np.flatnonzero(valid)
            slowest = np.argsort(counts.flat[slots], kind="stable")[
                -((len(slots) + 7) // 8) :
            ]
            valid[:] = False
            valid.flat[slots[slowest]] = True
    else:
        selected &= np.arange(48)[None, :, None] % 8 == phase
    changed = events.copy()
    changed[..., 0][selected] *= 1.0008
    return changed
