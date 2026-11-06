#!/usr/bin/env python
"""Frame-level time alignment between a source clip and a generated clip.

Usage: python lagcmp.py <source> <output>
Prints speed (source frames per output frame) and lag per 0.5 s.
speed ~= 1.0 and max|lag| <= 7 frames means the motion is in sync.
"""
import subprocess, sys
import numpy as np

FPS, W, H = 24, 64, 112


def frames(path):
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf",
                        "fps=%d,scale=%d:%d,format=gray" % (FPS, W, H),
                        "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True)
    a = np.frombuffer(p.stdout, dtype=np.uint8)
    n = len(a) // (W * H)
    return a[:n * W * H].reshape(n, H, W).astype(np.float32)


def edge(f):
    e = np.zeros_like(f)
    e[:, :-1] += np.abs(np.diff(f, axis=1))
    e[:-1, :] += np.abs(np.diff(f, axis=0))
    return e


def norm(x):
    x = x - x.mean()
    return x / (x.std() or 1)


def align(sp, op):
    S = [norm(edge(f)) for f in frames(sp)]
    O = [norm(edge(f)) for f in frames(op)]
    rows = []
    for oi in range(0, len(O), 12):
        best = (-9, oi, 0)
        for si in range(max(0, oi - 48), min(len(S), oi + 49)):
            c = float((O[oi] * S[si]).mean())
            if c > best[0]:
                best = (c, si, si - oi)
        rows.append((oi, oi / FPS, best[1], best[1] / FPS, best[2], round(best[0], 3)))
    return S, O, rows


def robust(rows, tol=8):
    """Theil-Sen speed plus lag stats over inliers.

    Inside a static wide shot edge matching can lock onto a similar frame of another shot
    (seen: lag -48 at the end of a correct clip), which drags a least-squares fit to
    speed 0.74. Points off the robust line by more than `tol` frames are counted as
    unmatched instead of being averaged in.
    """
    xs = [r[0] for r in rows]
    ys = [r[2] for r in rows]
    n = len(rows)
    if n < 2:
        return {"speed": 1.0, "max_lag": 0, "mean_lag": 0.0, "unmatched": 0, "n": n}
    slopes = [(ys[j] - ys[i]) / float(xs[j] - xs[i]) for i in range(n) for j in range(i + 1, n) if xs[j] != xs[i]]
    k = float(np.median(slopes))
    b = float(np.median([y - k * x for x, y in zip(xs, ys)]))
    inl = [r for r, x, y in zip(rows, xs, ys) if abs(y - (k * x + b)) <= tol] or rows
    lags = [abs(r[4]) for r in inl]
    return {"speed": round(k, 3), "max_lag": int(max(lags)), "mean_lag": round(float(np.mean(lags)), 1),
            "unmatched": n - len(inl), "n": n}


def report(tag, sp, op):
    S, O, rows = align(sp, op)
    print("==", tag, "src", len(S), "fr | out", len(O), "fr")
    for r in rows:
        print(" %5d %6.2f %6d %6.2f %7d  %.3f" % r)
    q = robust(rows)
    print("speed=%.3f max|lag|=%df (%.2fs) mean=%.1ff unmatched=%d/%d" %
          (q["speed"], q["max_lag"], q["max_lag"] / FPS, q["mean_lag"], q["unmatched"], q["n"]))


if __name__ == "__main__":
    report("clip", sys.argv[1], sys.argv[2])
