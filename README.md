# Операционные системы — интерактивный конспект

Конспект курса «Операционные системы» (ВМК МГУ, филиал в Душанбе, осень 2026, лектор П. Шкенев) по видеозаписям занятий. Ядро [xv6-riscv](https://github.com/mit-pdos/xv6-riscv) на RISC-V, эмулятор QEMU.

Это сайт с Markdown-исходниками. В нём можно переходить по коду xv6, смотреть схемы механизмов и запускать примеры: шелл xv6, свои программы на C, `objdump`, gdb. Примеры выполняются на Linux-машине по SSH. По умолчанию это ВМ `ora7`, но можно подключить любую свою.

## Содержание

| путь | что |
|---|---|
| `index.md`, `exam.md`, `sources.md`, `glossary.md` | главная, экзамен (программа и ответы на 28 вопросов), литература, указатель определений |
| `lectures/L00…L22-*.md` | занятия по датам: L0 и L20б — по рукописной тетради однокурсника (записей нет), L3б — запись 07.10, найденная позже |
| `topics/T00…T03-*.md` | сквозные разборы: загрузка, виртуальная память, системный вызов, блокировки и планирование |
| `practice/P01-*.md` | сборка, запуск и отладка xv6 |
| `site/` | готовый сайт: `index.html`, `app.js`, `style.css`, `content.js` (все страницы и исходники xv6) |
| `serve.py` | локальный сервер: отдаёт сайт и выполняет примеры по SSH |
| `tools/` | скрипты пересборки `content.js` и указателя определений |

---

## 1. Только почитать

Откройте `site/index.html` в браузере. Нужен интернет: библиотеки marked, highlight.js и mermaid грузятся с CDN. Кнопки «▶ Запустить» в этом режиме выключены, рядом с ними написано, как выполнить команду вручную.

Markdown-файлы можно читать прямо в IntelliJ IDEA или Obsidian (схемы — Mermaid).

## 2. Запуск с примерами — по умолчанию (`ssh ora7`)

Нужен Python 3.8+ (только стандартная библиотека) и клиент OpenSSH (`ssh`; в Windows 10/11 он встроен).

```powershell
cd конспект
python serve.py            # откроет http://127.0.0.1:8360/
python serve.py --check    # проверить SSH и всё нужное на удалённой машине
```

По умолчанию сервер ходит на `ssh ora7` — это ВМ `ora7-lab` (VirtualBox) из `~/.ssh/config`, где xv6 лежит в `/mnt/shared/xv6-riscv`. Если ВМ выключена, сервер запустит её сам (VirtualBox, около 1,5 минут).

## 3. Своя машина по SSH

Подойдёт любой Linux: ВМ, WSL, сервер, ноутбук одногруппника. Нужно, чтобы на нём было:

| что | зачем | Ubuntu 24.04 / Debian 12 |
|---|---|---|
| QEMU **≥ 7.2** с RISC-V (`qemu-system-riscv64`) | запуск xv6 | `qemu-system-misc` |
| RISC-V тулчейн (`riscv64-unknown-elf-*` или `riscv64-linux-gnu-*`) | сборка ядра | `gcc-riscv64-linux-gnu binutils-riscv64-linux-gnu` |
| `make`, `bc`, `git`, `python3`, `timeout` | сборка, проверка версии QEMU, автоклон, драйвер шелла | `build-essential bc git python3` |
| gdb (по желанию) | отладка | `gdb-multiarch` |

```bash
sudo apt install git build-essential bc python3 qemu-system-misc gcc-riscv64-linux-gnu binutils-riscv64-linux-gnu gdb-multiarch
```

> В Ubuntu 22.04 QEMU слишком старый (6.2), а Makefile xv6 требует 7.2. Подробнее про установку на других системах — в [MIT 6.1810 Tools](https://pdos.csail.mit.edu/6.1810/2025/tools.html).

Клон xv6 на удалённой машине делать не обязательно. Если его нет по пути `--src` (по умолчанию `~/xv6-riscv`), сервер сам сделает `git clone` и переключится на коммит `fa2ddcb`, на который ссылается конспект (номера строк совпадут). Сам клон сервер не меняет: примеры выполняются в рабочих копиях `~/xv6-work` и `~/xv6-play`.

### 3.1. Вход по ключу (рекомендуется)

```powershell
python serve.py --host 192.168.1.50 --user student --key ~/.ssh/id_ed25519 --check
python serve.py --host 192.168.1.50 --user student --key ~/.ssh/id_ed25519
```

Порт, если не 22: `--ssh-port 2222`. Ключ можно создать и установить так:

```powershell
ssh-keygen -t ed25519 -f $HOME\.ssh\xv6_key
type $HOME\.ssh\xv6_key.pub | ssh student@192.168.1.50 "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys"
```

Удобнее всего завести алиас в `~/.ssh/config` — тогда хватит `--host mybox`:

```
Host mybox
    HostName 192.168.1.50
    Port 22
    User student
    IdentityFile ~/.ssh/xv6_key
```

### 3.2. Вход по паролю

```powershell
python serve.py --host 192.168.1.50 --user student --ask-password
```

Пароль спрашивается один раз при запуске и хранится только в памяти процесса. Сервер передаёт его `ssh` через `SSH_ASKPASS` (нужен OpenSSH 8.4+; во встроенном OpenSSH Windows 11 это 9.x). Есть и другие способы, но они хуже:
- переменная окружения `OS_SSH_PASSWORD`;
- флаг `--password …` — пароль будет виден в списке процессов.

### 3.3. Файл настроек

```powershell
python serve.py --init-config    # создаст serve.config.json рядом с serve.py
```

```json
{
  "host": "mybox",
  "ssh_port": null,
  "user": null,
  "key": null,
  "password": null,
  "ssh_options": ["StrictHostKeyChecking=accept-new"],
  "src": "~/xv6-riscv",
  "work_dir": "~/xv6-work",
  "play_dir": "~/xv6-play",
  "auto_clone": true,
  "vm": null,
  "http_port": 8360
}
```

`null` означает значение по умолчанию. `serve.config.json` внесён в `.gitignore` и в репозиторий не попадёт.

**Порядок настроек:** аргументы командной строки → переменные окружения (`OS_SSH_HOST`, `OS_SSH_PORT`, `OS_SSH_USER`, `OS_SSH_KEY`, `OS_SSH_PASSWORD`, `OS_XV6_SRC`) → `serve.config.json` → значения по умолчанию.

### 3.4. Все параметры

| параметр | по умолчанию | что |
|---|---|---|
| `--host` | `ora7` | хост или алиас из `~/.ssh/config` |
| `--ssh-port`, `--user`, `--key` | из `~/.ssh/config` | порт, пользователь, приватный ключ |
| `--ask-password` / `--password` | — | вход по паролю |
| `--ssh-option OPT` | — | любая опция ssh, можно несколько раз (`StrictHostKeyChecking=accept-new`) |
| `--src` | `/mnt/shared/xv6-riscv` для ora7, иначе `~/xv6-riscv` | клон xv6 на удалённой машине |
| `--workdir`, `--playdir` | `~/xv6-work`, `~/xv6-play` | рабочие копии для примеров и своих программ |
| `--no-clone` | автоклон включён | не клонировать xv6 автоматически |
| `--vm NAME` / `--no-vm` | `ora7-lab` только для `ora7` | автозапуск ВМ VirtualBox |
| `--port` | `8360` | порт сайта (слушает только 127.0.0.1) |
| `--no-browser` | — | не открывать браузер |
| `--config FILE` | `serve.config.json` | другой файл настроек |
| `--check` | — | проверить SSH и окружение и выйти |
| `--init-config` | — | создать шаблон настроек и выйти |

Пример вывода `--check`:

```
Настройки:
  SSH:      student@192.168.1.50 (ключ ~/.ssh/xv6_key)
  xv6:      ~/xv6-riscv  →  рабочие копии ~/xv6-work, ~/xv6-play
[1/2] SSH-подключение…  OK
[2/2] Удалённая машина:
  qemu:      QEMU emulator version 8.2.2
  toolchain: riscv64-linux-gnu-gcc (13.2.0)
  xv6 src:   НЕТ /home/student/xv6-riscv (будет склонирован при первом запуске: auto_clone)
Всё готово.
```

Команды конспекта написаны для `riscv64-unknown-elf-*`. Если на машине другой префикс (`riscv64-linux-gnu-`, `riscv64-elf-`), сервер сам подставит найденный, а вместо `riscv64-unknown-elf-gdb` возьмёт `gdb-multiarch`.

## 4. Безопасность

- Сервер слушает **только** `127.0.0.1`. На каждый запуск генерируется случайный токен, проверяются заголовки `Host` и `Origin`, поэтому чужие сайты не могут дергать `/api/run`.
- Команды шелла xv6 и свои программы выполняются внутри эмулятора QEMU.
- Shell-команды на удалённой машине (`run-sh`) выполняются **только** если текст дословно совпадает с блоком из конспекта. Изменённые команды выполняйте вручную по `ssh`.
- Пароль не пишется на диск, кроме временного вспомогательного скрипта `askpass`, который его не содержит и удаляется при выходе.

## 5. Пересборка после правок Markdown

```powershell
python tools/gen_glossary.py        # указатель определений → glossary.md
python tools/build_site.py --check  # проверить ссылки на код xv6
python tools/build_site.py          # пересобрать site/content.js
```

Пути к папке конспекта (`ROOT`) и клону xv6 (`XV6`) заданы в начале `tools/build_site.py`.

## 6. Как вносить изменения

Изменения вносятся только через pull request. Владелец репозитория вливает его вручную после просмотра. Не пушьте напрямую в `main`.

```powershell
git checkout -b fix-l05
# правки
git add -A; git commit -m "L5: уточнение про sepc"
git push -u origin fix-l05
gh pr create --fill
```
