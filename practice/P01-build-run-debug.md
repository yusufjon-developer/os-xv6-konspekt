# P1 · Сборка, запуск и отладка xv6

<p class="lede">Как работать с xv6 на ВМ <code>ora7-lab</code>: запуск ВМ, сборка, QEMU, свои программы, gdb, дизассемблер. Все команды проверены 04.12.2026.</p>

> [!added] собственная страница практикума
> Этого раздела нет в лекциях как отдельного занятия. Лектор показывал сборку и запуск по ходу занятий, а здесь всё собрано в одном месте и проверено на `ora7-lab`.

## Где что лежит

```meta
ВМ: `ora7-lab` — Oracle Linux 7.9 в VirtualBox (4 CPU, 6 ГБ). Вход: `ssh ora7` (пользователь `user`, по ключу)
Исходники: `D:\VirtualMachines\shared\xv6-riscv` в Windows = `/mnt/shared/xv6-riscv` в ВМ (общая папка, это клон — не править)
Рабочие копии: `~/xv6-work` (эксперименты, кнопки конспекта), `~/xv6-play` (свои программы из конспекта)
Компилятор: SiFive GCC 10.2, `riscv64-unknown-elf-*` в `/opt/riscv/bin` (там же `riscv64-unknown-elf-gdb`)
Эмулятор: QEMU 7.2.15, `qemu-system-riscv64` (собран из исходников, `/usr/local`)
```

## Запуск ВМ (Windows, PowerShell)

```powershell
ora7-up        # поднять в фоне (~85 с до sshd) и сразу зайти по ssh
ora7-up -n     # только поднять
ora7-down      # корректно выключить
```

Если команды не находятся (старое окно терминала, PATH не обновлён), вызывай по полному пути: `D:\VirtualMachines\bin\ora7-up.cmd`.

## Сборка и запуск

```bash
cp -r /mnt/shared/xv6-riscv ~/xv6-work    # один раз
cd ~/xv6-work
make qemu            # собрать ядро, fs.img и запустить
make qemu CPUS=1     # один процессор — удобнее отлаживать
make clean           # всё пересобрать с нуля
```

- **Выход из QEMU:** <kbd>Ctrl</kbd>+<kbd>A</kbd>, затем <kbd>X</kbd>.
- **Число CPU** по умолчанию — `CPUS := 3` ([Makefile:175](xv6:Makefile#L175)). Поэтому при загрузке видно `hart 1 starting`, `hart 2 starting`.
- **Строка запуска QEMU** ([Makefile:178-181](xv6:Makefile#L178-L181)):
  - `-machine virt` — виртуальная плата (раскладка адресов в `kernel/memlayout.h`);
  - `-bios none -kernel kernel/kernel` — ядро грузится сразу по `0x80000000`, без BIOS;
  - `-m 128M`;
  - диск `fs.img` через virtio.

```run-xv6 загрузка и команды шелла
ls
echo hello
cat README
```

## Своя программа в xv6

1. Создать `user/hello.c`:
   ```c
   #include "kernel/types.h"
   #include "user/user.h"

   int main(int argc, char *argv[]) {
     printf("hello, xv6! pid=%d\n", getpid());
     exit(0);
   }
   ```
2. Добавить `$U/_hello\` в список `UPROGS` ([Makefile:133](xv6:Makefile#L133-L153)).
3. `make qemu`, в шелле xv6 — `hello`.

Почему именно так:
- `main` обязательно завершается вызовом `exit(0)`, а не `return`: так написаны все программы в `user/`;
- `printf` здесь свой, из `user/printf.c`, а не из libc;
- заголовки — `kernel/types.h` (типы `uint`, `uint64`) и `user/user.h` (объявления системных вызовов и библиотечных функций).

Кнопка ниже делает всё это автоматически в `~/xv6-play`. Программу можно менять прямо в поле.

```run-prog hello своя программа
#include "kernel/types.h"
#include "user/user.h"

int main(int argc, char *argv[]) {
  printf("hello, xv6! pid=%d\n", getpid());
  exit(0);
}
```

## Отладка ядра в gdb

Обычная схема — два терминала:

```bash
# терминал 1
cd ~/xv6-work && make qemu-gdb        # QEMU стартует остановленным (-S) и ждёт gdb на порту GDBPORT
# терминал 2
cd ~/xv6-work && riscv64-unknown-elf-gdb kernel/kernel
(gdb) target remote 127.0.0.1:26000   # порт печатает make: GDBPORT = uid % 5000 + 25000
(gdb) break main
(gdb) continue
```

> [!nb]
> `make qemu-gdb` создаёт `.gdbinit` (с `target remote` на нужный порт), но gdb из соображений безопасности его не загружает. Либо один раз добавь в `~/.gdbinit` строку `add-auto-load-safe-path /home/user/xv6-work/.gdbinit`, либо вводи `target remote …` руками, как выше.

Полезные команды:

| команда | что делает |
|---|---|
| `break main`, `b trap.c:50` | точка останова на функции или строке |
| `c` / `s` / `n` / `si` | продолжить / шаг с заходом / шаг / одна машинная инструкция |
| `bt` | стек вызовов |
| `info registers`, `p $tp`, `p/x $sepc` | регистры, в том числе CSR |
| `x/8i $pc` | 8 инструкций с текущей |
| `p *myproc()`, `p cpus[0]` | структуры ядра |
| `info threads`, `thread 2` | каждый hart — отдельный «поток» gdb |

Пакетный пример. Остановимся в `main` и посмотрим `tp` (номер CPU) и стек. Обрати внимание: в `main` заходит **каждый** hart (второе `continue` останавливается уже в другом потоке gdb), и первым может оказаться любой — `tp` бывает 0, 1 или 2. Инициализацию сделает тот, у кого `cpuid() == 0`, остальные будут ждать флага `started` — это барьер из [L1](#p=lectures/L01-2026-09-23).

```run-sh gdb: остановка в main
PORT=$(expr $(id -u) % 5000 + 25000)
(make qemu-gdb > /tmp/qemu-gdb.log 2>&1 &)
sleep 6
timeout 60 riscv64-unknown-elf-gdb -q -batch kernel/kernel -ex "set architecture riscv:rv64" -ex "target remote 127.0.0.1:$PORT" -ex "break main" -ex "continue" -ex "info registers tp" -ex "bt" -ex "continue" -ex "kill" 2>&1 | grep -v -e '^warning' -e 'auto-load' -e 'add-auto-load' -e 'set auto-load' -e 'configuration file' -e 'security protection' -e 'info "(gdb)' -e '^line to' -e '^To ' -e '^For more'
pkill -f qemu-system-riscv64 || true
```

## Дизассемблер и листинги

Makefile после сборки кладёт рядом **листинги с исходником** ([Makefile:96](xv6:Makefile#L96)):
- `kernel/kernel.asm` — всё ядро: C-строки вперемешку с инструкциями;
- `user/*.asm` — каждая пользовательская программа.

Так удобнее всего смотреть, во что компилируется C: ассемблерные вставки, атомики, `ecall`.

```run-sh листинг функции cpuid с исходником
grep -n -A12 '^0000000080[0-9a-f]* <cpuid>:' kernel/kernel.asm
```

```run-sh как вызывается системный вызов из user/usys.S
grep -n -A6 '^fork:' user/usys.S
```

## Полезное о самой ВМ

- Снимок `clean-install` — чистое состояние ВМ. Откат только вручную и осознанно: VirtualBox → Машина → Снимки. Общая папка на диске D: откатом не затрагивается.
- В `/etc/yum.conf` запрещено обновление ядра (`exclude=kernel*`).
- Пользователь `msu` — без sudo, общую папку только читает (для экспериментов с правами).

## Лабораторные MIT 6.1810 (для самостоятельной практики)

На этом же xv6 построены лабораторные курса MIT. Темы совпадают с нашим курсом:

| лаба | тема | связано с |
|---|---|---|
| [util](https://pdos.csail.mit.edu/6.1810/2025/labs/util.html) | утилиты Unix: `sleep`, `pingpong`, `find` | процессы, `fork`/`pipe` |
| [syscall](https://pdos.csail.mit.edu/6.1810/2025/labs/syscall.html) | свои системные вызовы | ловушки, `syscall.c` |
| [pgtbl](https://pdos.csail.mit.edu/6.1810/2025/labs/pgtbl.html) | таблицы страниц | `vm.c` |
| [traps](https://pdos.csail.mit.edu/6.1810/2025/labs/traps.html) | ловушки, backtrace, alarm | `trap.c`, `trampoline.S` |
| [cow](https://pdos.csail.mit.edu/6.1810/2025/labs/cow.html) | copy-on-write `fork` | L6 (24.10) |
| [lock](https://pdos.csail.mit.edu/6.1810/2025/labs/lock.html) | блокировки, параллелизм | `kalloc.c`, `bio.c` |
| [fs](https://pdos.csail.mit.edu/6.1810/2025/labs/fs.html) | большие файлы, символьные ссылки | `fs.c` |
| [mmap](https://pdos.csail.mit.edu/6.1810/2025/labs/mmap.html) | `mmap`/`munmap` | VM + ФС |

> [!nb]
> Лабы MIT рассчитаны на свой репозиторий с заготовками (адрес указан на странице каждой лабы и в «Tools»), а не на `mit-pdos/xv6-riscv`. Наш клон — основная ветка xv6; для лаб нужна отдельная копия их репозитория.
