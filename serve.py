"""Локальный сервер конспекта ОС: отдаёт сайт и выполняет примеры (xv6 в QEMU) на удалённой Linux-машине по SSH.

Быстрый старт (в папке конспекта):
    python serve.py                         # по умолчанию: ssh ora7 (ВМ ora7-lab), сайт на http://127.0.0.1:8360/
    python serve.py --check                 # проверить SSH и всё, что нужно на удалённой машине

Свой SSH (любой Linux с QEMU и RISC-V тулчейном):
    python serve.py --host 192.168.1.50 --user student --key ~/.ssh/id_ed25519
    python serve.py --host myserver --user student --ask-password      # пароль спросит при запуске
    python serve.py --init-config            # создать serve.config.json и отредактировать его

Порядок настроек: аргументы командной строки > переменные окружения OS_SSH_* > serve.config.json > значения по умолчанию.
Подробно — в README.md.

Безопасность: сервер слушает ТОЛЬКО 127.0.0.1, на каждый запуск — случайный токен, проверяются Host/Origin.
/api/run умеет:
  kind=xv6   — команды шелла xv6: собирает рабочую копию, запускает `make qemu`, подаёт команды, выходит (Ctrl-A x);
  kind=prog  — своя пользовательская программа user/<имя>.c в отдельной копии, сборка и запуск в xv6;
  kind=sh    — shell на удалённой машине в рабочей копии, но ТОЛЬКО текст, дословно совпадающий с блоком ```run-sh из конспекта.
Нужен только стандартный Python 3.8+ и клиент OpenSSH (ssh) в PATH.
"""
import argparse, base64, getpass, glob, http.server, json, os, re, secrets, shutil, subprocess, sys, tempfile, threading, time, webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(HERE, "site")
TOKEN = secrets.token_urlsafe(24)
LOCK = threading.Lock()
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][AB0-2]|\r")

DEFAULTS = {
    "host": "ora7",              # алиас из ~/.ssh/config или адрес; "ora7" — ВМ ora7-lab на этом компьютере
    "ssh_port": None,            # порт SSH (None — из ~/.ssh/config или 22)
    "user": None,                # пользователь (None — из ~/.ssh/config или текущий)
    "key": None,                 # путь к приватному ключу
    "password": None,            # пароль (лучше --ask-password или переменная OS_SSH_PASSWORD; ключ надёжнее)
    "ssh_options": [],           # дополнительные опции ssh, например ["StrictHostKeyChecking=accept-new"]
    "src": None,                 # где лежит клон xv6 на удалённой машине (None — /mnt/shared/xv6-riscv для ora7, иначе ~/xv6-riscv)
    "work_dir": "~/xv6-work",    # рабочая копия для примеров (клон не меняется)
    "play_dir": "~/xv6-play",    # копия для своих программ (run-prog)
    "auto_clone": True,          # если клона нет — git clone + checkout нужного коммита
    "clone_url": "https://github.com/mit-pdos/xv6-riscv.git",
    "clone_commit": "fa2ddcb7ca87",   # коммит, на который ссылается конспект (номера строк)
    "vm": None,                  # имя ВМ VirtualBox для автозапуска (None — "ora7-lab" для host=ora7, иначе не запускать)
    "vm_start": None,            # команда запуска ВМ (None — ora7-up.cmd -n, если есть)
    "http_port": 8360,           # порт сайта на 127.0.0.1
}
ENV = {"host": "OS_SSH_HOST", "ssh_port": "OS_SSH_PORT", "user": "OS_SSH_USER", "key": "OS_SSH_KEY",
       "password": "OS_SSH_PASSWORD", "src": "OS_XV6_SRC"}
CFG = dict(DEFAULTS)
_ASKPASS_DIR = None

# ---------------------------------------------------------------- удалённые скрипты
# Тулчейн: Makefile xv6 сам находит префикс (riscv64-unknown-elf-, riscv64-linux-gnu-, …).
# Команды конспекта написаны с riscv64-unknown-elf-*: если такого нет, подставляем найденный префикс.
TOOL_SHIM = r"""
if ! command -v riscv64-unknown-elf-objdump >/dev/null 2>&1; then
  for __p in riscv64-elf- riscv64-linux-gnu- riscv64-unknown-linux-gnu- riscv64-none-elf-; do
    if command -v ${__p}objdump >/dev/null 2>&1; then
      for __t in objdump readelf nm gcc gdb size as ld objcopy addr2line; do
        command -v ${__p}${__t} >/dev/null 2>&1 && eval "riscv64-unknown-elf-${__t}() { ${__p}${__t} \"\$@\"; }"
      done
      break
    fi
  done
  if ! command -v gdb-multiarch >/dev/null 2>&1; then :; else
    command -v riscv64-unknown-elf-gdb >/dev/null 2>&1 || eval 'riscv64-unknown-elf-gdb() { gdb-multiarch "$@"; }'
  fi
fi
"""

ENSURE_SRC = r"""
SRC={src}
if [ ! -d "$SRC" ]; then
  if [ "{auto_clone}" = "1" ] && command -v git >/dev/null 2>&1; then
    echo "[нет клона xv6 в $SRC — клонирую {clone_url} @ {commit}]"
    git clone -q {clone_url} "$SRC" && (cd "$SRC" && git checkout -q {commit})
  else
    echo "[ошибка: нет клона xv6 в $SRC; укажите --src или включите auto_clone]"; exit 3
  fi
fi
"""

XV6_SCRIPT = r"""
set -e
{ensure_src}
W={work}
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

CHECK_SCRIPT = r"""
echo "uname: $(uname -sr)"
for c in bash make python3 git timeout bc; do printf '%-10s ' "$c:"; command -v $c || echo "НЕТ"; done
printf '%-10s ' "qemu:"; (qemu-system-riscv64 --version 2>/dev/null | head -1) || echo "НЕТ qemu-system-riscv64"
__tc=""
for __p in riscv64-unknown-elf- riscv64-elf- riscv64-linux-gnu- riscv64-unknown-linux-gnu- riscv64-none-elf-; do
  if command -v ${__p}gcc >/dev/null 2>&1; then __tc=$__p; break; fi
done
printf '%-10s ' "toolchain:"; [ -n "$__tc" ] && echo "${__tc}gcc ($(${__tc}gcc -dumpversion))" || echo "НЕТ riscv64-*-gcc"
printf '%-10s ' "gdb:"; (command -v ${__tc}gdb || command -v gdb-multiarch) || echo "нет (нужен только для отладки)"
SRC=@@SRC@@
printf '%-10s ' "xv6 src:"; if [ -d "$SRC" ]; then echo "$SRC ($(cd "$SRC" && git log --oneline -1 2>/dev/null || echo 'не git'))"; else echo "НЕТ $SRC (будет склонирован при первом запуске: auto_clone)"; fi
"""


def rpath(p):
    """~/x → "$HOME"/x для bash (тильда в кавычках не раскрывается)."""
    p = p or ""
    if p.startswith("~/"):
        return '"$HOME"/' + shlex_quote(p[2:])
    return shlex_quote(p)


def shlex_quote(s):
    import shlex
    return shlex.quote(s)


# ---------------------------------------------------------------- SSH
def askpass_env():
    """Переменные окружения для входа по паролю без интерактива (OpenSSH ≥ 8.4: SSH_ASKPASS_REQUIRE=force)."""
    global _ASKPASS_DIR
    if not CFG.get("password"):
        return None
    if _ASKPASS_DIR is None:
        _ASKPASS_DIR = tempfile.mkdtemp(prefix="os_askpass_")
        py = os.path.join(_ASKPASS_DIR, "askpass.py")
        open(py, "w", encoding="utf-8").write("import os, sys\nsys.stdout.write(os.environ.get('OS_SITE_SSH_PW', '') + '\\n')\n")
        if os.name == "nt":
            helper = os.path.join(_ASKPASS_DIR, "askpass.cmd")
            open(helper, "w").write(f'@"{sys.executable}" "{py}"\r\n')
        else:
            helper = os.path.join(_ASKPASS_DIR, "askpass.sh")
            open(helper, "w").write(f'#!/bin/sh\nexec "{sys.executable}" "{py}"\n')
            os.chmod(helper, 0o700)
        CFG["_askpass"] = helper
    env = dict(os.environ)
    env.update(SSH_ASKPASS=CFG["_askpass"], SSH_ASKPASS_REQUIRE="force", DISPLAY=env.get("DISPLAY", "dummy:0"),
               OS_SITE_SSH_PW=CFG["password"])
    return env


def ssh_base(batch=True):
    cmd = ["ssh", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=30", "-o", "LogLevel=ERROR"]
    if CFG.get("password"):
        cmd += ["-o", "PreferredAuthentications=password,keyboard-interactive,publickey", "-o", "NumberOfPasswordPrompts=1"]
    elif batch:
        cmd += ["-o", "BatchMode=yes"]
    if CFG.get("ssh_port"):
        cmd += ["-p", str(CFG["ssh_port"])]
    if CFG.get("key"):
        cmd += ["-i", os.path.expanduser(CFG["key"]), "-o", "IdentitiesOnly=yes"]
    for o in CFG.get("ssh_options") or []:
        cmd += ["-o", o]
    target = CFG["host"] if not CFG.get("user") else f'{CFG["user"]}@{CFG["host"]}'
    return cmd + [target]


def ssh_run(remote_cmd, stdin_bytes=b"", timeout=60):
    p = subprocess.run(ssh_base() + [remote_cmd], input=stdin_bytes, capture_output=True,
                       timeout=timeout, env=askpass_env())
    return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")


def ssh_ok():
    try:
        return ssh_run("true", timeout=25)[0] == 0
    except Exception:
        return False


def run_script(script, data, timeout):
    """Скрипт передаётся аргументом (base64), stdin остаётся под данные (команды для xv6)."""
    b = base64.b64encode((TOOL_SHIM + script).encode()).decode()
    rc, out = ssh_run(f"echo {b} | base64 -d > /tmp/os_site.$$.sh; bash /tmp/os_site.$$.sh; r=$?; rm -f /tmp/os_site.$$.sh; exit $r",
                      data.encode(), timeout)
    return out


def ensure_src_snippet():
    return ENSURE_SRC.format(src=rpath(CFG["src"]), auto_clone="1" if CFG.get("auto_clone") else "0",
                             clone_url=shlex_quote(CFG["clone_url"]), commit=shlex_quote(CFG["clone_commit"]))


# ---------------------------------------------------------------- ВМ (только для локальной VirtualBox)
def vboxmanage():
    for p in (shutil.which("VBoxManage"), r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe"):
        if p and os.path.exists(p):
            return p
    return None


def ensure_target(log):
    if ssh_ok():
        return
    vm = CFG.get("vm")
    if vm:
        start = CFG.get("vm_start")
        vbm = vboxmanage()
        if not start and vbm:
            start = [vbm, "startvm", vm, "--type", "headless"]
        if start:
            log.append(f"[ВМ {vm} не отвечает — запускаю, это ~1,5 мин]")
            subprocess.run(start if isinstance(start, list) else start, shell=isinstance(start, str),
                           capture_output=True, timeout=300)
            for _ in range(60):
                if ssh_ok():
                    return
                time.sleep(5)
    raise RuntimeError(f"нет SSH-доступа к {CFG['host']}: проверьте `python serve.py --check`")


# ---------------------------------------------------------------- запуск примеров
def allowed_sh():
    blocks = set()
    for f in glob.glob(os.path.join(HERE, "**", "*.md"), recursive=True):
        txt = open(f, encoding="utf-8").read().replace("\r\n", "\n")
        for m in re.finditer(r"```run-sh[^\n]*\n(.*?)```", txt, re.S):
            blocks.add(m.group(1).rstrip("\n").strip())
    return blocks


def ensure_cfg():
    """Если serve импортирован как модуль (без main), применить настройки по умолчанию + serve.config.json + OS_SSH_*."""
    global CFG
    if CFG.get("src") is None:
        empty = argparse.Namespace(config=None, ssh_option=None, no_vm=False, no_clone=False, ask_password=False,
                                   **{k: None for k in ("host", "ssh_port", "user", "key", "password", "src",
                                                        "work_dir", "play_dir", "vm", "http_port")})
        CFG = load_config(empty)


def run(kind, data):
    ensure_cfg()
    log = []
    ensure_target(log)
    ens = ensure_src_snippet()
    if kind == "xv6":
        text = data.get("text", "")
        if len(text) > 4000 or re.search(r"[\x00-\x08\x0b-\x1f]", text):
            raise ValueError("слишком длинный ввод или управляющие символы")
        # каждый запуск — с чистым fs.img, чтобы результаты прошлых запусков не мешали
        out = run_script(XV6_SCRIPT.format(ensure_src=ens, work=rpath(CFG["work_dir"]), prep="rm -f fs.img", extra=""),
                         text + "\n", 600)
    elif kind == "prog":
        name, code = data.get("name", ""), data.get("code", "")
        cmds = data.get("text", "") or name
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,15}", name):
            raise ValueError("имя программы: латиница, цифры, _ (до 16 символов)")
        if len(code) > 30000 or "__OS_SITE_EOF__" in code:
            raise ValueError("код слишком длинный")
        prep = PROG_PREP.format(name=name, code=code)
        out = run_script(XV6_SCRIPT.format(ensure_src=ens, work=rpath(CFG["play_dir"]), prep=prep, extra=f"EXTRA={name}"),
                         cmds + "\n", 600)
    elif kind == "sh":
        text = data.get("text", "").rstrip("\n").strip()
        if text not in allowed_sh():
            raise ValueError("эта команда не из конспекта: изменённые shell-команды запускать нельзя (выполните вручную по ssh)")
        head = f"set -e\n{ens}\nW={rpath(CFG['work_dir'])}\n[ -d \"$W\" ] || cp -r \"$SRC\" \"$W\"\ncd \"$W\"\n"
        out = run_script(head + text + "\n", "", 600)
    else:
        raise ValueError("неизвестный тип запуска")
    out = ANSI.sub("", out)
    if len(out) > 200000:
        out = out[:200000] + "\n…[обрезано]"
    return "\n".join(log + [out])


# ---------------------------------------------------------------- HTTP
class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=SITE, **k)

    def log_message(self, fmt, *args):
        sys.stderr.write("  " + fmt % args + "\n")

    def _host_ok(self):
        port = CFG["http_port"]
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        ok_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        return host in ok_hosts and (origin is None or origin in {f"http://{h}" for h in ok_hosts})

    def do_GET(self):
        if not self._host_ok():
            self.send_error(403); return
        if self.path in ("/", "/index.html") or self.path.startswith("/?") or self.path.startswith("/#"):
            html = open(os.path.join(SITE, "index.html"), encoding="utf-8").read()
            html = html.replace('<meta name="run-token" content="">', f'<meta name="run-token" content="{TOKEN}">')
            for fn in ("content.js", "app.js", "style.css"):  # сброс кэша браузера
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
        if self.path.split("?")[0].endswith((".js", ".css")):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):
        if self.path != "/api/run" or not self._host_ok() or self.headers.get("X-Run-Token") != TOKEN:
            self.send_error(403); return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(min(n, 100000)).decode("utf-8"))
            if not LOCK.acquire(timeout=600):
                raise RuntimeError("удалённая машина занята другим запуском")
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


# ---------------------------------------------------------------- настройки
def load_config(args):
    cfg = dict(DEFAULTS)
    path = args.config or os.path.join(HERE, "serve.config.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        unknown = set(data) - set(DEFAULTS) - {"_comment"}
        if unknown:
            print(f"! неизвестные ключи в {os.path.basename(path)}: {', '.join(sorted(unknown))}")
        cfg.update({k: v for k, v in data.items() if k in DEFAULTS})
        cfg["_config_file"] = path
    for k, var in ENV.items():
        if os.environ.get(var):
            cfg[k] = os.environ[var]
    for k in ("host", "ssh_port", "user", "key", "password", "src", "work_dir", "play_dir", "vm", "http_port"):
        v = getattr(args, k, None)
        if v is not None:
            cfg[k] = v
    if args.ssh_option:
        cfg["ssh_options"] = list(cfg.get("ssh_options") or []) + args.ssh_option
    if args.no_vm:
        cfg["vm"] = ""
    if args.no_clone:
        cfg["auto_clone"] = False
    if args.ask_password:
        cfg["password"] = getpass.getpass(f"Пароль SSH для {cfg.get('user') or ''}@{cfg['host']}: ")
    # значения по умолчанию, зависящие от хоста
    is_ora7 = cfg["host"] == "ora7"
    if cfg.get("src") is None:
        cfg["src"] = "/mnt/shared/xv6-riscv" if is_ora7 else "~/xv6-riscv"
    if cfg.get("vm") is None:
        cfg["vm"] = "ora7-lab" if is_ora7 else ""
    if cfg.get("vm_start") is None and cfg["vm"] == "ora7-lab" and os.path.exists(r"D:\VirtualMachines\bin\ora7-up.cmd"):
        cfg["vm_start"] = ["cmd", "/c", r"D:\VirtualMachines\bin\ora7-up.cmd", "-n"]
    cfg["http_port"] = int(cfg["http_port"])
    return cfg


def init_config(path):
    if os.path.exists(path):
        print(f"{path} уже есть — не перезаписываю."); return
    tpl = {
        "_comment": "Настройки serve.py. null — значение по умолчанию. Пароль сюда лучше не писать: используйте --ask-password или OS_SSH_PASSWORD.",
        "host": "ora7", "ssh_port": None, "user": None, "key": None, "password": None, "ssh_options": [],
        "src": None, "work_dir": "~/xv6-work", "play_dir": "~/xv6-play", "auto_clone": True,
        "clone_url": DEFAULTS["clone_url"], "clone_commit": DEFAULTS["clone_commit"],
        "vm": None, "vm_start": None, "http_port": 8360,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(tpl, f, ensure_ascii=False, indent=2)
    print(f"Создан {path}. Отредактируйте host/user/key и запустите: python serve.py --check")


def describe():
    who = f"{CFG['user']}@" if CFG.get("user") else ""
    port = f":{CFG['ssh_port']}" if CFG.get("ssh_port") else ""
    auth = "пароль" if CFG.get("password") else (f"ключ {CFG['key']}" if CFG.get("key") else "ключ/агент по умолчанию")
    vm = f", ВМ {CFG['vm']} (автозапуск)" if CFG.get("vm") else ""
    src = CFG["src"]
    cf = f"\n  конфиг:   {CFG['_config_file']}" if CFG.get("_config_file") else ""
    return f"  SSH:      {who}{CFG['host']}{port} ({auth}){vm}\n  xv6:      {src}  →  рабочие копии {CFG['work_dir']}, {CFG['play_dir']}{cf}"


def check():
    print("Настройки:\n" + describe())
    print("\n[1/2] SSH-подключение…")
    log = []
    try:
        ensure_target(log)
    except Exception as e:
        for l in log:
            print(" ", l)
        print(f"  ОШИБКА: {e}")
        try:
            rc, out = ssh_run("true", timeout=25)
            print("  ssh сказал:", out.strip()[-400:] or f"код {rc}")
        except Exception as e2:
            print("  ssh:", e2)
        return 1
    print("  OK")
    print("[2/2] Удалённая машина:")
    script = CHECK_SCRIPT.replace("@@SRC@@", rpath(CFG["src"]))
    out = run_script(script, "", 60)
    print("\n".join("  " + l for l in out.strip().splitlines()))
    bad = [l for l in out.splitlines() if "НЕТ" in l and "xv6 src" not in l]
    print("\nВсё готово." if not bad else "\nНе хватает: установите отмеченное «НЕТ» (см. README.md, раздел «Своя машина»).")
    return 0 if not bad else 2


def main():
    global CFG
    ap = argparse.ArgumentParser(description="Сайт конспекта ОС + запуск примеров xv6 по SSH. Подробно: README.md")
    g = ap.add_argument_group("SSH")
    g.add_argument("--host", help="хост или алиас из ~/.ssh/config (по умолчанию ora7)")
    g.add_argument("--ssh-port", type=int, dest="ssh_port", help="порт SSH")
    g.add_argument("--user", help="пользователь SSH")
    g.add_argument("--key", help="путь к приватному ключу")
    g.add_argument("--password", help="пароль SSH (виден в списке процессов — лучше --ask-password)")
    g.add_argument("--ask-password", action="store_true", help="спросить пароль SSH при запуске")
    g.add_argument("--ssh-option", action="append", metavar="OPT", help="доп. опция ssh, напр. StrictHostKeyChecking=accept-new")
    x = ap.add_argument_group("xv6 на удалённой машине")
    x.add_argument("--src", help="путь к клону xv6 (по умолчанию /mnt/shared/xv6-riscv для ora7, иначе ~/xv6-riscv)")
    x.add_argument("--workdir", dest="work_dir", help="рабочая копия (по умолчанию ~/xv6-work)")
    x.add_argument("--playdir", dest="play_dir", help="копия для своих программ (по умолчанию ~/xv6-play)")
    x.add_argument("--no-clone", action="store_true", help="не клонировать xv6 автоматически")
    x.add_argument("--vm", help="ВМ VirtualBox для автозапуска (по умолчанию ora7-lab только для host=ora7)")
    x.add_argument("--no-vm", action="store_true", help="не запускать ВМ автоматически")
    s = ap.add_argument_group("сервер")
    s.add_argument("--port", type=int, dest="http_port", help="порт сайта на 127.0.0.1 (по умолчанию 8360)")
    s.add_argument("--no-browser", action="store_true", help="не открывать браузер")
    s.add_argument("--config", help="файл настроек (по умолчанию serve.config.json рядом с serve.py)")
    s.add_argument("--init-config", action="store_true", help="создать шаблон serve.config.json и выйти")
    s.add_argument("--check", action="store_true", help="проверить SSH и окружение на удалённой машине и выйти")
    args = ap.parse_args()

    if args.init_config:
        init_config(args.config or os.path.join(HERE, "serve.config.json")); return 0
    CFG = load_config(args)
    if args.check:
        return check()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", CFG["http_port"]), H)
    url = f"http://127.0.0.1:{CFG['http_port']}/"
    print(f"Конспект ОС: {url}   (Ctrl+C — остановить)\n{describe()}")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if _ASKPASS_DIR:
            shutil.rmtree(_ASKPASS_DIR, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
