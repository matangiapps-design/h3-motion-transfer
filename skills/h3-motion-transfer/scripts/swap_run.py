#!/usr/bin/env python
"""Folder-driven H3 character-swap (motion transfer) pipeline.

Backends (--backend or env H3SWAP_BACKEND; all run the same graph with the same input nodeIds)
  cn     RunningHub China site AI app 2118009753799585793   (key of a runninghub.cn account)
  ai     RunningHub international AI app 2118009882855600130 (key of a runninghub.ai account)
  local  your own ComfyUI; template = the API graph of a run that already worked there (setup-local)

Subcommands
  doctor       check the backend: key/site/app or ComfyUI + local template, ffmpeg, numpy, Pillow
  setup-local  save the local template from ComfyUI /history (or --from an "Export (API)" file)
  scan         list segments, apply the naming/context rules, measure hard cuts (24 fps) and write
               plan.json + shots/<id>.txt (ready [Shot] lines with fixed times) + shots/<id>.jpg
  lint         mechanical prompt checks; run calls it too
  run          execute the plan serially (resumable), then assemble the deliverables
  check        per finished segment: cut drift vs source + checks/<id>.jpg (source | output pairs)
  assemble     concat + source-vs-output compare + acceptance report only
  cancel       cancel a submitted task (RunningHub taskId or local prompt id)

Naming rules (videos must match, anything else is skipped)
  1.mp4     -> id "1"    context OFF   (new main number = cold start)
  2-1.mp4   -> id "2-1"  context OFF   (first part of a group)
  2-2.mp4   -> id "2-2"  context ON    (prev = output of 2-1)
  (a) other names are skipped; (b) parts must be contiguous from 1.

Usage
  python swap_run.py doctor
  python swap_run.py scan --folder "<segments folder>" --out "<run dir>"
  python swap_run.py run --out "<run dir>" --char A.png --char B.png [--background bg.png]
The agent writes prompts/<id>.txt before `run` (one file per segment, see the skill).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shotdetect as sd  # noqa: E402

BACKENDS = ("cn", "ai", "local")
BACKEND = os.environ.get("H3SWAP_BACKEND", "").strip().lower()
INSTANCE = os.environ.get("RH_INSTANCE", "plus")
_RH = None
NAME_RE = re.compile(r"^(\d+)(?:-(\d+))?$")
# workflow image slots in <Picture N> order
IMAGE_SLOTS = ["137", "139", "142", "311", "312", "314", "313", "315", "316"]
MAX_SECONDS = 13.0
SAFE_SECONDS = 6.5   # ~40 min platform limit: longer clips are likely to time out
SHORT_SHOT = 0.6     # seconds; shorter shots are fragile when they pile up at a segment's end

# prompt lint (simple-swap template, see references/prompt-template.md)
SECTIONS = ["subject_definitions", "summary", "retention_analysis",
            "detailed_description", "overall_soundscape", "non_diegetic_music"]
COLOR_RE = re.compile(
    r"\b(black|white|blue|red|gold|golden|silver|grey|gray|green|yellow|pink|purple|violet|"
    r"brown|crimson|scarlet|navy|teal|cyan|orange|beige|ivory|maroon|burgundy|indigo|azure|"
    r"jade|emerald|ochre|cream|tan|khaki|lavender|magenta|turquoise|copper|bronze)\b", re.I)
TS_RE = re.compile(r"\b\d{1,2}:\d{2}(?:\.\d{1,3})?\b")
SHOTLINE_RE = re.compile(r"^\s*\[Shot\s*(\d+)\]\s*(.*)$")
SHOT_AT_RE = re.compile(r"^At\s+(\d{2}):(\d{2}\.\d{3}),\s*")
# shot notes hold one state; sequence, speed and repeats belong to <Video 1>
PROCESS_RE = re.compile(r"\b(then|after that|afterwards|starts? to|begins? to|finally|suddenly|slowly|"
                        r"quickly|gradually|twice|three times|once more|followed by)\b", re.I)
# naming the reference sheet's layout/views, even negated, pulls them into the video
SHEET_RE = re.compile(r"\b(layout|multiple views|multi-?views?|turnaround|character sheet)\b", re.I)
BACKDROP_RE = re.compile(r"\b((?:plain|white|blank|grey|gray|gradient) (?:background|backdrop|studio)|backdrops?)\b", re.I)
EVERYFRAME_COSTUME_RE = re.compile(r"costumes?[^.]{0,60}\bevery frame\b|\bevery frame\b[^.]{0,60}costumes?", re.I)
SUBORD_RE = re.compile(r"follows?\s+<Video 1>", re.I)
NOCUT_RE = re.compile(r"single (?:continuous )?(?:shot|take)|one continuous (?:shot|take)|"
                      r"without any cuts?|\bno cuts?\b", re.I)
SUBJ_RE = re.compile(r"^\s*(<Subject\s*\d+>)\s+is\b(.*)$")
CARD_END_RE = re.compile(r"\.\s+(?:Use only|Ignore|<Picture\s*\d+>\s+provides|"
                         r"(?:He|She|They|It|This character|This person) replaces)\b")


def fmt_ts(s):
    return "%02d:%06.3f" % (int(s // 60), s - 60 * int(s // 60))


def seg_shots(seg):
    """Measured prompt-level shot entries of a plan segment (old plans: measure now)."""
    if "shots" not in seg:
        r = sd.analyze(seg["path"])
        seg["shots"] = [{k: e[k] for k in ("n", "kind", "start_s", "end_s", "cuts_inside")}
                        for e in r["entries"]]
        seg["cuts"] = r["cuts"]
    return seg["shots"]


def _lint_shots(text, dd, shots, errs, warns, ctx=False):
    if any(l.lstrip().startswith("#") for l in text.splitlines()):
        errs.append("line starting with '#' left in prompt; copy only the [Shot] lines from shots/<id>.txt")
    for line in text.splitlines():
        m = SHOTLINE_RE.match(line)
        rest = SHOT_AT_RE.sub("", m.group(2), count=1) if m else line
        if TS_RE.search(rest):
            errs.append("timestamp outside the opening 'At mm:ss.mmm,' of a [Shot] line: %s" % line.strip()[:90])
            break
    lines = [(int(m.group(1)), m.group(2)) for m in (SHOTLINE_RE.match(l) for l in dd.splitlines()) if m]
    if lines:
        nums = [n for n, _ in lines]
        if nums != list(range(1, len(nums) + 1)):
            errs.append("[Shot] numbers must run 1..N in order (found %s)" % nums)
        if not SUBORD_RE.search(dd):
            errs.append("shot notes need the closing sentence ending '... and its exact timing within each "
                        "shot follows <Video 1>' (see templates)")
        for n, b in lines:
            words = len(re.findall(r"[A-Za-z][A-Za-z'-]*", SHOT_AT_RE.sub("", b, count=1)))
            if words > 70:
                errs.append("[Shot %d] has %d words; a shot note is one state (framing; who is visible, where, "
                            "facing; one rough action; background), aim for 25-45 words" % (n, words))
            elif words > 45:
                warns.append("[Shot %d] has %d words; keep shot notes to the visible state" % (n, words))
            pm = PROCESS_RE.search(b)
            if pm:
                errs.append("[Shot %d] describes a process ('%s'); write only what one frame shows and leave "
                            "order, speed and repeats to <Video 1>" % (n, pm.group(0)))
    if shots is None:
        if lines:
            warns.append("shot times not verified against the source (lint with --out <run> or --video <src>)")
        return
    if len(shots) <= 1:
        if lines:
            errs.append("scan measured one continuous shot; remove the [Shot] lines and describe the state "
                        "in the detailed_description sentences only")
        return
    cuts = ", ".join(fmt_ts(e["start_s"]) for e in shots[1:])
    if len(lines) != len(shots):
        errs.append("scan measured %d shots (cuts at %s) but the prompt has %d [Shot] lines; copy the lines "
                    "from shots/<id>.txt and fill them" % (len(shots), cuts, len(lines)))
        return
    if ctx:
        if any(SHOT_AT_RE.match(b) for _, b in lines):
            warns.append("continuation segment: the context prefix shifts the generated timeline, so its "
                         "[Shot] lines carry no 'At' times (order only)")
        return
    for (n, b), e in zip(lines, shots):
        m = SHOT_AT_RE.match(b)
        t = int(m.group(1)) * 60 + float(m.group(2)) if m else None
        if n == 1:
            if t:
                errs.append("[Shot 1] starts at 00:00.000; drop its 'At' time")
            continue
        if t is None:
            errs.append("[Shot %d] must open with 'At %s,' (measured)" % (n, fmt_ts(e["start_s"])))
        elif abs(t - e["start_s"]) > 1.0 / sd.FPS + 1e-3:
            errs.append("[Shot %d] says %s but the measured cut is %s; use the scan time" % (
                n, fmt_ts(t), fmt_ts(e["start_s"])))


ALONE_RE = re.compile(r"\b(alone|by (?:him|her)self|only one (?:person|performer)|exactly one|no one else|"
                      r"(?:he|she) is not (?:in|visible))\b", re.I)
PARTIAL_RE = re.compile(r"\b(from behind|back to the camera|back turned|turned away|hidden|half-hidden|"
                        r"partly|partially|only (?:his|her|their) (?:hair|head|shoulders?|back|arm|legs?))\b", re.I)


def lint_prompt(text, n_images=None, shots=None, ctx=False, n_chars=None):
    """Mechanical checks for one swap prompt; returns (errors, warnings).

    shots = measured entries of the source segment (plan.json / seg_shots); None skips the
    shot-count and cut-time checks. ctx = context-on continuation segment (no 'At' times)."""
    errs, warns = [], []
    order, body, cur = [], {}, None
    for line in text.splitlines():
        s = line.strip()
        if s.endswith(":") and s[:-1] in SECTIONS:
            cur = s[:-1]
            order.append(cur)
            body[cur] = []
        elif cur:
            body[cur].append(line)
    body = {k: "\n".join(v).strip() for k, v in body.items()}
    if order != SECTIONS:
        errs.append("sections must be exactly, in order: %s (found: %s)" % (
            ", ".join(SECTIONS), ", ".join(order) or "none"))
    errs += ["section %s is empty" % k for k in SECTIONS if k in body and not body[k]]
    if re.search(r"\{[^{}]*\}", text):
        errs.append("unfilled template placeholder {...} left in prompt")
    stray = [t for t in re.findall(r"<([^<>\n]+)>", text)
             if not re.match(r"^(?:Subject|Picture|Video|Audio)\s*\d+$|^/?d$", t.strip())]
    if stray:
        errs.append("unfilled <...> placeholder(s) left in prompt: %s" % ", ".join("<%s>" % t[:30] for t in stray[:3]))
    _lint_shots(text, body.get("detailed_description", ""), shots, errs, warns, ctx)
    m = ALONE_RE.search(body.get("detailed_description", ""))
    if m:
        warns.append("'%s': only write that someone is absent after checking the shot's first/middle/last "
                     "frames; a person hidden behind another still counts" % m.group(0))
    m = SHEET_RE.search(text)
    if m:
        errs.append("prompt names the reference sheet's '%s'; even negated this pulls the sheet into the video. "
                    "Write '<Picture N> provides only his/her identity and costume; ... pose, framing, and "
                    "background come from <Video 1>' instead" % m.group(0))
    m = BACKDROP_RE.search(text)
    if m:
        warns.append("'%s' mentioned; anchor the real source scene positively instead of naming the backdrop "
                     "to avoid" % m.group(0))
    if EVERYFRAME_COSTUME_RE.search(text):
        errs.append("costume 'in every frame' pushes hidden characters into frames where they are absent "
                    "(duplicates); write 'complete whenever that character is visible'")
    if re.search(r"<Audio\s*\d+>", text):
        errs.append("<Audio N> label found; the paired source track is written as 'Source audio: fully_copy'")
    if n_images is not None:
        bad = sorted({int(n) for n in re.findall(r"<Picture\s*(\d+)>", text) if int(n) > n_images})
        if bad:
            errs.append("references <Picture %s> but only %d image(s) are uploaded" % (
                ", ".join(map(str, bad)), n_images))
    if NOCUT_RE.search(text) and not (shots is not None and len(shots) == 1):
        warns.append("'single shot / no cut' style constraint found; existing cuts must follow the source")

    subjects = []
    for line in body.get("subject_definitions", "").splitlines():
        m = SUBJ_RE.match(line)
        if m:
            subjects.append((m.group(1), m.group(2)))
    if not subjects:
        errs.append("no '<Subject N> is ...' definition in subject_definitions")
    for sid, rest in subjects:
        if not re.search(r"<Picture\s*\d+>", rest):
            errs.append("%s does not cite its <Picture N>" % sid)
        if not re.search(r"\binstead of\b", rest, re.I):
            errs.append("%s must say it wears the reference costume 'instead of' the source clothing" % sid)
        # appearance card = text after the first colon, up to the 'Use only ... / X replaces only ...' tail
        card = rest.split(":", 1)[1] if ":" in rest else rest
        card = CARD_END_RE.split(card)[0]
        n_words = len(re.findall(r"[A-Za-z][A-Za-z'-]*", card))
        n_colors = len({c.lower() for c in COLOR_RE.findall(card)})
        min_words = 25 if ":" in rest else 60
        if n_words < min_words:
            errs.append("%s appearance card too short (%d words): write hair/ornaments, costume layers "
                        "with colors, accessories, footwear from the reference image" % (sid, n_words))
        if n_colors < 2:
            errs.append("%s appearance card names %d color(s); describe the actual costume colors "
                        "from the reference image" % (sid, n_colors))
    dd = body.get("detailed_description", "")
    for sid, _ in subjects:
        if sid not in dd:
            errs.append("%s is defined but never used in detailed_description. If that character is absent from "
                        "this whole segment, drop the Subject line and do not send the image "
                        "(`run --cast <id>=<char index>`), renumbering <Picture N>" % sid)
        elif not re.search(re.escape(sid) + r",\s+the\s+\S+", dd):
            warns.append("%s has no short look in detailed_description (write '%s, the <hair> <man/woman> "
                         "in the <main costume>' right after the label)" % (sid, sid))
    if n_chars is not None and subjects and len(subjects) != n_chars:
        errs.append("%d Subject(s) defined but %d character image(s) are sent to this segment; one Subject per "
                    "sent image (check cast.json / --cast)" % (len(subjects), n_chars))
    if subjects and not re.search(r"costumes?\b[^.]{0,40}\bcomplete whenever", dd, re.I):
        warns.append("detailed_description does not ask to keep each reference costume complete whenever "
                     "that character is visible")
    pm = PARTIAL_RE.search(dd)
    if pm and not re.search(r"\bwherever any part of (?:<Subject\s*\d+>|(?:him|her|them)\b)", dd, re.I):
        errs.append("a character is only partly visible ('%s') but there is no 'Wherever any part of <Subject N> "
                    "shows, ... it is <Subject N>'s <hair> and <costume>' sentence; without it the hidden "
                    "person keeps the source look" % pm.group(0))
    return errs, warns


def log(msg, logfile=None):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    if logfile:
        with open(logfile, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def load(p, default):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(p, obj):
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def probe_duration(path):
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        return round(float(p.stdout.strip()), 3)
    except ValueError:
        return 0.0


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def scan(folder):
    files = [f for f in os.listdir(folder) if f.lower().endswith((".mp4", ".mov"))]
    segs, skipped = [], []
    for f in sorted(files):
        stem = os.path.splitext(f)[0]
        m = NAME_RE.match(stem)
        if not m:
            skipped.append(f)
            continue
        main = int(m.group(1))
        part = int(m.group(2)) if m.group(2) else 0
        segs.append({"id": stem, "file": f, "path": os.path.join(folder, f),
                     "main": main, "part": part})
    segs.sort(key=lambda s: (s["main"], s["part"]))
    # group validation: parts must be 1..k contiguous
    groups = {}
    for s in segs:
        if s["part"]:
            groups.setdefault(s["main"], []).append(s["part"])
    for main, parts in groups.items():
        parts = sorted(parts)
        if parts[0] != 1:
            raise SystemExit("group %d starts at part %d, expected 1" % (main, parts[0]))
        if parts != list(range(1, len(parts) + 1)):
            raise SystemExit("group %d has non-contiguous parts: %s" % (main, parts))
    for s in segs:
        s["ctx"] = s["part"] >= 2
        s["dur"] = probe_duration(s["path"])
        s["frames24"] = int(round(s["dur"] * 24))
        s.pop("main"); s.pop("part")
    # prev links inside a group
    by_id = {s["id"]: s for s in segs}
    for s in segs:
        if s["ctx"]:
            prev_id = s["id"].rsplit("-", 1)[0] + "-" + str(int(s["id"].rsplit("-", 1)[1]) - 1)
            if prev_id not in by_id:
                raise SystemExit("missing previous segment %s for %s" % (prev_id, s["id"]))
            s["prev"] = prev_id
    return segs, skipped


def shot_skeleton(seg):
    """Ready-to-fill [Shot] lines with the measured times (empty list = one continuous shot)."""
    shots = seg_shots(seg)
    if len(shots) <= 1:
        return []
    out = []
    for e in shots:
        at = "" if e["n"] == 1 or seg.get("ctx") else "At %s, " % fmt_ts(e["start_s"])
        if e["kind"] == "rapid":
            body = ("a quick-cut passage of %d very short shots of <WHO APPEARS IN THEM>, keeping every quick "
                    "cut of the source; background: <3-6 WORDS>." % (e["cuts_inside"] + 1))
        else:
            body = ("<FRAMING: close-up / medium / wide ...> of <WHO IS VISIBLE, WHERE IN FRAME, FACING>; "
                    "<OTHER PERSON: WHERE, FACING, WHAT PART SHOWS - or delete>; <ONE ROUGH ACTION, max 8 "
                    "words - or delete>; background: <3-6 WORDS>.")
        out.append("[Shot %d] %s%s" % (e["n"], at, body))
    return out


def write_shot_files(seg, out):
    d = os.path.join(out, "shots")
    os.makedirs(d, exist_ok=True)
    shots = seg_shots(seg)
    lines = ["# %s  %.3fs  measured at 24 fps, %d shot(s); cuts: %s" % (
        seg["id"], seg["dur"], len(shots), ", ".join(fmt_ts(e["start_s"]) for e in shots[1:]) or "none"),
        "# Look at shots/%s.jpg (one row per shot: first / middle / last frame) and fill the <...>." % seg["id"],
        "# Copy only the [Shot] lines (without these # lines) into detailed_description; keep the times."]
    sk = shot_skeleton(seg)
    if sk:
        lines += sk
    else:
        lines.append("# One continuous shot: write no [Shot] lines; describe the state in the scene sentences.")
    with open(os.path.join(d, seg["id"] + ".txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    full = sd.analyze(seg["path"])
    sd.make_sheet(seg["path"], full["entries"], os.path.join(d, seg["id"] + ".jpg"),
                  "%s  %.2fs  %d shot(s)" % (seg["id"], seg["dur"], len(full["entries"])))


def cmd_scan(a):
    global BACKEND
    if a.backend:
        BACKEND = a.backend
    segs, skipped = scan(a.folder)
    out = a.out or os.path.join(os.getcwd(), "runs",
                                dt.datetime.now().strftime("%Y%m%d-%H%M") + "-h3-swap-" +
                                os.path.basename(a.folder.rstrip("/\\")))
    for s in segs:
        seg_shots(s)
        write_shot_files(s, out)
    plan = {"folder": os.path.abspath(a.folder), "out": out, "segments": segs,
            "skipped": skipped, "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    save(os.path.join(out, "plan.json"), plan)
    print("%-4s %-8s %6s %5s  %-4s %-6s %s" % ("#", "id", "dur", "fr24", "ctx", "shots", "cuts (s, 24fps)"))
    for i, s in enumerate(segs, 1):
        print("%-4d %-8s %6.2f %5d  %-4s %-6d %s" % (
            i, s["id"], s["dur"], s["frames24"], "on" if s["ctx"] else "off", len(s["shots"]),
            " ".join("%.3f" % e["start_s"] for e in s["shots"][1:]) or "-"))
    for f in skipped:
        print("SKIP   %s" % f)
    # advisories: the user cuts the segments; these are suggestions, never automatic re-cuts
    by_order = list(segs)
    for prev, s in zip(by_order, by_order[1:]):
        if not s["ctx"] and sd.boundary_continuous(prev["path"], s["path"]):
            print("NOTE   %s opens inside the shot %s ends on, but runs cold: the people are re-rendered from "
                  "scratch at this seam. If it is one continuous shot, naming them as one group (X-1, X-2) "
                  "carries context." % (s["id"], prev["id"]))
    for s in segs:
        if SAFE_SECONDS < s["dur"] <= MAX_SECONDS and BACKEND != "local":
            cuts = [e["start_s"] for e in s["shots"][1:]]
            where = ("cuts at %s s" % ", ".join("%.3f" % c for c in cuts)) if cuts else "one continuous shot"
            print("LONG   %s is %.2fs > %.1fs: likely to hit RunningHub's ~40 min task limit. Ask the user to re-cut "
                  "(%s; a continuous shot splits into X-1 / X-2 with context)." % (s["id"], s["dur"], SAFE_SECONDS, where))
        tail = 0
        for e in reversed(s["shots"]):
            if e["kind"] == "shot" and e["end_s"] - e["start_s"] < SHORT_SHOT:
                tail += 1
            else:
                break
        if tail >= 2 and len(s["shots"]) > tail:
            last = s["shots"][-1]
            nxt = next((x for x in by_order if by_order.index(x) == by_order.index(s) + 1), None)
            fit = ("; the next segment would become %.2fs" % (nxt["dur"] + last["end_s"] - last["start_s"])
                   if nxt else "")
            print("SHORT  %s ends with %d shots under %.1fs; seen in testing: such tail shots got merged/reordered. Optional: "
                  "move this segment's end to the hard cut at %.3fs so the last short shot opens the next "
                  "segment (an opening short shot held in testing)%s. Mention once, the user decides." % (
                      s["id"], tail, SHORT_SHOT, last["start_s"], fit))
        if len(s["shots"]) >= 4 or any(e["kind"] == "rapid" for e in s["shots"]):
            print("TIP    %s has %d shots%s; optional: cutting at the measured cuts (one shot per segment) is "
                  "usually steadier. Mention once, the user decides." % (
                      s["id"], len(s["shots"]), " incl. a quick-cut passage" if any(
                          e["kind"] == "rapid" for e in s["shots"]) else ""))
    over = [s for s in segs if s["dur"] > MAX_SECONDS]
    for s in over:
        print("REFUSE %s is %.2fs > %.1fs, re-cut it" % (s["id"], s["dur"], MAX_SECONDS))
    print("plan: %s" % os.path.join(out, "plan.json"))
    print("shot lines + sheets: %s" % os.path.join(out, "shots"))
    return 1 if over else 0


# ------------------------------------------------------------------ backends
def set_backend(name):
    global BACKEND, _RH
    name = (name or BACKEND or "").strip().lower()
    if name not in BACKENDS:
        raise SystemExit("choose a backend: --backend cn|ai|local or env H3SWAP_BACKEND (see https://github.com/wjc573/h3-motion-transfer)")
    BACKEND, _RH = name, None
    return name


def _rh():
    global _RH
    if _RH is None:
        import rh_client
        _RH = rh_client.RH(BACKEND)
    return _RH


def _local():
    import comfy_local
    return comfy_local


def mask(s):
    return _rh().mask(s) if BACKEND in ("cn", "ai") and _RH is not None else s


def upload_cached(path, cache, cache_path, logfile, dry=False):
    # cache per backend: a file uploaded to one site is unknown to the other site and to ComfyUI
    key = BACKEND + ":" + os.path.abspath(path)
    cur = sha256(path)
    if key in cache and cache[key].get("file") and cache[key].get("hash") == cur:
        return cache[key]["file"]
    if BACKEND == "local":
        fn = _local().upload(path, dry=dry)
    elif dry:
        return "DRY_" + os.path.basename(path)
    else:
        r = _rh().upload(path)
        fn = (r.get("data") or {}).get("fileName")
        if not fn:
            raise RuntimeError("upload failed for %s: %s" % (path, json.dumps(mask(r), ensure_ascii=False)[:300]))
    if dry:
        return fn
    cache[key] = {"file": fn, "hash": cur, "name": os.path.basename(path)}
    save(cache_path, cache)
    log("upload %s -> %s" % (os.path.basename(path), fn), logfile)
    return fn


def load_cast(out, cli=None, n_chars=None):
    """Per-segment cast: {seg_id: [char index (1-based, --char order), ...]} from <run>/cast.json,
    updated with `--cast 5=2` / `--cast 7=2,1`. Segments without an entry get every --char.

    A character absent from a whole segment gets no image and no Subject there; the images that
    are sent become <Picture 1..k> in the listed order."""
    path = os.path.join(out, "cast.json")
    cast = load(path, {})
    for item in cli or []:
        sid, _, idx = item.partition("=")
        try:
            cast[sid.strip()] = [int(x) for x in idx.split(",") if x.strip()]
        except ValueError:
            raise SystemExit("--cast expects <segment id>=<char index>[,<char index>...], got %r" % item)
    if n_chars:
        for sid, idx in cast.items():
            bad = [i for i in idx if not 1 <= i <= n_chars]
            if bad or not idx:
                raise SystemExit("cast for %s uses char index %s, valid 1..%d" % (sid, bad or idx, n_chars))
    if cli:
        save(path, cast)
    return cast


def seg_images(seg, a, cast):
    chars = list(a.char or [])
    idx = cast.get(seg["id"])
    images = [chars[i - 1] for i in idx] if idx else chars
    if a.background:
        images.append(a.background)
    return images


def build_node_info(seg, prompt, src_fn, img_slots, ctx_fn):
    """Inputs of one segment. Resolution (375 target megapixels, 366 reference-video megapixels) is not
    sent: each backend keeps its own tested value (app default 2.0 / 0.9, local = template)."""
    ni = [{"nodeId": "336", "fieldName": "video", "fieldValue": src_fn},
          {"nodeId": "138", "fieldName": "value", "fieldValue": prompt},
          {"nodeId": "378", "fieldName": "value", "fieldValue": bool(seg["ctx"])}]
    if seg["ctx"] or (BACKEND == "local" and ctx_fn):
        # RunningHub: omit 383 when context is off (an empty value fails validation with 433)
        ni.append({"nodeId": "383", "fieldName": "file", "fieldValue": ctx_fn})
    used_images = dict(img_slots)
    for nid in IMAGE_SLOTS:
        ni.append({"nodeId": nid, "fieldName": "image", "fieldValue": used_images.get(nid, "")})
    return ni


def submit(ni, logfile):
    if BACKEND == "local":
        lc = _local()
        tpl, _ = lc.load_template()
        g = lc.build(tpl, ni, set(IMAGE_SLOTS))
        try:
            pid = lc.submit(g)
        except lc.ComfyError as e:
            raise RuntimeError("ComfyUI rejected the graph: %s" % lc.summarize(e.body))
        return {"taskId": pid, "status": "QUEUED", "promptTips": None}
    rh = _rh()
    for attempt in range(1, 6):
        r = rh.run(ni, INSTANCE)
        if r.get("code") == 0 and (r.get("data") or {}).get("taskId"):
            d = r["data"]
            return {"taskId": d["taskId"], "status": d.get("taskStatus"), "promptTips": d.get("promptTips")}
        msg = json.dumps(r, ensure_ascii=False)
        log("submit failed (%d): %s" % (attempt, mask(msg)[:250]), logfile)
        if "421" in msg or "QUEUE" in msg.upper():
            time.sleep(120)
            continue
        if r.get("code") == 901:
            raise RuntimeError("app %s does not exist for this key: a key only sees its own site's apps "
                               "(runninghub.cn key -> backend cn, runninghub.ai key -> backend ai)" % rh.app)
        raise RuntimeError(mask(msg)[:400])
    raise RuntimeError("submit retries exhausted")


def query(task):
    """Normalised {'status', 'errorCode', 'results': [{'url'}], 'usage', 'raw'} for every backend."""
    if BACKEND == "local":
        return _local().poll(task)
    rh = _rh()
    s = rh.status(task)
    st = s.get("data") if isinstance(s.get("data"), str) else None
    out = {"status": st, "errorCode": None if s.get("code") == 0 else str(s.get("code")),
           "results": [], "usage": None, "raw": s}
    if st in ("SUCCESS", "FAILED"):
        o = rh.outputs(task)
        out["raw"] = o
        items = o.get("data") if isinstance(o.get("data"), list) else []
        out["results"] = [{"url": x.get("fileUrl")} for x in items if isinstance(x, dict)]
        if items:
            out["usage"] = {"consumeCoins": items[0].get("consumeCoins"),
                            "taskCostTime": items[0].get("taskCostTime")}
    return out


def cmd_run(a):
    set_backend(a.backend)
    plan = json.load(open(a.plan or os.path.join(a.out, "plan.json"), encoding="utf-8"))
    out = a.out or plan["out"]
    os.makedirs(out, exist_ok=True)
    logfile = os.path.join(out, "run.log")
    state_path = os.path.join(out, "state.json")
    cache_path = os.path.join(out, "uploads.json")
    state = load(state_path, {"segs": {}})
    cache = load(cache_path, {})

    segs = plan["segments"]
    over = [s for s in segs if s["dur"] > MAX_SECONDS]
    if over:
        raise SystemExit("refusing: %s longer than %.1fs" % (
            ", ".join("%s(%.2fs)" % (s["id"], s["dur"]) for s in over), MAX_SECONDS))

    if a.only:
        unknown = [i for i in a.only if i not in {s["id"] for s in segs}]
        if unknown:
            raise SystemExit("--only: unknown segment id(s) %s" % ", ".join(unknown))
        segs = [s for s in segs if s["id"] in a.only]
    prompt_dir = a.prompt_dir or os.path.join(out, "prompts")
    missing = [s["id"] for s in segs if not os.path.exists(os.path.join(prompt_dir, s["id"] + ".txt"))]
    if missing:
        raise SystemExit("missing prompt files: %s" % ", ".join(missing))

    cast = load_cast(out, a.cast, len(a.char or []))
    if not a.no_lint:
        failed = []
        for s in segs:
            st0 = state["segs"].get(s["id"], {})
            if st0.get("status") == "SUCCESS" and st0.get("out") and os.path.exists(st0["out"]):
                continue
            n_chars = len(cast.get(s["id"]) or a.char or [])
            with open(os.path.join(prompt_dir, s["id"] + ".txt"), encoding="utf-8") as f:
                errs, _ = lint_prompt(f.read(), n_chars + (1 if a.background else 0), seg_shots(s),
                                      s.get("ctx", False), n_chars)
            failed += ["%s: %s" % (s["id"], e) for e in errs]
        if failed:
            for line in failed:
                log("LINT " + line, logfile)
            raise SystemExit("prompt lint failed (%d error(s)); fix prompts/<id>.txt (see `swap_run.py lint`)"
                             % len(failed))

    for s in segs:
        if len(seg_images(s, a, cast)) > len(IMAGE_SLOTS):
            raise SystemExit("too many reference images for %s (> %d)" % (s["id"], len(IMAGE_SLOTS)))
    log("backend %s%s" % (BACKEND, "" if BACKEND == "local" else " (instance %s)" % INSTANCE), logfile)
    if BACKEND == "local":
        local_guard(segs, logfile)

    for seg in segs:
        st = state["segs"].setdefault(seg["id"], {})
        if st.get("status") == "SUCCESS" and st.get("out") and os.path.exists(st["out"]):
            log("%s already done" % seg["id"], logfile)
            continue
        prompt = open(os.path.join(prompt_dir, seg["id"] + ".txt"), encoding="utf-8").read().strip()
        if not prompt:
            raise SystemExit("empty prompt for %s" % seg["id"])
        src_fn = upload_cached(seg["path"], cache, cache_path, logfile, dry=a.dry_run)
        ctx_fn = None
        if seg["ctx"]:
            ctx_fn = state["segs"].get(seg["prev"], {}).get("ctx_file")
            if not ctx_fn:
                if a.dry_run:
                    ctx_fn = "DRY_PREV_OUTPUT"
                else:
                    raise SystemExit("missing context output for %s (prev %s)" % (seg["id"], seg["prev"]))
        task = st.get("taskId")
        if task and st.get("backend", BACKEND) != BACKEND:
            log("%s: unfinished task %s belongs to backend %s, submitting again on %s" % (
                seg["id"], task, st.get("backend"), BACKEND), logfile)
            task = None
            st.pop("taskId", None)
        if not task:
            if BACKEND == "local" and not seg["ctx"]:
                ctx_fn = src_fn  # 383 is a COMBO: give it a file that exists; the context switch is off
            images = seg_images(seg, a, cast)
            img_slots = [(nid, upload_cached(p, cache, cache_path, logfile, dry=a.dry_run))
                         for nid, p in zip(IMAGE_SLOTS, images)]
            log("%s image slots: %s" % (seg["id"], ", ".join("%s=%s" % (n, os.path.basename(p))
                                                           for (n, _), p in zip(img_slots, images))), logfile)
            st["images"] = [os.path.basename(p) for p in images]
            ni = build_node_info(seg, prompt, src_fn, img_slots, ctx_fn)
            if a.dry_run:
                log("DRY %s: %s" % (seg["id"], json.dumps(ni, ensure_ascii=False)[:400]), logfile)
                if BACKEND == "local":
                    lc = _local()
                    g = lc.build(lc.load_template()[0], ni, set(IMAGE_SLOTS))
                    dry = os.path.join(out, "_dry", seg["id"] + ".api.json")
                    save(dry, g)
                    log("DRY %s: local API graph -> %s (%d nodes)" % (seg["id"], dry, len(g)), logfile)
                continue
            r = submit(ni, logfile)
            task = r["taskId"]
            st.update(taskId=task, backend=BACKEND, status=r.get("status"), ctx=seg["ctx"],
                      submitted_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                      prompt=os.path.join(prompt_dir, seg["id"] + ".txt"),
                      tips=str(r.get("promptTips"))[:800])
            save(state_path, state)
            log("%s submitted %s tips=%s" % (seg["id"], task, str(r.get("promptTips"))[:200]), logfile)
        if a.dry_run:
            continue
        t0 = time.time()
        while True:
            try:
                q = query(task)
            except Exception as e:  # network blips must not kill a 10-minute wait
                log("%s query error %s, retrying" % (seg["id"], str(e)[:120]), logfile)
                time.sleep(30)
                continue
            s = q.get("status")
            if s != st.get("status"):
                log("%s status=%s (%ds)" % (seg["id"], s, int(time.time() - t0)), logfile)
                st["status"] = s
                save(state_path, state)
            if s == "SUCCESS":
                st["elapsed_s"] = int(time.time() - t0)
                st["usage"] = q.get("usage")
                st["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                dest_dir = os.path.join(out, "segments")
                os.makedirs(dest_dir, exist_ok=True)
                final = os.path.join(dest_dir, seg["id"] + ".mp4")
                for x in q["results"]:
                    url = x.get("url") or ""
                    if not url.split("?")[0].lower().endswith(".mp4") and not \
                            str(x.get("filename", "")).lower().endswith(".mp4"):
                        continue
                    if BACKEND == "local":
                        _local().download(url, final)
                    else:
                        tmp = _rh().download(url, dest_dir)
                        if os.path.abspath(tmp) != os.path.abspath(final):
                            os.replace(tmp, final)
                    st["out"] = final
                    break
                save(state_path, state)
                if not st.get("out"):
                    raise SystemExit("no mp4 for %s" % seg["id"])
                st["ctx_file"] = upload_cached(st["out"], cache, cache_path, logfile)
                save(state_path, state)
                log("%s done %ss %s coins" % (seg["id"], st["elapsed_s"],
                                              (q.get("usage") or {}).get("consumeCoins")), logfile)
                break
            if not s and q.get("errorCode") in ("1004", "1001", "804", "807"):
                st["status"] = "GONE"
                st["error"] = q["raw"]
                save(state_path, state)
                log("%s GONE %s (treated as failure)" % (seg["id"], q.get("errorCode")), logfile)
                if a.continue_on_failure:
                    break
                return 1
            if s == "FAILED":
                st["error"] = q["raw"]
                st["elapsed_s"] = int(time.time() - t0)
                st["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                save(state_path, state)
                log("%s FAILED after %ds %s" % (seg["id"], st["elapsed_s"],
                                              mask(json.dumps(q["raw"], ensure_ascii=False))[:900]), logfile)
                if a.continue_on_failure:
                    break
                return 1
            if time.time() - t0 > (int(os.environ.get("H3SWAP_LOCAL_TIMEOUT", "21600")) if BACKEND == "local" else 7200):
                st["status"] = "TIMEOUT"
                st["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                save(state_path, state)
                log("%s TIMEOUT" % seg["id"], logfile)
                if a.continue_on_failure:
                    break
                return 1
            time.sleep(10)
        del t0
    if a.dry_run:
        log("dry run complete", logfile)
        return 0
    if a.only:
        bad = [s["id"] for s in segs if state["segs"].get(s["id"], {}).get("status") != "SUCCESS"]
        for s in segs:
            outp = state["segs"].get(s["id"], {}).get("out")
            if outp and os.path.exists(outp) and s["id"] not in bad:
                log("CHECK " + fmt_check(s["id"], check_segment(s, outp, out)), logfile)
        log("--only %s finished (%s); run `assemble` when all segments are done" % (
            ",".join(a.only), "failed: " + ",".join(bad) if bad else "all ok"), logfile)
        return 1 if bad else 0
    return assemble(plan, out, logfile)


def assemble(plan, out, logfile=None):
    segs = plan["segments"]
    seg_dir = os.path.join(out, "segments")
    missing = [s["id"] for s in segs if not os.path.exists(os.path.join(seg_dir, s["id"] + ".mp4"))]
    if missing:
        raise SystemExit("cannot assemble, missing segments: %s" % ", ".join(missing))

    def ff(args):
        p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            log("ffmpeg failed: %s\n%s" % (" ".join(args)[:220], (p.stderr or "")[-500:]), logfile)
        return p

    # concat: video stream-copied through the concat demuxer; audio rebuilt per segment and cut/padded
    # to that segment's video length, so seams stay in sync. Do not concat audio through the demuxer:
    # segments can carry different audio codecs (a web-UI run came back with mp3, API runs with aac)
    # and the demuxer then decodes only the first segment's audio (combined audio was 5.2s of 64.5s).
    lst = os.path.join(out, "concat.txt")
    seg_files = [os.path.join(seg_dir, s["id"] + ".mp4").replace("\\", "/") for s in segs]
    with open(lst, "w", encoding="utf-8") as f:
        for p in seg_files:
            f.write("file '%s'\n" % p)

    def probe(p, sel, entry):
        return subprocess.run(["ffprobe", "-v", "error", "-select_streams", sel, "-show_entries",
                               "stream=" + entry, "-of", "csv=p=0", p],
                              capture_output=True, text=True).stdout.strip()

    combined = os.path.join(out, "combined.mp4")
    args = ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst]
    chains, labels = [], []
    fmt = "aformat=sample_rates=48000:channel_layouts=stereo"
    n_in = 1                                   # input 0 is the concat list (video)
    for i, p in enumerate(seg_files):
        dur = float(probe(p, "v:0", "duration") or 0) or float(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p],
            capture_output=True, text=True).stdout.strip() or 0)
        if probe(p, "a:0", "codec_type"):
            args += ["-i", p]
            chains.append("[%d:a]%s,apad,atrim=0:%.6f,asetpts=N/SR/TB[a%d]" % (n_in, fmt, dur, i))
            n_in += 1
        else:
            chains.append("anullsrc=r=48000:cl=stereo,atrim=0:%.6f,asetpts=N/SR/TB[a%d]" % (dur, i))
        labels.append("[a%d]" % i)
    fc = ";".join(chains) + ";" + "".join(labels) + "concat=n=%d:v=0:a=1[aout]" % len(labels)
    p = ff(args + ["-filter_complex", fc, "-map", "0:v", "-map", "[aout]",
                   "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", combined])
    if p.returncode != 0:
        raise SystemExit("concat failed, see log")
    vd = float(probe(combined, "v:0", "duration") or 0)
    ad = float(probe(combined, "a:0", "duration") or 0)
    if abs(vd - ad) > 0.1:
        raise SystemExit("combined audio %.2fs != video %.2fs" % (ad, vd))

    # source concat for the compare video
    slst = os.path.join(out, "source_concat.txt")
    with open(slst, "w", encoding="utf-8") as f:
        for s in segs:
            f.write("file '%s'\n" % s["path"].replace("\\", "/"))
    src_all = os.path.join(out, "source_all.mp4")
    ff(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", slst,
        "-vf", "fps=24,scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2",
        "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-an", src_all])
    compare = os.path.join(out, "compare_src_vs_out.mp4")
    ff(["ffmpeg", "-v", "error", "-y", "-i", src_all, "-i", combined,
        "-filter_complex", "[0:v]scale=-2:928[a];[1:v]scale=-2:928[b];[a][b]hstack",
        "-c:v", "libx264", "-crf", "22", "-preset", "veryfast", "-r", "24", "-an", compare])

    # acceptance
    def audio_env(path, wav):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", wav], check=True)
        import wave, array
        f = wave.open(wav, "rb")
        a = array.array("h")
        a.frombytes(f.readframes(f.getnframes()))
        f.close()
        n = len(a) // 800
        return [sum(x * x for x in a[i * 800:(i + 1) * 800]) ** 0.5 for i in range(n)]

    import numpy as np

    def corr(x, y):
        n = min(len(x), len(y))
        return float(np.corrcoef(np.array(x[:n]), np.array(y[:n]))[0, 1])

    rows = []
    prev_last = None
    tmp = os.path.join(out, "_acc")
    os.makedirs(tmp, exist_ok=True)
    for s in segs:
        outp = os.path.join(seg_dir, s["id"] + ".mp4")
        ck = check_segment(s, outp, out)
        acorr = corr(audio_env(s["path"], os.path.join(tmp, "a.wav")),
                     audio_env(outp, os.path.join(tmp, "b.wav")))
        nfr = int(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                                  "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", outp],
                                 capture_output=True, text=True).stdout.strip() or 0)
        seam = ""
        if prev_last:
            a1 = os.path.join(tmp, "p.png")
            a2 = os.path.join(tmp, "c.png")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-sseof", "-0.05", "-i", prev_last, "-frames:v", "1", a1])
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", outp, "-frames:v", "1", a2])
            p = subprocess.run(["ffmpeg", "-hide_banner", "-i", a1, "-i", a2, "-lavfi", "psnr", "-f", "null", "-"],
                               capture_output=True, text=True, errors="replace")
            m = re.search(r"average:([0-9.]+)", p.stderr or "")
            seam = m.group(1) if m else ""
        if ck["offsets_fr"] or not ck["src"]:
            cuts = " ".join("%+d" % x for x in ck["offsets_fr"]) or "-"
        else:
            cuts = "%d→%d镜 缺%s 多%s" % (len(ck["src"]) + 1, len(ck["out"]) + 1,
                                         " ".join(map(str, ck["missing"])) or "-",
                                         " ".join(map(str, ck["extra"])) or "-")
        rows.append({"id": s["id"], "frames": nfr, "expected": s["frames24"],
                     "speed": ck["speed"], "max_lag_fr": ck["max_lag"], "mean_lag_fr": ck["mean_lag"],
                     "unmatched": "%d/%d" % (ck["unmatched"], ck["n"]),
                     "audio_corr": round(acorr, 4), "seam_psnr": seam, "cuts": cuts, "verdict": ck["verdict"]})
        prev_last = outp

    dur = probe_duration(combined)
    md = ["# H3 人物替换 · 验收报告", "",
          "- 文件夹：`%s`" % plan["folder"],
          "- 段数：%d（上下文开启：%s）" % (len(segs), ", ".join(s["id"] for s in segs if s["ctx"]) or "无"),
          "- 合并成片：`%s`（%.2fs）" % (combined, dur), "",
          "| 段 | 帧数(实得/应有) | speed | max\\|lag\\| | mean\\|lag\\| | 未匹配点 | 音频相关 | 接缝PSNR | 切点偏移(帧) | 判定 |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    ok = True
    for r in rows:
        flags = []
        if abs(r["frames"] - r["expected"]) > 1:
            flags.append("帧数不符")
        if not (0.95 <= r["speed"] <= 1.05):
            flags.append("速度偏")
        if r["max_lag_fr"] > 15:
            flags.append("节奏漂移")
        if r["audio_corr"] < 0.99:
            flags.append("音频")
        if r["verdict"] == "drift" and not flags:
            flags.append("切点漂移")
        elif r["verdict"] == "warn" and not flags:
            flags.append("轻微偏移（看对照图）")
        ok = ok and r["verdict"] != "drift" and not [f for f in flags if not f.startswith("轻微")]
        md.append("| %s | %d/%d | %.3f | %d | %.1f | %s | %.4f | %s | %s | %s |" % (
            r["id"], r["frames"], r["expected"], r["speed"], r["max_lag_fr"],
            r["mean_lag_fr"], r["unmatched"], r["audio_corr"], r["seam_psnr"] or "-",
            r["cuts"], "OK" if not flags else " / ".join(flags)))
    md += ["", "结论：%s" % ("机检通过（仍需看 checks/<id>.jpg 确认人物、背景、人数）" if ok
                         else "见上表标记，先看 checks/<id>.jpg 再决定复跑"), ""]
    with open(os.path.join(out, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    log("assembled: %s | %s | %s" % (combined, compare, os.path.join(out, "report.md")), logfile)
    return 0 if ok else 3


def local_guard(segs, logfile):
    """Local runs reuse the tested graph as is; warn when a segment asks for more than that run did."""
    lc = _local()
    tpl, meta = lc.load_template()
    res = lc.resolution(tpl)
    log("local template %s: target %s MP, reference video %s MP (from %s)" % (
        lc.TEMPLATE_PATH, res.get("375"), res.get("366"), meta.get("source", "?")), logfile)
    td = meta.get("tested_duration")
    for s in segs:
        if td and s["dur"] > td + 0.5:
            log("WARN %s is %.2fs, longer than the %.2fs clip of your tested local run: more frames need more "
                "VRAM/time; if it fails, cut it shorter (X-1 / X-2 with context)" % (s["id"], s["dur"], td), logfile)


def _which(cmd):
    from shutil import which
    return which(cmd)


def cmd_doctor(a):
    """Pre-flight check of tools and the chosen backend; exit 1 on any blocking problem."""
    bad = []

    def ok(msg):
        print("OK    " + msg)

    def fail(msg):
        print("FAIL  " + msg)
        bad.append(msg)

    for t in ("ffmpeg", "ffprobe"):
        ok("%s %s" % (t, _which(t))) if _which(t) else fail("%s not on PATH (install FFmpeg)" % t)
    for mod in ("numpy", "PIL"):
        try:
            __import__(mod)
            ok("python module %s" % mod)
        except ImportError:
            fail("python module %s missing: pip install %s" % (mod, "pillow" if mod == "PIL" else mod))
    try:
        set_backend(a.backend)
    except SystemExit as e:
        fail(str(e))
        return 1
    print("backend: %s" % BACKEND)
    if BACKEND in ("cn", "ai"):
        try:
            rh = _rh()
        except SystemExit as e:
            fail(str(e))
            return 1
        ok("API key found (%d chars, %s)" % (len(rh.key), rh.mask(rh.key)))
        acc = rh.account()
        d = acc.get("data") or {}
        if acc.get("code") != 0:
            fail("%s accountStatus: %s" % (rh.base, json.dumps(rh.mask(acc), ensure_ascii=False)[:200]))
        else:
            ok("%s account apiType=%s remainCoins=%s" % (rh.base, d.get("apiType"), d.get("remainCoins")))
            if d.get("apiType") == "SHARED":
                print("WARN  SHARED (enterprise) key: runs are paid from the wallet, not RH coins")
        tpl = rh.template()
        if tpl.get("code") == 901:
            other = "ai" if BACKEND == "cn" else "cn"
            fail("app %s not visible to this key (901). A key only sees its own site's apps: this key may belong "
                 "to runninghub.%s -> use --backend %s" % (rh.app, other, other))
        elif tpl.get("code") != 0:
            fail("app template: %s" % json.dumps(rh.mask(tpl), ensure_ascii=False)[:200])
        else:
            got = {str(x.get("nodeId")) for x in (tpl.get("data") or {}).get("nodeInfoList", [])}
            need = {"336", "138", "378", "383"} | set(IMAGE_SLOTS)
            miss = sorted(need - got)
            if miss:
                fail("app %s lacks input nodes %s; the app changed, update IMAGE_SLOTS/build_node_info"
                     % (rh.app, ", ".join(miss)))
            else:
                ok("app %s '%s': all input nodes present" % (rh.app, (tpl.get("data") or {}).get("webappName")))
    else:
        lc = _local()
        try:
            ss = lc.system_stats()
        except RuntimeError as e:
            fail(str(e))
            return 1
        dev = (ss.get("devices") or [{}])[0]
        ok("ComfyUI %s at %s, %s %.0f GB" % ((ss.get("system") or {}).get("comfyui_version"), lc.URL,
                                             dev.get("name"), (dev.get("vram_total") or 0) / 2 ** 30))
        if not os.path.exists(lc.TEMPLATE_PATH):
            fail("no local template at %s: run the workflow once in ComfyUI, then `swap_run.py setup-local`"
                 % lc.TEMPLATE_PATH)
        else:
            tpl, meta = lc.load_template()
            probs = lc.problems(tpl, lc.object_info())
            for p_ in probs:
                fail("template: " + p_)
            if not probs:
                res = lc.resolution(tpl)
                ok("template %s (%d nodes) from %s: target %s MP, reference video %s MP, tested clip %s" % (
                    lc.TEMPLATE_PATH, len(tpl), meta.get("source"), res.get("375"), res.get("366"),
                    "%.2fs %s" % (meta["tested_duration"], meta.get("tested_size", ""))
                    if meta.get("tested_duration") else "unknown"))
    print("doctor: %s" % ("ready" if not bad else "%d problem(s)" % len(bad)))
    return 1 if bad else 0


def cmd_setup_local(a):
    """Save the API graph of a working local run as the template for the local backend."""
    global BACKEND
    BACKEND = "local"
    lc = _local()
    if a.from_file:
        g = json.load(open(a.from_file, encoding="utf-8"))
        if isinstance(g, dict) and "nodes" in g and "links" in g:
            raise SystemExit("%s is an editor workflow; give the API format (ComfyUI: Workflow > Export (API)) or "
                             "run the workflow once and call setup-local without --from" % a.from_file)
        g = g.get("prompt", g) if isinstance(g, dict) and "prompt" in g and is_api(g.get("prompt")) else g
        if not lc.is_api_graph(g):
            raise SystemExit("%s is not an API-format graph" % a.from_file)
        source, pid = os.path.abspath(a.from_file), None
    else:
        if a.prompt_id:
            it = lc._req("GET", "/history/" + a.prompt_id).get(a.prompt_id) or {}
            p = it.get("prompt") or []
            g = p[2] if len(p) > 2 else None
            if (it.get("status") or {}).get("status_str") != "success":
                raise SystemExit("prompt %s did not finish successfully" % a.prompt_id)
            pid = a.prompt_id
        else:
            pid, g = lc.last_success()
        if not g:
            raise SystemExit("no successful run of this workflow in ComfyUI /history. Open "
                             "assets/h3-motion-transfer-local.json in ComfyUI, fix models/nodes for your machine, "
                             "run it on one of your clips until it succeeds, then run setup-local again")
        source = "ComfyUI history %s" % pid
    probs = lc.problems(g, lc.object_info())
    if probs:
        raise SystemExit("cannot use this graph:\n  " + "\n  ".join(probs))
    meta = {"source": source, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"), "resolution": lc.resolution(g)}
    vid = (g["336"].get("inputs") or {}).get("video")
    if isinstance(vid, str) and vid:
        sub, name = (vid.rsplit("/", 1) if "/" in vid else ("", vid))
        url = lc.URL + "/view?" + __import__("urllib.parse").parse.urlencode(
            {"filename": name, "subfolder": sub, "type": "input"})
        pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                             "stream=width,height:format=duration", "-of", "json", url],
                            capture_output=True, text=True)
        try:
            j = json.loads(pr.stdout)
            meta["tested_duration"] = round(float(j["format"]["duration"]), 3)
            st0 = j["streams"][0]
            meta["tested_size"] = "%dx%d" % (st0["width"], st0["height"])
        except Exception:
            pass
        meta["tested_clip"] = vid
    path = lc.save_template(g, meta)
    print("saved local template: %s" % path)
    print("  source %s | target %s MP | reference video %s MP | tested clip %s" % (
        source, meta["resolution"].get("375"), meta["resolution"].get("366"),
        "%.2fs %s" % (meta["tested_duration"], meta.get("tested_size", "")) if meta.get("tested_duration") else "?"))
    return 0


def is_api(g):
    return isinstance(g, dict) and bool(g) and all(isinstance(v, dict) and "class_type" in v for v in g.values())


def cmd_cancel(a):
    set_backend(a.backend)
    task = a.task
    if not task and a.out and a.id:
        task = load(os.path.join(a.out, "state.json"), {"segs": {}})["segs"].get(a.id, {}).get("taskId")
    if not task:
        raise SystemExit("give --task <id> or --out <run> --id <segment>")
    r = _local().cancel(task) if BACKEND == "local" else _rh().cancel(task)
    print(json.dumps(mask(r), ensure_ascii=False))
    return 0


def cmd_lint(a):
    jobs = []  # (prompt path, measured shots or None, ctx)
    if a.file:
        shots = None
        if a.video:
            shots = seg_shots({"path": a.video})
        jobs = [(p, shots, False) for p in a.file]
    else:
        if not a.out:
            raise SystemExit("lint needs --out <run> or --file <prompt.txt> [--video <source>]")
        plan = json.load(open(a.plan or os.path.join(a.out, "plan.json"), encoding="utf-8"))
        prompt_dir = a.prompt_dir or os.path.join(a.out, "prompts")
        jobs = [(os.path.join(prompt_dir, s["id"] + ".txt"), seg_shots(s), s.get("ctx", False), s["id"])
                for s in plan["segments"]]
    jobs = [j if len(j) == 4 else j + (None,) for j in jobs]
    cast = load(os.path.join(a.out, "cast.json"), {}) if a.out else {}
    rc, cards = 0, {}
    for path, shots, ctx, sid in jobs:
        n_chars = len(cast[sid]) if sid in cast else a.chars
        n_img = None if n_chars is None else n_chars + (1 if a.background else 0)
        if not os.path.exists(path):
            print("MISSING %s" % path)
            rc = 1
            continue
        with open(path, encoding="utf-8") as f:
            text = f.read()
        errs, warns = lint_prompt(text, n_img, shots, ctx, n_chars)
        print("%s %s%s" % ("FAIL" if errs else "OK  ", path,
                           "  (cast: chars %s)" % ",".join(map(str, cast[sid])) if sid in cast else ""))
        for e in errs:
            print("  ERROR  " + e)
        for w in warns:
            print("  WARN   " + w)
        if errs:
            rc = 1
        sdm = re.search(r"(?ms)^subject_definitions:\s*$(.*?)^summary:\s*$", text)
        if sdm:
            # compare appearance cards only (Subject / Picture numbers shift when a segment drops a character)
            for line in sdm.group(1).splitlines():
                m = SUBJ_RE.match(line)
                if m and ":" in m.group(2):
                    card = CARD_END_RE.split(m.group(2).split(":", 1)[1])[0].strip()
                    cards.setdefault(card[:40], set()).add(card)
    drift = [k for k, v in cards.items() if len(v) > 1]
    if drift:
        print("WARN   an appearance card differs across files (starts: %s); keep each card identical"
              % " | ".join(drift))
    return rc


def _lagcmp():
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location("lagcmp", os.path.join(here, "lagcmp.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check_segment(seg, outp, out_dir, timing=True):
    """Cuts + timing + one source|output pair sheet for a finished segment.

    verdict ok / warn / drift. Timing uses a robust fit; a few unmatched points inside
    a static wide shot are reported, not treated as a speed change."""
    s = sd.analyze(seg["path"])
    o = sd.analyze(outp)
    r = sd.compare_cuts(s, o)
    r["frames"] = o["frames"]
    r["expected"] = seg.get("frames24") or s["frames"]
    if timing:
        lc = _lagcmp()
        _, _, rows = lc.align(seg["path"], outp)
        r.update(lc.robust(rows))
        if r["unmatched"] * 2 > r["n"]:
            # most points did not match at all: the fit is not evidence of a speed change
            r["timing_unreliable"] = True
            if r["verdict"] == "ok":
                r["verdict"] = "warn"
        elif not (0.95 <= r["speed"] <= 1.05) or r["max_lag"] > 15:
            r["verdict"] = "drift"
        elif r["max_lag"] > 7 and r["verdict"] == "ok":
            r["verdict"] = "warn"
    if abs(r["frames"] - r["expected"]) > 1:
        r["verdict"] = "drift"
    if len(s["entries"]) > 1:
        r["order_src"], r["order_out"] = sd.shot_order(seg["path"], outp)
    d = os.path.join(out_dir, "checks")
    os.makedirs(d, exist_ok=True)
    r["sheet"] = sd.make_pairs(seg["path"], outp, s["entries"], os.path.join(d, seg["id"] + ".jpg"), seg["id"])
    return r


def fmt_check(seg_id, r):
    if r["offsets_fr"] or not r["src"]:
        cuts = "cut offsets(fr) %s" % (" ".join("%+d" % x for x in r["offsets_fr"]) or "-")
    elif r.get("raw_match"):
        cuts = "shots %d->%d but every raw hard cut matches (folding differs; extra raw cut %s)" % (
            len(r["src"]) + 1, len(r["out"]) + 1, " ".join(map(str, r["raw_extra"])) or "-")
    else:
        cuts = "shots %d->%d missing %s extra %s" % (len(r["src"]) + 1, len(r["out"]) + 1,
                                                   " ".join(map(str, r["missing"])) or "-",
                                                   " ".join(map(str, r["extra"])) or "-")
    t = ""
    if "speed" in r:
        t = "  speed %.3f max|lag| %d mean %.1f unmatched %d/%d%s" % (
            r["speed"], r["max_lag"], r["mean_lag"], r["unmatched"], r["n"],
            " (timing unreliable, judge by eye)" if r.get("timing_unreliable") else "")
    order = ""
    if r.get("order_src"):
        order = "\n         shot order  source %s\n                     output %s" % (r["order_src"], r["order_out"])
    return "%-8s %-5s frames %d/%d  %s%s  pairs: %s%s" % (
        seg_id, r["verdict"].upper(), r["frames"], r["expected"], cuts, t, r["sheet"], order)


def cmd_check(a):
    plan = json.load(open(a.plan or os.path.join(a.out, "plan.json"), encoding="utf-8"))
    seg_dir = os.path.join(a.out, "segments")
    rc = 0
    for seg in plan["segments"]:
        if a.id and seg["id"] not in a.id:
            continue
        outp = a.output if a.output else os.path.join(seg_dir, seg["id"] + ".mp4")
        if not os.path.exists(outp):
            print("%-8s no output" % seg["id"])
            continue
        r = check_segment(seg, outp, a.out)
        rc = rc or (1 if r["verdict"] == "drift" else 0)
        print(fmt_check(seg["id"], r))
    return rc


def cmd_assemble(a):
    plan = json.load(open(a.plan or os.path.join(a.out, "plan.json"), encoding="utf-8"))
    return assemble(plan, a.out or plan["out"])


def main(argv=None):
    p = argparse.ArgumentParser(prog="swap_run")
    sub = p.add_subparsers(dest="cmd", required=True)

    be = dict(choices=BACKENDS, help="cn / ai (RunningHub site) or local (own ComfyUI); default env H3SWAP_BACKEND")

    d = sub.add_parser("doctor", help="check tools, key / app or ComfyUI + local template")
    d.add_argument("--backend", **be)
    d.set_defaults(fn=cmd_doctor)

    sl = sub.add_parser("setup-local", help="save the API graph of a working local run as the local template")
    sl.add_argument("--from", dest="from_file", help="API-format workflow file (ComfyUI Export (API))")
    sl.add_argument("--prompt-id", help="use this /history entry instead of the newest successful run")
    sl.set_defaults(fn=cmd_setup_local)

    s = sub.add_parser("scan")
    s.add_argument("--folder", required=True)
    s.add_argument("--out")
    s.add_argument("--backend", **be)
    s.set_defaults(fn=cmd_scan)

    c = sub.add_parser("cancel", help="cancel a submitted task")
    c.add_argument("--backend", **be)
    c.add_argument("--task")
    c.add_argument("--out")
    c.add_argument("--id")
    c.set_defaults(fn=cmd_cancel)

    r = sub.add_parser("run")
    r.add_argument("--out", required=True)
    r.add_argument("--plan")
    r.add_argument("--prompt-dir")
    r.add_argument("--char", action="append", default=[], help="character reference image, repeatable, maps to <Picture 1..N>")
    r.add_argument("--background", help="optional background reference image, maps to <Picture N+1>")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--cast", action="append", help="<segment id>=<char index>[,...]: characters sent to that "
                   "segment, in <Picture> order (1-based --char index); saved to <run>/cast.json")
    r.add_argument("--backend", **be)
    r.add_argument("--only", action="append", help="run only these segment id(s), repeatable; no assemble, "
                   "prints a CHECK line per finished segment")
    r.add_argument("--continue-on-failure", action="store_true",
                   help="record FAILED/GONE/TIMEOUT segments and continue to later segments")
    r.add_argument("--no-lint", action="store_true", help="skip the prompt lint gate (only on explicit user request)")
    r.set_defaults(fn=cmd_run)

    li = sub.add_parser("lint")
    li.add_argument("--out")
    li.add_argument("--plan")
    li.add_argument("--prompt-dir")
    li.add_argument("--file", action="append", help="lint a single prompt file, repeatable")
    li.add_argument("--video", help="with --file: source clip to check [Shot] lines against")
    li.add_argument("--chars", type=int, help="number of character images (enables <Picture N> range check)")
    li.add_argument("--background", action="store_true", help="a background image follows the character images")
    li.set_defaults(fn=cmd_lint)

    ck = sub.add_parser("check")
    ck.add_argument("--out", required=True)
    ck.add_argument("--plan")
    ck.add_argument("--id", action="append", help="segment id(s) to check (default: all finished)")
    ck.add_argument("--output", help="check this output file instead of segments/<id>.mp4 (use with one --id)")
    ck.set_defaults(fn=cmd_check)

    a2 = sub.add_parser("assemble")
    a2.add_argument("--out", required=True)
    a2.add_argument("--plan")
    a2.set_defaults(fn=cmd_assemble)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        sys.exit(2)
