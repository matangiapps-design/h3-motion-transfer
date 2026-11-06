#!/usr/bin/env python
"""Shot measurement shared by swap_run.py (scan / lint / check) and cut_drift.py.

Zero-token: ffmpeg + numpy on the local machine, only a few numbers and one contact
sheet per segment come back. Everything is measured on a 24 fps decode, the rate the
RH workflow loads the source at, so the times printed here are the times a prompt uses.

Frame k starts a new shot when all three hold:
  - the mean grey difference to frame k-1 is large            (RAW_T)
  - the edge structure of frames k-1 and k barely correlates  (EDGE_T)
    -> stage-light flashes change brightness but keep edges
  - frames k-2 and k+1 still differ in structure              (SPAN_T)
    -> 1-2 frame flashes snap back
Only hard cuts are found; dissolves, whip pans and fades stay inside a shot, and dense
strobe/rapid-cut passages deserve one look at the contact sheet.

CLI: python shotdetect.py <video> [--sheet out.jpg]
"""
from __future__ import annotations

import argparse
import json
import subprocess

import numpy as np

FPS = 24
W, H = 160, 90
RAW_T = 30.0      # mean abs grey difference between adjacent frames (0-255)
EDGE_T = 0.35     # adjacent edge-map correlation below this = new structure
SPAN_T = 0.50     # edge correlation frame k-2 vs k+1 below this = change persisted
MERGE_FR = 3      # candidate cuts closer than this many frames collapse to the first
MIN_SHOT = 0.42   # seconds; a shot shorter than this is folded into a neighbour
FAST_RUN = 3      # this many consecutive short shots become one "rapid" entry


def _decode(path, w, h, fmt, ch, max_frames=None):
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-vf", "fps=%d,scale=%d:%d" % (FPS, w, h),
           "-pix_fmt", fmt, "-f", "rawvideo", "-"]
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError("ffmpeg failed on %s: %s" % (path, p.stderr.decode("utf-8", "replace")[-300:]))
    a = np.frombuffer(p.stdout, dtype=np.uint8)
    n = len(a) // (w * h * ch)
    a = a[: n * w * h * ch].reshape((n, h, w, ch) if ch > 1 else (n, h, w))
    return a[:max_frames] if max_frames else a


def read_gray(path, max_frames=None):
    return _decode(path, W, H, "gray", 1, max_frames=max_frames).astype(np.float32)


def _blur(f):
    k = np.array([1, 4, 6, 4, 1], np.float32) / 16.0
    p = np.pad(f, ((0, 0), (0, 0), (2, 2)), mode="edge")
    f = sum(k[i] * p[:, :, i:i + f.shape[2]] for i in range(5))
    p = np.pad(f, ((0, 0), (2, 2), (0, 0)), mode="edge")
    return sum(k[i] * p[:, i:i + f.shape[1], :] for i in range(5))


def _edges(f):
    b = _blur(f)
    gx = np.zeros_like(b)
    gy = np.zeros_like(b)
    gx[:, :, 1:-1] = b[:, :, 2:] - b[:, :, :-2]
    gy[:, 1:-1, :] = b[:, 2:, :] - b[:, :-2, :]
    return np.sqrt(gx * gx + gy * gy).reshape(len(f), -1)


def _rowcorr(a, b):
    a = a - a.mean(axis=1, keepdims=True)
    b = b - b.mean(axis=1, keepdims=True)
    return (a * b).sum(axis=1) / (np.sqrt((a * a).sum(axis=1) * (b * b).sum(axis=1)) + 1e-6)


def cut_frames(frames):
    """Frame indices k (>= 1) where frame k starts a new shot."""
    n = len(frames)
    if n < 3:
        return []
    e = _edges(frames)
    raw = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))
    adj = _rowcorr(e[:-1], e[1:])
    lo = np.clip(np.arange(n - 1) - 1, 0, n - 1)
    hi = np.clip(np.arange(n - 1) + 2, 0, n - 1)
    span = _rowcorr(e[lo], e[hi])
    out = []
    for i in range(n - 1):
        if raw[i] > RAW_T and adj[i] < EDGE_T and span[i] < SPAN_T:
            k = i + 1
            if not out or k - out[-1] >= MERGE_FR:
                out.append(k)
    return out


def entries_from_cuts(n, cuts):
    """Prompt-level shot entries: short shots fold into a neighbour, runs of them become 'rapid'."""
    bounds = [0] + list(cuts) + [n]
    shots = [[bounds[i], bounds[i + 1]] for i in range(len(bounds) - 1) if bounds[i + 1] > bounds[i]]
    short = [(b - a) / FPS < MIN_SHOT for a, b in shots]
    out, i, carry = [], 0, 0
    while i < len(shots):
        j = i
        while j < len(shots) and short[j]:
            j += 1
        if j - i >= FAST_RUN:
            out.append({"start": shots[i][0], "end": shots[j - 1][1], "kind": "rapid",
                        "cuts_inside": j - i - 1 + carry})
            carry, i = 0, j
            continue
        a, b = shots[i]
        if short[i] and out:                        # lone short shot -> previous entry
            out[-1]["end"] = b
            out[-1]["cuts_inside"] += 1
        elif short[i] and i + 1 < len(shots):       # short opening shot -> next entry
            shots[i + 1][0] = a
            carry += 1
        else:
            out.append({"start": a, "end": b, "kind": "shot", "cuts_inside": carry})
            carry = 0
        i += 1
    for k, e in enumerate(out, 1):
        e["n"] = k
        e["start_s"] = round(e["start"] / FPS, 3)
        e["end_s"] = round(e["end"] / FPS, 3)
    return out


def analyze(path, max_frames=None):
    """{'frames', 'cut_frames', 'cuts' (s), 'entries'} for one clip."""
    f = read_gray(path, max_frames=max_frames)
    cf = cut_frames(f)
    return {"frames": len(f), "cut_frames": cf, "cuts": [round(k / FPS, 3) for k in cf],
            "entries": entries_from_cuts(len(f), cf)}


def cut_times(path, max_frames=None):
    return analyze(path, max_frames)["cuts"]


def boundary_continuous(prev_path, path):
    """True when `path` opens inside the same shot that `prev_path` ends on."""
    a = read_gray(prev_path)[-1:]
    b = read_gray(path, max_frames=1)
    if not len(a) or not len(b):
        return False
    raw = float(np.abs(a - b).mean())
    corr = float(_rowcorr(_edges(a), _edges(b))[0])
    return raw <= RAW_T and corr >= EDGE_T + 0.2


def compare_cuts(src, out, ok_fr=6, warn_fr=12):
    """Compare analyze() results of a source clip and its output.

    Same number of prompt-level shots -> cuts are paired in order and each offset is
    reported (output - source, frames); a uniform 4-frame early cut is not a missing cut.
    Different count -> shots were merged / invented: list missing and extra cuts.
    verdict: ok (<= ok_fr), warn (<= warn_fr), drift (larger offset or count mismatch).
    """
    sc = [e["start"] for e in src["entries"][1:]]
    oc = [e["start"] for e in out["entries"][1:]]
    r = {"src": [round(k / FPS, 3) for k in sc], "out": [round(k / FPS, 3) for k in oc],
         "offsets_fr": [], "missing": [], "extra": []}
    if len(sc) == len(oc):
        r["offsets_fr"] = [o - s for s, o in zip(sc, oc)]
        worst = max([abs(x) for x in r["offsets_fr"]] or [0])
        r["verdict"] = "ok" if worst <= ok_fr else ("warn" if worst <= warn_fr else "drift")
    else:
        missing, _ = match_cuts(sc, out["cut_frames"], ok_fr)
        _, extra = match_cuts(src["cut_frames"], oc, ok_fr)
        r["missing"] = [round(k / FPS, 3) for k in missing]
        r["extra"] = [round(k / FPS, 3) for k in extra]
        r["verdict"] = "drift"
        # Entry counts can differ only because short cuts fold differently (seen: a 1-frame leftover
        # of the previous shot at frame 1 of the source, fast motion in a close-up read as one extra
        # cut). Compare raw hard cuts instead; ignore source cuts in the first/last 2 frames.
        n = src["frames"]
        s_raw = [k for k in src["cut_frames"] if 2 < k < n - 2]
        raw_missing, _ = match_cuts(s_raw, out["cut_frames"], ok_fr)
        _, raw_extra = match_cuts(src["cut_frames"], out["cut_frames"], ok_fr)
        if not raw_missing and len(raw_extra) <= 1:
            r["verdict"] = "warn"
            r["raw_match"] = True
            r["raw_extra"] = [round(k / FPS, 3) for k in raw_extra]
    return r


def shot_order(src_path, out_path, step=2, min_corr=0.25):
    """Which source shot each output sample looks like: ('1112223344', '1112233...4').

    One digit per `step` frames; '.' = matches no source shot. Shows merged, dropped or
    reordered shots directly (seen: a 0.46s insert moved earlier, two close-ups merged)."""
    fs = read_gray(src_path)
    fo = read_gray(out_path)
    es, eo = _edges(fs), _edges(fo)
    src = entries_from_cuts(len(fs), cut_frames(fs))
    n = min(len(fs), len(fo))
    truth, got = "", ""
    for t in range(0, n, step):
        truth += str(next(i + 1 for i, g in enumerate(src) if g["start"] <= t < g["end"]) % 10)
        sc = [float(_rowcorr(np.repeat(eo[t:t + 1], g["end"] - g["start"], 0), es[g["start"]:g["end"]]).max())
              for g in src]
        got += str((int(np.argmax(sc)) + 1) % 10) if max(sc) > min_corr else "."
    return truth, got


def match_cuts(src_frames, out_frames, tol=3):
    """(missing source cuts, extra output cuts), both as frame indices, matched within tol."""
    missing = [k for k in src_frames if not any(abs(k - o) <= tol for o in out_frames)]
    extra = [o for o in out_frames if not any(abs(k - o) <= tol for k in src_frames)]
    return missing, extra


# ---------------------------------------------------------------- contact sheets

def _font(size):
    from PIL import ImageFont
    for name in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _rgb_frames(path, tw=320):
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height", "-of", "json", path], capture_output=True, text=True)
    s = (json.loads(p.stdout or "{}").get("streams") or [{}])[0]
    w, h = int(s.get("width") or 16), int(s.get("height") or 9)
    th = max(2, int(round(tw * h / float(w) / 2.0)) * 2)
    return _decode(path, tw, th, "rgb24", 3), tw, th


def _label(e):
    tail = ""
    if e["kind"] == "rapid":
        tail = "  RAPID, %d quick cuts inside" % e["cuts_inside"]
    elif e["cuts_inside"]:
        tail = "  (%d very short cut folded in)" % e["cuts_inside"]
    return "Shot %d  %.3f-%.3fs%s" % (e["n"], e["start_s"], e["end_s"], tail)


def make_sheet(path, entries, out_jpg, title=""):
    """One row per entry (first / middle / last frame). The only image the agent reads per segment."""
    from PIL import Image, ImageDraw
    rgb, tw, th = _rgb_frames(path)
    n = len(rgb)
    bar, gap = 22, 4
    img = Image.new("RGB", (3 * tw + 2 * gap, len(entries) * (th + bar) + bar), (24, 24, 24))
    d = ImageDraw.Draw(img)
    f1, f2 = _font(15), _font(12)
    d.text((6, 3), title, fill=(255, 255, 255), font=f1)
    for r, e in enumerate(entries):
        y = bar + r * (th + bar)
        a, b = e["start"], max(e["start"], e["end"] - 1)
        d.text((6, y + 3), _label(e), fill=(255, 220, 90), font=f1)
        for c, k in enumerate((min(a + 1, b), (a + b) // 2, max(a, b - 1))):
            k = min(max(k, 0), n - 1)
            x = c * (tw + gap)
            img.paste(Image.fromarray(rgb[k]), (x, y + bar))
            d.text((x + 4, y + bar + th - 16), "%.2fs" % (k / FPS), fill=(255, 255, 255), font=f2)
    img.save(out_jpg, quality=85)
    return out_jpg


def make_pairs(src, out, entries, out_jpg, title=""):
    """Source (left) vs output (right) at the middle of every source shot entry."""
    from PIL import Image, ImageDraw
    s_rgb, tw, th = _rgb_frames(src, 480)   # larger: hidden people behind others must be checkable
    o_rgb, _, oth = _rgb_frames(out, 480)
    gap, bar = 4, 22
    rh = max(th, oth)
    img = Image.new("RGB", (2 * tw + gap, len(entries) * (rh + bar) + bar), (24, 24, 24))
    d = ImageDraw.Draw(img)
    f1 = _font(15)
    d.text((6, 3), title + "   left = source, right = output", fill=(255, 255, 255), font=f1)
    for r, e in enumerate(entries):
        y = bar + r * (rh + bar)
        k = (e["start"] + max(e["start"], e["end"] - 1)) // 2
        d.text((6, y + 3), "Shot %d @ %.2fs" % (e["n"], k / FPS), fill=(255, 220, 90), font=f1)
        if len(s_rgb):
            img.paste(Image.fromarray(s_rgb[min(k, len(s_rgb) - 1)]), (0, y + bar))
        if len(o_rgb):
            img.paste(Image.fromarray(o_rgb[min(k, len(o_rgb) - 1)]), (tw + gap, y + bar))
    img.save(out_jpg, quality=85)
    return out_jpg


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--sheet")
    a = ap.parse_args()
    r = analyze(a.video)
    print("frames@24=%d cuts=%s" % (r["frames"], " ".join("%.3f" % t for t in r["cuts"]) or "-"))
    for e in r["entries"]:
        print("  " + _label(e))
    if a.sheet:
        print("sheet:", make_sheet(a.video, r["entries"], a.sheet, a.video))
