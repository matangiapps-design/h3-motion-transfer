#!/usr/bin/env python
"""Local ComfyUI backend for swap_run.py (stdlib only).

The local graph is not rebuilt from the editor file. `swap_run.py setup-local` takes the API graph of a
run that already succeeded on this ComfyUI (from /history, or an "Export (API)" file) and saves it as the
template. Every segment reuses that graph and only sets the input nodes (source video, prompt, context
switch, previous output, reference images), so models, accelerator nodes and resolution (375 target
megapixels, 366 reference-video megapixels) stay exactly as the user tested them.

Env: COMFYUI_URL (default http://127.0.0.1:8188); H3SWAP_LOCAL_WORKFLOW (template path, default
~/.h3swap/local_workflow_api.json).
"""
from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid

URL = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")
TEMPLATE_PATH = os.environ.get("H3SWAP_LOCAL_WORKFLOW") or os.path.join(
    os.path.expanduser("~"), ".h3swap", "local_workflow_api.json")
# input nodes swap_run sets (same ids as the RunningHub apps)
REQUIRED = {"336": "VHS_LoadVideo", "138": "PrimitiveStringMultiline", "378": "PrimitiveBoolean",
            "383": "LoadVideo"}
# LoadImage slot nodes in <Picture N> order -> MiniMaxH3ReferenceToVideo ref_images.ref_image_<i>
IMAGE_SLOTS = ["137", "139", "142", "311", "312", "314", "313", "315", "316"]
RESOLUTION = {"375": "target megapixels", "366": "reference video megapixels"}
OUTPUT_NODE = "298"
VIDEO_EXT = (".mp4", ".webm", ".mov", ".mkv")
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost: never via a proxy


class ComfyError(RuntimeError):
    def __init__(self, code, body):
        self.code, self.body = code, body
        super().__init__("ComfyUI HTTP %s: %s" % (code, summarize(body)))


def summarize(body):
    """One line out of a /prompt rejection (error + per-node validation errors)."""
    if not isinstance(body, dict):
        return str(body)[:400]
    out = []
    e = body.get("error")
    if isinstance(e, dict):
        out.append(("%s %s" % (e.get("message", ""), e.get("details", ""))).strip())
    for nid, ne in (body.get("node_errors") or {}).items():
        for x in ne.get("errors", []):
            out.append("node %s %s: %s %s" % (nid, ne.get("class_type", ""), x.get("message", ""),
                                              x.get("details", "")))
    return "; ".join(out)[:900] or json.dumps(body, ensure_ascii=False)[:400]


def _req(method, path, body=None, raw=None, ctype=None, timeout=60):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(URL + path, data=data, method=method)
    req.add_header("Content-Type", ctype or "application/json")
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            txt = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")
        try:
            j = json.loads(txt)
        except json.JSONDecodeError:
            j = {"raw": txt[:800]}
        raise ComfyError(e.code, j)
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        raise RuntimeError("ComfyUI not reachable at %s (%s); start it or set COMFYUI_URL" % (URL, e))
    return json.loads(txt) if txt.strip() else {}


def system_stats():
    return _req("GET", "/system_stats", timeout=15)


def object_info():
    return _req("GET", "/object_info", timeout=180)


def is_api_graph(g):
    return isinstance(g, dict) and bool(g) and all(isinstance(v, dict) and "class_type" in v for v in g.values())


def problems(g, info=None):
    """What stops this API graph from being the template (empty list = usable)."""
    out = []
    for nid, ct in REQUIRED.items():
        if nid not in g:
            out.append("node %s (%s) missing: keep the workflow's input node ids" % (nid, ct))
        elif g[nid].get("class_type") != ct:
            out.append("node %s is %s, expected %s" % (nid, g[nid].get("class_type"), ct))
    if not ref_node(g):
        out.append("no MiniMaxH3ReferenceToVideo node")
    if OUTPUT_NODE not in g:
        out.append("output node %s (SaveVideo) missing" % OUTPUT_NODE)
    if info is not None:
        miss = sorted({n["class_type"] for n in g.values() if n["class_type"] not in info})
        if miss:
            out.append("node types not installed in this ComfyUI: " + ", ".join(miss))
    return out


def last_success():
    """(prompt_id, API graph) of the newest successful run of this workflow in /history."""
    h = _req("GET", "/history?max_items=200", timeout=60)
    items = sorted(h.items(), key=lambda kv: -((kv[1].get("prompt") or [0])[0] or 0))
    for pid, it in items:
        st = it.get("status") or {}
        if st.get("status_str") != "success" or not st.get("completed"):
            continue
        p = it.get("prompt") or []
        g = p[2] if len(p) > 2 else None
        if is_api_graph(g) and not problems(g):
            return pid, g
    return None, None


def ref_node(g):
    return next((k for k, n in g.items() if n.get("class_type") == "MiniMaxH3ReferenceToVideo"), None)


def resolution(g):
    return {nid: (g.get(nid, {}).get("inputs") or {}).get("value") for nid in RESOLUTION}


def save_template(g, meta):
    os.makedirs(os.path.dirname(TEMPLATE_PATH), exist_ok=True)
    with open(TEMPLATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "prompt": g}, f, ensure_ascii=False, indent=1)
    return TEMPLATE_PATH


def load_template():
    try:
        with open(TEMPLATE_PATH, encoding="utf-8") as f:
            d = json.load(f)
    except OSError:
        raise SystemExit("no local workflow template at %s: run the workflow once in ComfyUI on your own clip, "
                         "then `python scripts/swap_run.py setup-local` (https://github.com/wjc573/h3-motion-transfer)" % TEMPLATE_PATH)
    return d["prompt"], d.get("meta", {})


def upload(path, dry=False):
    """Copy a file into ComfyUI's input folder (content-hashed name, idempotent) -> loader value."""
    with open(path, "rb") as f:
        blob = f.read()
    name = "h3swap_%s%s" % (hashlib.sha256(blob).hexdigest()[:16], os.path.splitext(path)[1].lower())
    if dry:
        return name
    b = "----h3swap" + uuid.uuid4().hex
    parts = [("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (b, k, v)).encode()
             for k, v in (("type", "input"), ("overwrite", "true"))]
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"%s\"\r\n"
                  "Content-Type: application/octet-stream\r\n\r\n" % (b, name)).encode())
    parts += [blob, ("\r\n--%s--\r\n" % b).encode()]
    r = _req("POST", "/upload/image", raw=b"".join(parts), ctype="multipart/form-data; boundary=" + b,
             timeout=600)
    return (r["subfolder"] + "/" + r["name"]) if r.get("subfolder") else r["name"]


def build(template, node_info, image_slots):
    """Template graph with the segment's inputs set. Resolution nodes keep the tested values; image
    loaders without an image are removed together with their links (optional ref_images inputs)."""
    g = json.loads(json.dumps(template))
    ref = ref_node(g)
    drop = set()
    for x in node_info:
        nid, field, val = str(x["nodeId"]), x["fieldName"], x["fieldValue"]
        if nid in RESOLUTION:
            continue
        if nid in image_slots and val in ("", None):
            drop.add(nid)
            continue
        if nid not in g and nid in IMAGE_SLOTS and ref:
            # the tested run left this slot empty, so ComfyUI dropped its loader: add it back
            g[nid] = {"class_type": "LoadImage", "inputs": {"image": val}}
            g[ref]["inputs"]["ref_images.ref_image_%d" % IMAGE_SLOTS.index(nid)] = [nid, 0]
            continue
        if nid not in g:
            raise SystemExit("local template has no node %s (%s); keep the workflow's input node ids" % (nid, field))
        g[nid].setdefault("inputs", {})[field] = val
    for nid in drop:
        g.pop(nid, None)
    for n in g.values():
        for k, v in list((n.get("inputs") or {}).items()):
            if isinstance(v, list) and len(v) == 2 and str(v[0]) in drop:
                del n["inputs"][k]
    return g


def submit(g):
    r = _req("POST", "/prompt", body={"prompt": g, "client_id": "h3swap-" + uuid.uuid4().hex[:8]}, timeout=120)
    if r.get("node_errors"):
        raise ComfyError(400, r)
    return r["prompt_id"]


def view_url(f):
    return URL + "/view?" + urllib.parse.urlencode(
        {"filename": f["filename"], "subfolder": f.get("subfolder", ""), "type": f.get("type", "output")})


def _videos(outputs):
    order = [OUTPUT_NODE] + [k for k in outputs if k != OUTPUT_NODE]
    res = []
    for k in order:
        for v in (outputs.get(k) or {}).values():
            for f in (v if isinstance(v, list) else []):
                if isinstance(f, dict) and str(f.get("filename", "")).lower().endswith(VIDEO_EXT):
                    res.append({"url": view_url(f), "filename": f["filename"]})
    return res[:1]


def _from_history(pid):
    it = _req("GET", "/history/" + pid, timeout=60).get(pid)
    if not it:
        return None
    st = it.get("status") or {}
    if st.get("status_str") == "error":
        msgs = [m[1] for m in st.get("messages", []) if m and m[0] in ("execution_error", "execution_interrupted")]
        return {"status": "FAILED", "errorCode": None, "results": [], "usage": None, "raw": msgs or st}
    if st.get("completed") or st.get("status_str") == "success":
        return {"status": "SUCCESS", "errorCode": None, "results": _videos(it.get("outputs") or {}),
                "usage": None, "raw": st}
    return {"status": "RUNNING", "errorCode": None, "results": [], "usage": None, "raw": st}


def poll(pid):
    """Normalised {'status', 'errorCode', 'results': [{'url', 'filename'}], 'usage', 'raw'}."""
    r = _from_history(pid)
    if r:
        return r
    q = _req("GET", "/queue", timeout=30)
    if any(x[1] == pid for x in q.get("queue_running", [])):
        return {"status": "RUNNING", "errorCode": None, "results": [], "usage": None, "raw": {}}
    if any(x[1] == pid for x in q.get("queue_pending", [])):
        return {"status": "QUEUED", "errorCode": None, "results": [], "usage": None, "raw": {}}
    r = _from_history(pid)  # it may have finished between the two calls
    return r or {"status": "GONE", "errorCode": "not in ComfyUI queue or history", "results": [],
                 "usage": None, "raw": {}}


def download(url, dest):
    with _OPENER.open(url, timeout=600) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    return dest


def cancel(pid):
    q = _req("GET", "/queue", timeout=30)
    if any(x[1] == pid for x in q.get("queue_running", [])):
        _req("POST", "/interrupt", body={"prompt_id": pid})
    _req("POST", "/queue", body={"delete": [pid]})
    return {"cancelled": pid}
