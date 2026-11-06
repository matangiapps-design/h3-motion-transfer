#!/usr/bin/env python
"""Compare hard-cut positions between a source clip and its generated version.

Usage:
  python cut_drift.py <source.mp4> <generated.mp4> [--tol 3]   (ok <= 2*tol frames, warn <= 4*tol)

Both clips are decoded at 24 fps (the workflow rate) by shotdetect.py, so a 30 fps
source no longer reads 25% late. A source cut with no output cut within --tol frames
is MISSING (shots merged / dropped, e.g. a wide shot replaced by a stretched close-up);
an output cut with no source cut nearby is EXTRA (usually invented by the prompt).
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shotdetect as sd  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--tol", type=int, default=3, help="match tolerance in frames at 24 fps (default 3)")
    a = ap.parse_args()

    r = sd.compare_cuts(sd.analyze(a.src), sd.analyze(a.out), ok_fr=a.tol * 2, warn_fr=a.tol * 4)
    print("src cuts (%d): %s" % (len(r["src"]), " ".join(map(str, r["src"])) or "-"))
    print("out cuts (%d): %s" % (len(r["out"]), " ".join(map(str, r["out"])) or "-"))
    if r["offsets_fr"]:
        print("offsets (frames, out - src): %s" % " ".join("%+d" % x for x in r["offsets_fr"]))
    else:
        print("missing: %s | extra: %s" % (" ".join(map(str, r["missing"])) or "-",
                                          " ".join(map(str, r["extra"])) or "-"))
    print("VERDICT: %s" % {
        "ok": "cuts match -> run lagcmp.py for speed / lag",
        "warn": "same shots, some cuts off by 7-12 frames -> look at checks/<id>.jpg",
        "drift": "cut structure drifted: extra cuts usually mean the prompt invented shots, missing cuts mean "
                 "shots were merged -> compare frames with `swap_run.py check`"}[r["verdict"]])
    return 1 if r["verdict"] == "drift" else 0


if __name__ == "__main__":
    sys.exit(main())
