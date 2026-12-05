"""Р›РѕРєР°Р»СЊРЅС‹Р№ СЃРµСЂРІРµСЂ РєРѕРЅСЃРїРµРєС‚Р° РћРЎ: РѕС‚РґР°С‘С‚ СЃР°Р№С‚ Рё РІС‹РїРѕР»РЅСЏРµС‚ РїСЂРёРјРµСЂС‹ РІ Р’Рњ ora7-lab (xv6 РІ QEMU).

Р—Р°РїСѓСЃРє (РІ РїР°РїРєРµ РєРѕРЅСЃРїРµРєС‚Р°):   python serve.py            в†’ РѕС‚РєСЂРѕРµС‚ http://127.0.0.1:8360/
                               python serve.py --port 9000 --no-browser
РќСѓР¶РµРЅ С‚РѕР»СЊРєРѕ СЃС‚Р°РЅРґР°СЂС‚РЅС‹Р№ Python 3. РЎР»СѓС€Р°РµС‚ РўРћР›Р¬РљРћ 127.0.0.1, РЅР° РєР°Р¶РґС‹Р№ Р·Р°РїСѓСЃРє вЂ” СЃР»СѓС‡Р°Р№РЅС‹Р№ С‚РѕРєРµРЅ,
РїСЂРѕРІРµСЂСЏСЋС‚СЃСЏ Host/Origin. Р§С‚Рѕ СѓРјРµРµС‚ /api/run:
  kind=xv6   вЂ” РєРѕРјР°РЅРґС‹ РґР»СЏ С€РµР»Р»Р° xv6: СЃРѕР±РёСЂР°РµС‚ ~/xv6-work, Р·Р°РїСѓСЃРєР°РµС‚ `make qemu`, РїРѕРґР°С‘С‚ РєРѕРјР°РЅРґС‹, РІС‹С…РѕРґРёС‚ (Ctrl-A x);
  kind=prog  вЂ” СЃРІРѕСЏ РїРѕР»СЊР·РѕРІР°С‚РµР»СЊСЃРєР°СЏ РїСЂРѕРіСЂР°РјРјР°: user/<РёРјСЏ>.c РІ ~/xv6-play, СЃР±РѕСЂРєР° Рё Р·Р°РїСѓСЃРє РІ xv6;
  kind=sh    вЂ” shell РІ Р’Рњ (~/xv6-work), РЅРѕ С‚РѕР»СЊРєРѕ С‚РµРєСЃС‚, РґРѕСЃР»РѕРІРЅРѕ СЃРѕРІРїР°РґР°СЋС‰РёР№ СЃ Р±Р»РѕРєРѕРј ```run-sh РёР· РєРѕРЅСЃРїРµРєС‚Р°.
Р’Рњ РїРѕРґРЅРёРјР°РµС‚СЃСЏ СЃР°РјР° (ora7-up.cmd -n), РµСЃР»Рё РІС‹РєР»СЋС‡РµРЅР°. Р’С‹РєР»СЋС‡РёС‚СЊ: ora7-down.
"""
import http.server, json, os, re, secrets, subprocess, sys, threading, time, glob, webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(HERE, "site")
PORT = 8360
TOKEN = secrets.token_urlsafe(24)
LOCK = threading.Lock()
VBM = r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe"
UP = r"D:\VirtualMachines\bin\ora7-up.cmd"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][AB0-2]|\r")

XV6_SCRIPT = r"""
set -e
SRC=/mnt/shared/xv6-riscv
W=~/{work}
[ -d "$W" ] || cp -r "$SRC" "$W"
cd "$W"
{prep}
make -s kernel/kernel fs.img {extra} 2>&1 | tail -n 30
cat > /tmp/xv6cmds.$$
cat > /tmp/xv6drv.py <<'__DRV_EOF__'
# Драйвер шелла xv6: ждёт приглашение "$ " перед каждой командой (а не фиксированные паузы).
import os, sys, select, subprocess, time
cmds = [l.rstrip("\n") for l in open(sys.argv[1]) if l.strip()]
p = subprocess.Popen(["make", "-s", "qemu"] + sys.argv[2:], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
fd = p.stdout.fileno()
out = sys.stdout.buffer if hasattr(sys.stdout, "buffer") else sys.stdout
tail = b""
def wait_prompt(timeout):
    global tail
    end = time.time() + timeout
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.5)
        if r:
            d = os.read(fd, 4096)
            if not d:
                return False
            out.write(d); out.flush()
            tail = (tail + d)[-64:]
            if tail.endswith(b"$ "):
                tail = b""
                return True
    return False
ok = wait_prompt(120)
for c in cmds:
    if not ok:
        out.write(b"\n[timeout: shell prompt not seen]\n"); break
    p.stdin.write((c + "\n").encode()); p.stdin.flush()
    ok = wait_prompt(90)
p.stdin.write(b"\x01x"); p.stdin.flush()
try:
    p.wait(15)
except Exception:
    p.kill()
__DRV_EOF__
timeout 600 python3 /tmp/xv6drv.py /tmp/xv6cmds.$$ {extra} 2>&1 || true
rm -f /tmp/xv6cmds.$$
"""

PROG_PREP = r"""
grep -q '^# os-site EXTRA' Makefile || sed -i '/^fs.img:/i # os-site EXTRA\nifdef EXTRA\nUPROGS += $(foreach p,$(EXTRA),$U/_$(p))\nendif\n' Makefile
cat > user/{name}.c <<'__OS_SITE_EOF__'
{code}
__OS_SITE_EOF__
rm -f fs.img
"""


def vm_running():
    try:
        out = subprocess.run([VBM, "list", "runningvms"], capture_output=True, text=True, timeout=20).stdout
        return '"ora7-lab"' in out
    except Exception:
        return False


def ensure_vm(log):
    if vm_running() and ssh_ok():
        return
    log.append("[Р’Рњ ora7-lab РІС‹РєР»СЋС‡РµРЅР° вЂ” Р·Р°РїСѓСЃРєР°СЋ, СЌС‚Рѕ ~1,5 РјРёРЅ]")
    subprocess.run(["cmd", "/c", UP, "-n"], capture_output=True, timeout=300)
    for _ in range(60):
        if ssh_ok():
            return
        time.sleep(5)
    raise RuntimeError("ssh ora7 РЅРµ РѕС‚РІРµС‡Р°РµС‚")


def ssh_ok():
    try:
        return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "ora7", "true"],
                              capture_output=True, timeout=20).returncode == 0
    except Exception:
        return False


def ssh(script, stdin_text, timeout):
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", "ora7", "bash -s"], input=(script + "\n" + stdin_text).encode(),
                       capture_output=True, timeout=timeout)
    return (p.stdout + p.stderr).decode("utf-8", "replace")


def ssh_with_stdin(script, data, timeout):
    # СЃРєСЂРёРїС‚ РїРµСЂРµРґР°С‘Рј Р°СЂРіСѓРјРµРЅС‚РѕРј (base64), Р° stdin РѕСЃС‚Р°РІР»СЏРµРј РїРѕРґ РєРѕРјР°РЅРґС‹ РґР»СЏ xv6
    import base64
    b = base64.b64encode(script.encode()).decode()
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", "ora7", f"echo {b} | base64 -d > /tmp/os_site.sh; bash /tmp/os_site.sh"],
                       input=data.encode(), capture_output=True, timeout=timeout)
    return (p.stdout + p.stderr).decode("utf-8", "replace")


def allowed_sh():
    blocks = set()
    for f in glob.glob(os.path.join(HERE, "**", "*.md"), recursive=True):
        txt = open(f, encoding="utf-8").read().replace("\r\n", "\n")
        for m in re.finditer(r"```run-sh[^\n]*\n(.*?)```", txt, re.S):
            blocks.add(m.group(1).rstrip("\n").strip())
    return blocks


def run(kind, data):
    log = []
    ensure_vm(log)
    if kind == "xv6":
        text = data.get("text", "")
        if len(text) > 4000 or re.search(r"[\x00-\x08\x0b-\x1f]", text):
            raise ValueError("СЃР»РёС€РєРѕРј РґР»РёРЅРЅС‹Р№ РІРІРѕРґ РёР»Рё СѓРїСЂР°РІР»СЏСЋС‰РёРµ СЃРёРјРІРѕР»С‹")
        # каждый запуск — с чистым fs.img, чтобы результаты прошлых запусков не мешали
        out = ssh_with_stdin(XV6_SCRIPT.format(work="xv6-work", prep="rm -f fs.img", extra="", delay="1.5"), text + "\n", 600)
    elif kind == "prog":
        name, code = data.get("name", ""), data.get("code", "")
        cmds = data.get("text", "") or name
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,15}", name):
            raise ValueError("РёРјСЏ РїСЂРѕРіСЂР°РјРјС‹: Р»Р°С‚РёРЅРёС†Р°, С†РёС„СЂС‹, _ (РґРѕ 16)")
        if len(code) > 30000 or "__OS_SITE_EOF__" in code:
            raise ValueError("РєРѕРґ СЃР»РёС€РєРѕРј РґР»РёРЅРЅС‹Р№")
        prep = PROG_PREP.format(name=name, code=code)
        out = ssh_with_stdin(XV6_SCRIPT.format(work="xv6-play", prep=prep, extra=f"EXTRA={name}", delay="1.5"), cmds + "\n", 400)
    elif kind == "sh":
        text = data.get("text", "").rstrip("\n").strip()
        if text not in allowed_sh():
            raise ValueError("СЌС‚Р° РєРѕРјР°РЅРґР° РЅРµ РёР· РєРѕРЅСЃРїРµРєС‚Р° вЂ” РёР·РјРµРЅС‘РЅРЅС‹Рµ shell-РєРѕРјР°РЅРґС‹ Р·Р°РїСѓСЃРєР°С‚СЊ РЅРµР»СЊР·СЏ (Р·Р°РїСѓСЃС‚Рё РІСЂСѓС‡РЅСѓСЋ: ssh ora7)")
        out = ssh("set -e\n[ -d ~/xv6-work ] || cp -r /mnt/shared/xv6-riscv ~/xv6-work\ncd ~/xv6-work\n", text + "\n", 400)
    else:
        raise ValueError("РЅРµРёР·РІРµСЃС‚РЅС‹Р№ С‚РёРї")
    out = ANSI.sub("", out)
    if len(out) > 200000:
        out = out[:200000] + "\nвЂ¦[РѕР±СЂРµР·Р°РЅРѕ]"
    return "\n".join(log + [out])


class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=SITE, **k)

    def log_message(self, fmt, *args):
        sys.stderr.write("  " + fmt % args + "\n")

    def _host_ok(self):
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        ok_hosts = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        return host in ok_hosts and (origin is None or origin in {f"http://{h}" for h in ok_hosts})

    def do_GET(self):
        if not self._host_ok():
            self.send_error(403); return
        if self.path in ("/", "/index.html") or self.path.startswith("/?") or self.path.startswith("/#"):
            html = open(os.path.join(SITE, "index.html"), encoding="utf-8").read()
            html = html.replace('<meta name="run-token" content="">', f'<meta name="run-token" content="{TOKEN}">')
            # сброс кэша браузера: ?v=<время изменения файла>
            for fn in ("content.js", "app.js", "style.css"):
                try:
                    v = int(os.path.getmtime(os.path.join(SITE, fn)))
                    html = html.replace(f'"{fn}"', f'"{fn}?v={v}"')
                except OSError:
                    pass
            b = html.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers(); self.wfile.write(b); return
        return super().do_GET()

    def end_headers(self):
        if self.path.endswith((".js", ".css")):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):
        if self.path != "/api/run" or not self._host_ok() or self.headers.get("X-Run-Token") != TOKEN:
            self.send_error(403); return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(min(n, 100000)).decode("utf-8"))
            if not LOCK.acquire(timeout=600):
                raise RuntimeError("Р’Рњ Р·Р°РЅСЏС‚Р° РґСЂСѓРіРёРј Р·Р°РїСѓСЃРєРѕРј")
            try:
                res = {"ok": True, "out": run(data.get("kind"), data)}
            finally:
                LOCK.release()
        except Exception as e:
            res = {"ok": False, "error": str(e), "out": ""}
        b = json.dumps(res, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)


def main():
    global PORT
    if "--port" in sys.argv:
        PORT = int(sys.argv[sys.argv.index("--port") + 1])
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H)
    url = f"http://127.0.0.1:{PORT}/"
    print(f"РљРѕРЅСЃРїРµРєС‚ РћРЎ: {url}   (Ctrl+C вЂ” РѕСЃС‚Р°РЅРѕРІРёС‚СЊ)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
