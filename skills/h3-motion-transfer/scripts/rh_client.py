#!/usr/bin/env python
"""RunningHub AI-app client used by swap_run.py (stdlib only).

Site / app, chosen by env H3SWAP_BACKEND (or swap_run --backend):
  cn -> https://www.runninghub.cn  app 2118009753799585793
  ai -> https://www.runninghub.ai  app 2118009882855600130
Both apps wrap the same graph with the same input nodeIds. An API key belongs to one site's account and
only sees that site's apps; the other site's app id answers 901 WEBAPP_NOT_EXISTS.

Key: env RUNNINGHUB_API_KEY, else the first line of ~/.runninghub/api_key. Never printed (see mask()).
Proxy: env RUNNINGHUB_PROXY ("" = direct); unset = the standard HTTP(S)_PROXY variables.
"""
from __future__ import annotations

import json
import mimetypes
import os
import time
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlencode

SITES = {"cn": ("https://www.runninghub.cn", "2118009753799585793"),
         "ai": ("https://www.runninghub.ai", "2118009882855600130")}
KEY_FILE = os.path.join(os.path.expanduser("~"), ".runninghub", "api_key")


def load_key():
    k = os.environ.get("RUNNINGHUB_API_KEY", "").strip()
    if k:
        return k
    try:
        with open(KEY_FILE, encoding="utf-8") as f:
            return f.readline().strip()
    except OSError:
        return ""


class RH:
    def __init__(self, site, key=None):
        if site not in SITES:
            raise SystemExit("unknown RunningHub site %r (use cn or ai)" % site)
        self.site = site
        self.base, self.app = SITES[site]
        self.key = key or load_key()
        if not self.key:
            raise SystemExit("no RunningHub API key: set env RUNNINGHUB_API_KEY to a key of your %s account "
                             "(or write it to %s)" % (self.base, KEY_FILE))

    def mask(self, obj):
        k = self.key
        if isinstance(obj, str):
            return obj.replace(k, k[:4] + "***" + k[-2:]) if k else obj
        if isinstance(obj, dict):
            return {a: self.mask(b) for a, b in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [self.mask(v) for v in obj]
        return obj

    @staticmethod
    def _opener():
        p = os.environ.get("RUNNINGHUB_PROXY")
        if p is None:
            return urllib.request.build_opener()
        return urllib.request.build_opener(urllib.request.ProxyHandler({"http": p, "https": p} if p else {}))

    def _call(self, method, path, body=None, params=None, raw=None, ctype=None, timeout=180, attempts=4):
        url = self.base + path + ("?" + urlencode(params) if params else "")
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        last = None
        for i in range(attempts):
            req = urllib.request.Request(url, data=data, method=method)
            req.add_header("Host", self.base.split("//")[-1])
            req.add_header("Authorization", "Bearer " + self.key)
            req.add_header("Content-Type", ctype or "application/json")
            try:
                with self._opener().open(req, timeout=timeout) as r:
                    txt = r.read().decode("utf-8", "replace")
                try:
                    return json.loads(txt)
                except json.JSONDecodeError:
                    return {"code": -1, "msg": "non-json response", "raw": txt[:500]}
            except urllib.error.HTTPError as e:
                last = e
                if e.code in (502, 503, 504) and i < attempts - 1:
                    time.sleep(2 ** i)
                    continue
                return {"code": -1, "msg": "HTTP %s" % e.code, "raw": e.read()[:500].decode("utf-8", "replace")}
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last = e  # transient proxy/TLS hiccup: retry, then surface it
                if i < attempts - 1:
                    time.sleep(2 ** i)
                    continue
        raise RuntimeError("network error talking to %s: %s" % (self.base, last))

    def account(self):
        return self._call("POST", "/uc/openapi/accountStatus", body={"apiKey": self.key})

    def template(self, app=None):
        """GET /api/webapp/apiCallDemo -> {webappName, nodeInfoList[...]} of an app."""
        return self._call("GET", "/api/webapp/apiCallDemo",
                          params={"apiKey": self.key, "webappId": str(app or self.app)})

    def upload(self, path):
        """POST /task/openapi/upload (multipart, <= 30 MB) -> data.fileName for a loader node."""
        boundary = "----h3swap" + uuid.uuid4().hex
        name = os.path.basename(path)
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            blob = f.read()
        parts = [("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, k, v)).encode()
                 for k, v in (("apiKey", self.key), ("fileType", "input"))]
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n"
                      "Content-Type: %s\r\n\r\n" % (boundary, name, ctype)).encode("utf-8"))
        parts += [blob, ("\r\n--%s--\r\n" % boundary).encode()]
        return self._call("POST", "/task/openapi/upload", raw=b"".join(parts),
                          ctype="multipart/form-data; boundary=" + boundary, timeout=600)

    def run(self, node_info_list, instance=None, app=None):
        body = {"apiKey": self.key, "webappId": str(app or self.app), "nodeInfoList": node_info_list}
        if instance:
            body["instanceType"] = instance
        return self._call("POST", "/task/openapi/ai-app/run", body=body)

    def status(self, task):
        return self._call("POST", "/task/openapi/status", body={"apiKey": self.key, "taskId": str(task)})

    def outputs(self, task):
        return self._call("POST", "/task/openapi/outputs", body={"apiKey": self.key, "taskId": str(task)})

    def cancel(self, task):
        return self._call("POST", "/task/openapi/cancel", body={"apiKey": self.key, "taskId": str(task)})

    def download(self, url, dest_dir, name=None):
        os.makedirs(dest_dir, exist_ok=True)
        path = os.path.join(dest_dir, name or os.path.basename(url.split("?")[0]) or "output_%d.mp4" % time.time())
        req = urllib.request.Request(url, headers={"User-Agent": "h3swap"})
        with self._opener().open(req, timeout=600) as r, open(path, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        return path
