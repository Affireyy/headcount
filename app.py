#!/usr/bin/env python3
"""
Headcount: lists the Python web apps listening on this machine.

Lists every Python web app that is listening on a TCP port on this machine,
with title, port, cloudflared URL, script path, memory, CPU, uptime, user and
systemd service.

Run as root (or with sudo) so processes owned by other users are visible.

    pip install flask psutil --break-system-packages
    sudo python3 app.py
"""
import glob
import json
import os
import re
import socket
import subprocess
import time
import urllib.request

import psutil
from flask import Flask, jsonify, redirect, render_template, url_for

PORT = int(os.environ.get("DASH_PORT", "5050"))
HERE = os.path.dirname(os.path.abspath(__file__))
# Optional manual mapping, e.g. {"5000": "https://example.com"}
URL_OVERRIDES = os.path.join(HERE, "urls.json")

PY_NAMES = ("python", "gunicorn", "uwsgi", "flask", "waitress", "hypercorn", "uvicorn")
PREFERRED_PAGES = ("index.html", "home.html", "main.html")
SKIP_PAGES = ("base.html", "layout.html", "_base.html")

app = Flask(__name__)

_proc_cache = {}
_title_cache = {}
_cf_cache = {"t": 0, "data": {}}


# ---------------------------------------------------------------- helpers

def mod_to_path(name, cwd):
    rel = name.replace(".", "/")
    for cand in (rel + ".py", os.path.join(rel, "__init__.py")):
        p = os.path.join(cwd, cand)
        if os.path.exists(p):
            return p
    return os.path.join(cwd, rel + ".py")


def find_script(proc):
    """Return (script_path_or_None, cwd) for a process."""
    try:
        cmd = proc.cmdline()
    except psutil.Error:
        cmd = []
    try:
        cwd = proc.cwd()
    except psutil.Error:
        cwd = ""

    args = cmd[1:]
    for a in args:
        if a.endswith(".py"):
            p = a if os.path.isabs(a) else os.path.join(cwd, a)
            return os.path.normpath(p), cwd

    for a in args:  # gunicorn / waitress style  module:callable
        m = re.match(r"^([A-Za-z_][\w.]*):[\w.()]+$", a)
        if m:
            return mod_to_path(m.group(1), cwd), cwd

    for i, a in enumerate(args):  # flask --app name
        if a == "--app" and i + 1 < len(args):
            return mod_to_path(args[i + 1].split(":")[0], cwd), cwd
        if a.startswith("--app="):
            return mod_to_path(a[6:].split(":")[0], cwd), cwd

    try:
        fa = proc.environ().get("FLASK_APP")
        if fa:
            return mod_to_path(fa.replace(".py", "").split(":")[0], cwd), cwd
    except psutil.Error:
        pass
    return None, cwd


def systemd_unit(pid):
    """Name of the .service unit the process belongs to, or None."""
    try:
        with open("/proc/%d/cgroup" % pid) as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    for line in lines:
        path = line.split(":", 2)[-1]
        for part in reversed(path.strip("/").split("/")):
            if part.endswith(".service") and not re.match(r"user@\d+\.service$", part):
                return part
    return None


TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


def clean_title(html):
    m = TITLE_RE.search(html)
    if not m:
        return None
    t = " ".join(m.group(1).split())
    if not t or "{{" in t or "{%" in t:  # unrendered Jinja
        return None
    return t


def title_from_files(base):
    pages = []
    for sub in ("templates", "static", ""):
        d = os.path.join(base, sub) if sub else base
        pages += sorted(glob.glob(os.path.join(d, "*.html")))
    if not pages:
        return None
    by_name = {os.path.basename(p): p for p in reversed(pages)}
    main = next((by_name[n] for n in PREFERRED_PAGES if n in by_name), None)
    candidates = [main] if main else [
        p for p in pages if os.path.basename(p) not in SKIP_PAGES
    ]
    for p in candidates:
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                t = clean_title(f.read(65536))
        except OSError:
            continue
        if t:
            return t
    return None


def title_from_http(port):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=1.5) as r:
            return clean_title(r.read(65536).decode("utf-8", "replace"))
    except Exception:
        return None


def get_title(script, cwd, port):
    key = (script, port)
    hit = _title_cache.get(key)
    if hit and time.time() - hit[0] < (60 if hit[1] else 15):
        return hit[1]
    base = os.path.dirname(script) if script else cwd
    title = (title_from_files(base) if base else None) or title_from_http(port) or ""
    _title_cache[key] = (time.time(), title)
    return title


def cloudflared_urls():
    """port -> public URL, from cloudflared configs and quick tunnels."""
    if time.time() - _cf_cache["t"] < 30:
        return _cf_cache["data"]
    urls = {}

    patterns = []
    for d in ("/etc/cloudflared", "/root/.cloudflared", "/home/*/.cloudflared"):
        patterns += [d + "/*.yml", d + "/*.yaml"]
    for pat in patterns:
        for path in glob.glob(pat):
            try:
                text = open(path, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            host = None
            for line in text.splitlines():
                m = re.search(r"hostname:\s*([^\s#]+)", line)
                if m:
                    host = m.group(1).strip("\"'")
                    continue
                m = re.search(r"service:\s*\w+://[^/\s:]+:(\d+)", line)
                if m and host:
                    urls[int(m.group(1))] = "https://" + host
                if "service:" in line:
                    host = None

    for p in psutil.process_iter(["name", "cmdline", "pid"]):
        try:
            if p.info["name"] != "cloudflared":
                continue
            cmd = p.info["cmdline"] or []
        except psutil.Error:
            continue
        target = None
        for i, a in enumerate(cmd):
            if a == "--url" and i + 1 < len(cmd):
                target = cmd[i + 1]
            elif a.startswith("--url="):
                target = a[6:]
        m = re.search(r":(\d+)", target or "")
        if not m:
            continue
        port, url = int(m.group(1)), None
        unit = systemd_unit(p.info["pid"])
        if unit:
            try:
                out = subprocess.run(
                    ["journalctl", "-u", unit, "-n", "300", "--no-pager", "-o", "cat"],
                    capture_output=True, text=True, timeout=3).stdout
                found = re.findall(r"https://[\w-]+\.trycloudflare\.com", out)
                url = found[-1] if found else None
            except Exception:
                pass
        urls.setdefault(port, url or "quick tunnel (URL not found in logs)")

    try:
        with open(URL_OVERRIDES) as f:
            for k, v in json.load(f).items():
                urls[int(k)] = v
    except (OSError, ValueError):
        pass

    _cf_cache.update(t=time.time(), data=urls)
    return urls


def is_python_like(proc):
    try:
        name = proc.name().lower()
    except psutil.Error:
        return False
    return name.startswith(PY_NAMES)


def tree_stats(proc):
    """Memory (bytes) and CPU % of a process and its children (gunicorn workers etc.)."""
    mem, cpu = 0, 0.0
    try:
        procs = [proc] + proc.children(recursive=True)
    except psutil.Error:
        procs = [proc]
    for q in procs:
        try:
            c = _proc_cache.get(q.pid)
            if c is None or c.create_time() != q.create_time():
                _proc_cache[q.pid] = c = q
                cpu += c.cpu_percent(interval=0.2)  # first sample needs a window
            else:
                cpu += c.cpu_percent(interval=None)
            mem += c.memory_info().rss
        except psutil.Error:
            continue
    return mem, cpu


def fmt_uptime(sec):
    sec = int(sec)
    d, r = divmod(sec, 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    if d:
        return "%dd %dh" % (d, h)
    if h:
        return "%dh %dm" % (h, m)
    if m:
        return "%dm %ds" % (m, s)
    return "%ds" % s


# ---------------------------------------------------------------- data

def collect():
    by_port = {}
    try:
        conns = psutil.net_connections(kind="tcp")
    except psutil.AccessDenied:
        conns = []
    for c in conns:
        if c.status == psutil.CONN_LISTEN and c.pid:
            by_port.setdefault(c.laddr.port, set()).add(c.pid)

    cf = cloudflared_urls()
    rows, live = [], set()
    for port, pids in sorted(by_port.items()):
        procs = []
        for pid in pids:
            try:
                p = psutil.Process(pid)
            except psutil.Error:
                continue
            if is_python_like(p):
                procs.append(p)
        if not procs:
            continue
        pidset = {p.pid for p in procs}
        # pick the master: the listener whose parent is not also a listener
        masters = [p for p in procs if p.ppid() not in pidset] or procs
        proc = min(masters, key=lambda p: p.pid)
        live.add(proc.pid)

        script, cwd = find_script(proc)
        unit = systemd_unit(proc.pid)
        mem, cpu = tree_stats(proc)
        try:
            user = proc.username()
        except psutil.Error:
            user = "?"
        rows.append({
            "title": get_title(script, cwd, port),
            "port": port,
            "url": cf.get(port, ""),
            "path": script or (cwd and cwd + " (script not detected)") or "unknown",
            "mem_mb": round(mem / 1048576, 1),
            "cpu": round(cpu, 1),
            "uptime": fmt_uptime(time.time() - proc.create_time()),
            "user": user,
            "systemd": bool(unit),
            "service": unit or "",
            "pid": proc.pid,
        })

    for pid in list(_proc_cache):
        if pid not in live and not psutil.pid_exists(pid):
            del _proc_cache[pid]
    return rows


@app.route("/api/sites")
def api_sites():
    return jsonify({
        "host": socket.gethostname(),
        "root": os.geteuid() == 0,
        "sites": collect(),
    })


@app.route("/favicon.ico")
def favicon():
    return redirect(url_for("static", filename="favicon-32.png"), code=301)


@app.route("/")
def index():
    return render_template("index.html")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, threaded=True)