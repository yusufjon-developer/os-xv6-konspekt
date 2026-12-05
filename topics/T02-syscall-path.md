# Т2 · Системный вызов от начала до конца: write("hello") из пользовательской программы до UART и обратно

> [!added] сквозной разбор по лекциям L1, L2, L5, L6, L11, L12, L14–L18 + исходники xv6 + книга xv6, гл. 4 «Traps and system calls» (§4.3–4.4) и гл. 6 «Interrupts and device drivers» (§6.1–6.3)
> Новой теории здесь нет. Путь одного `write()` разбирали по кускам на разных занятиях: трамплин и `usertrap()` — в [L5](#p=lectures/L05-2026-10-14), аргументы — в [L6](#p=lectures/L06-2026-10-24) и [L12](#p=lectures/L12-2026-11-12), `devsw` — в [L12](#p=lectures/L12-2026-11-12), драйвер UART — в [L1](#p=lectures/L01-2026-09-23), [L2](#p=lectures/L02-2026-09-26) и [L18](#p=lectures/L18-2026-11-25), PLIC — в [L6](#p=lectures/L06-2026-10-24) и [L16](#p=lectures/L16-2026-11-21). Здесь всё собрано в одну цепочку по коду клона. Где лектор что-то говорил, стоит ссылка на лекцию. Остальное взято из исходников, а то, что из книги или спецификации RISC-V, помечено отдельно.

**О чём страница**

- путь `printf("hello\n")` → `write(1, …)` → `ecall` → трамплин → `usertrap()` → `syscall()` → `sys_write()` → `filewrite()` → `consolewrite()` → `uartwrite()` → регистр `THR` UART;
- прерывание UART «передатчик свободен» → PLIC → `devintr()` → `uartintr()` → `wakeup()`;
- обратный путь: результат в `a0`, `prepare_return()`, `userret`, `sret` на `sepc + 4`;
- второй вариант: `write` в обычный файл — `begin_op()` / `writei()` / `end_op()`;
- какие регистры что содержат на входе и выходе;
- чек-лист «как добавить свой системный вызов» (пригодится для проекта).

## Где тема в лекциях

| занятие | что было про этот путь |
|---|---|
| [L1](#p=lectures/L01-2026-09-23) | `consoleinit()` записывает `consoleread`/`consolewrite` в `devsw[CONSOLE]`; MMIO; регистры UART, `WriteReg` |
| [L2](#p=lectures/L02-2026-09-26) | конец `uartinit()`: включение прерываний на приём и передачу, блокировка `tx_lock` |
| [L5](#p=lectures/L05-2026-10-14) | `stvec`, `sepc`, `scause`, `sscratch`, `ecall`/`sret`; `uservec`/`userret`; `usertrap()`, `epc += 4`; таблица `syscalls[]` |
| [L6](#p=lectures/L06-2026-10-24) | перечень системных вызовов xv6 (незаписанное начало, по тетради); `argraw`/`argint`/`argaddr` (на примере `sys_sbrk`); `devintr()`, PLIC, `UART0_IRQ = 10` |
| [L11](#p=lectures/L11-2026-11-11) | `struct file`: `type`, `readable`/`writable`, `major` |
| [L12](#p=lectures/L12-2026-11-12) | `fileread`/`filewrite`, `devsw` как «ООП на C», `argfd()`, `sys_read`/`sys_write` |
| [L14](#p=lectures/L14-2026-11-18), [L15](#p=lectures/L15-2026-11-19) | журнал: `begin_op`/`end_op`/`log_write`/`commit`; системный вызов `sync` |
| [L16](#p=lectures/L16-2026-11-21) | PLIC: claim и complete |
| [L17](#p=lectures/L17-2026-11-24) | `prepare_return()`: биты `SPP` и `SPIE`, `sepc`; `a0 = 0` у ребёнка `fork` |
| [L18](#p=lectures/L18-2026-11-25) | `sleep_prepare`/`sleep`/`wakeup`, `copyin`/`copyout`, `uartwrite()`, `uartputc_sync()`, `uartintr()` |

## Общая картина

```mermaid
flowchart TD
  A["printf → vprintf → putc: user/printf.c"] --> B["write(fd, buf, n): заглушка usys.S, li a7 = 16, ecall"]
  B -- "ловушка: scause = 8, sepc = адрес ecall, pc = stvec" --> C["uservec, trampoline.S: регистры в TRAPFRAME, satp ядра"]
  C --> D["usertrap, trap.c: stvec = kernelvec, epc += 4, intr_on"]
  D --> E["syscall, syscall.c: syscalls[a7] = sys_write"]
  E --> F["sys_write, sysfile.c: argaddr, argint, argfd"]
  F --> G{"filewrite, file.c: f->type ?"}
  G -- "FD_DEVICE" --> H["devsw[CONSOLE].write = consolewrite: куски по 32 байта, copyin"]
  G -- "FD_INODE" --> FS["begin_op, writei, end_op: журнал и диск"]
  G -- "FD_PIPE" --> PI["pipewrite"]
  H --> J["uartwrite, uart.c: байт в THR или sleep на tx_chan"]
  J --> UART["UART 16550: регистры по адресу 0x10000000"]
  UART -- "IRQ 10 через PLIC" --> K["devintr → uartintr: tx_busy = 0, wakeup"]
  K -- "процесс снова RUNNABLE" --> J
  H --> R["syscall: p->trapframe->a0 = результат"]
  FS --> R
  PI --> R
  R --> S["prepare_return, userret: satp процесса, регистры, sret"]
  S --> T["U-mode: pc = ecall + 4, write вернул a0"]
```

Слоёв семь: библиотека пользователя, заглушка на ассемблере, трамплин, диспетчер системных вызовов, файловый слой (дескрипторы), драйвер, устройство. Каждый слой знает только соседей. `sys_write` не знает, что пишет на консоль. `consolewrite` не знает, что её вызвали из системного вызова. Связь между ними — указатель на функцию в `devsw` ([L12](#p=lectures/L12-2026-11-12), Def 12.3).

## Вся цепочка одной диаграммой

```mermaid
sequenceDiagram
  autonumber
  participant P as процесс: printf, putc
  participant S as usys.S: write
  participant T as трамплин
  participant K as usertrap, syscall
  participant F as sys_write, filewrite
  participant C as consolewrite
  participant D as uartwrite
  participant H as UART 16550
  participant I as PLIC, devintr, uartintr
  P->>S: write(1, buf, n) — a0 = 1, a1 = buf, a2 = n
  S->>T: li a7, 16 и ecall — sepc = адрес ecall, scause = 8, SPP = 0
  T->>T: uservec — регистры в TRAPFRAME, sp и tp ядра
  T->>K: satp = таблица ядра, jalr usertrap
  K->>K: stvec = kernelvec, epc = sepc + 4, intr_on
  K->>F: syscall — syscalls[a7] = sys_write
  F->>F: argaddr(1), argint(2), argfd(0) — ofile[1]
  F->>C: FD_DEVICE — devsw[CONSOLE].write(1, buf, n)
  loop куски по 32 байта
    C->>C: either_copyin — copyin по таблице процесса
    C->>D: uartwrite(kbuf, nn)
    loop каждый байт
      alt передатчик свободен, tx_busy = 0
        D->>H: WriteReg(THR, c), tx_busy = 1
      else передатчик занят
        D->>D: sleep на канале tx_chan — CPU уходит планировщику
        H-->>I: прерывание — THR пуст, IRQ 10
        I->>I: plic_claim, uartintr — ReadReg ISR, tx_busy = 0
        I-->>D: wakeup tx_chan — процесс RUNNABLE
        I->>I: plic_complete(10)
      end
    end
  end
  C-->>F: вернуть n
  F-->>K: sys_write вернул n
  K->>K: p->trapframe->a0 = n
  K->>K: prepare_return — stvec = uservec, SPP = 0, SPIE = 1, sepc = epc
  K->>T: return satp процесса — ret попадает в userret
  T->>T: satp = таблица процесса, регистры из TRAPFRAME, a0 = n
  T->>S: sret — U-mode, pc = ecall + 4
  S->>P: ret — write вернул n
```

Шаги 11–16 повторяются почти для каждого байта. Записав байт в `THR`, `uartwrite()` ставит `tx_busy = 1`, и следующий байт ждёт прерывания. Процесс засыпает, CPU достаётся другому процессу или планировщику, а прерывание приходит через `kernelvec`, если CPU был в ядре, или через `uservec` чужого процесса (см. «Тонкости»).

## Код по шагам

```steps write(1, "hello\n", 6): туда и обратно
user/printf.c#L128-L135 | `printf(fmt, …)` — это `vprintf(1, fmt, ap)`: печать в дескриптор 1. Пользовательский `printf` ничего не буферизует.
user/printf.c#L9-L13 | Каждый символ выводит `putc()` — отдельный `write(fd, &c, 1)`. Значит, `printf("hello\n")` — это **шесть** системных вызовов по одному байту. Ниже для краткости — один `write(1, buf, 6)`.
user/usys.pl#L9-L22 | `write` — не C-функция, а заглушка из сгенерированного `user/usys.S`: `li a7, SYS_write` (16), `ecall`, `ret`. Аргументы уже лежат в `a0`, `a1`, `a2` по соглашению о вызовах ([L5](#p=lectures/L05-2026-10-14)). `ecall`: процессор пишет в `sepc` адрес `ecall`, в `scause` 8, в `sstatus.SPP` 0, переходит в S-mode по `stvec` — на `uservec`.
kernel/trampoline.S#L29-L72 | `uservec`: таблица страниц ещё пользовательская. `a0` прячется в `sscratch`, `a0 = TRAPFRAME`, все 31 регистр сохраняются в trapframe — в том числе `a0`–`a2` (аргументы) и `a7` (номер).
kernel/trampoline.S#L74-L97 | `sp` = стек ядра, `tp` = номер CPU, `t0` = адрес `usertrap`, `satp` = таблица ядра между двумя `sfence.vma`. `jalr t0` — в `usertrap()`.
kernel/trap.c#L42-L66 | `usertrap()`: пришли из U-mode (`SPP == 0`), иначе `panic`; `stvec = kernelvec`; `epc = sepc`. `scause == 8` — системный вызов: `epc += 4`, чтобы не повторять `ecall`; только теперь `intr_on()` ([L5](#p=lectures/L05-2026-10-14), 0:33:14).
kernel/syscall.c#L136-L151 | `syscall()`: `num = trapframe->a7 = 16`, проверка диапазона, `syscalls[16] = sys_write`. Результат — в `trapframe->a0`. Неизвестный номер — `unknown sys call` и −1.
kernel/sysfile.c#L82-L95 | `sys_write()`: `argaddr(1)` — адрес буфера, `argint(2)` — длина, `argfd(0)` — номер дескриптора → `struct file`. `argfd` проверяет `0 ≤ fd < NOFILE` и `ofile[fd] != 0`, иначе −1 ([L12](#p=lectures/L12-2026-11-12)). Адрес буфера **не** проверяется: это сделает `copyin`.
kernel/file.c#L135-L148 | `filewrite()`: файл открыт на запись, `n ≥ 0`. Тип `FD_DEVICE` (консоль открыта через inode `T_DEVICE`): по `major = CONSOLE = 1` — вызов `devsw[1].write(1, addr, n)`. Первый аргумент 1 — «адрес пользовательский».
kernel/console.c#L58-L79 | `consolewrite()`: копирует данные кусками по 32 байта в буфер на стеке ядра (`either_copyin` → `copyin` через таблицу страниц процесса, см. [L18](#p=lectures/L18-2026-11-25)) и отдаёт каждый кусок `uartwrite()`. Не скопировалось — выход, возвращается, сколько успели.
kernel/uart.c#L77-L100 | `uartwrite()`: под спинлоком `tx_lock`. Пока `tx_busy` — `sleep_prepare(&tx_chan)`, отпустить блокировку, `sleep()`. Свободно — `WriteReg(THR, c)`: запись в регистр по адресу `UART0 + 0`, байт уходит в линию. `tx_busy = 1`.
kernel/trap.c#L187-L212 | UART закончил передачу и поднял прерывание (`IER_TX_ENABLE` включён в `uartinit()`). `scause = 0x8000000000000009` → `devintr()`: `plic_claim()` даёт IRQ 10 → `uartintr()` → `plic_complete(10)` ([L6](#p=lectures/L06-2026-10-24), [L16](#p=lectures/L16-2026-11-21)).
kernel/uart.c#L139-L162 | `uartintr()`: чтение `ISR` подтверждает прерывание. `LSR_TX_IDLE` → `tx_busy = 0`, `wakeup(&tx_chan)`: процесс снова `RUNNABLE`, и когда планировщик до него дойдёт, `uartwrite()` продолжит со следующего байта. Затем — приём символов, если есть.
kernel/trap.c#L81-L94 | Все байты ушли: `consolewrite` → `filewrite` → `sys_write` вернули 6, `syscall()` записал 6 в `trapframe->a0`. В `usertrap()`: не убит ли процесс, `prepare_return()`, вернуть `satp` процесса.
kernel/trap.c#L100-L132 | `prepare_return()`: выключить прерывания, `stvec` = `uservec` в трамплине, заполнить `kernel_*` в trapframe к следующей ловушке, `SPP = 0`, `SPIE = 1`, `sepc = epc` (адрес `ecall` + 4) ([L17](#p=lectures/L17-2026-11-24)).
kernel/trampoline.S#L99-L152 | `userret`: `satp` = таблица процесса, все регистры из trapframe, последним `a0` — там уже 6. `sret`: U-mode, `pc = sepc`. Исполняется `ret` заглушки, и `write()` вернул 6.
```

> [!added] kernel/trampoline.S
> Почему `return satp` в `usertrap()` попадает именно в `userret`. `uservec` вызывает `usertrap` инструкцией `jalr t0`, а она кладёт в `ra` адрес следующей инструкции — это и есть метка `userret` (строки 97 → 99–100). Обычный `ret` из `usertrap()` возвращает туда, а результат функции — `satp` процесса — приходит в `a0`. `forkret()` попадает в `userret` по-другому: прыжком по вычисленному адресу ([L17](#p=lectures/L17-2026-11-24)).

## Регистры на входе и выходе

| регистр | перед `ecall` | что делает `ecall` (железо) | в ядре | после `sret` |
|---|---|---|---|---|
| `a0` | `fd` (1) | — | `uservec` → `trapframe->a0`; `argfd(0)` читает; `syscall()` **перезаписывает** результатом | результат: `n`, 0 или −1 |
| `a1` | `buf` | — | `trapframe->a1` → `argaddr(1)` | не меняется |
| `a2` | `n` | — | `trapframe->a2` → `argint(2)` | не меняется |
| `a3`–`a6` | что было | — | сохраняются и восстанавливаются, `write` их не читает (`argraw` умеет до `a5`) | не меняются |
| `a7` | `SYS_write = 16` | — | `trapframe->a7` → `num` в `syscall()` | 16 |
| `pc` / `sepc` | `pc` = адрес `ecall` | `sepc = pc`, `pc = stvec` | `epc = sepc + 4`; `prepare_return`: `sepc = epc` | `pc = sepc` — инструкция после `ecall` |
| `scause` | — | 8: environment call from U-mode | по нему `usertrap()` выбирает ветку `syscall()` | — |
| `sstatus.SPP` | — | 0: пришли из U-mode | `usertrap()` проверяет; `prepare_return()` снова ставит 0 | `sret` уходит в режим из `SPP` — U |
| `sstatus.SIE` / `SPIE` | — | `SPIE = SIE`, `SIE = 0` | `intr_on()` после чтения CSR; `prepare_return()`: `intr_off()`, `SPIE = 1` | `SIE = SPIE = 1` |
| `stvec` | `uservec` по адресу `TRAMPOLINE` | — | `kernelvec`; `prepare_return()` → снова `uservec` | `uservec` |
| `satp` | таблица процесса | **не меняется** | `uservec` → `kernel_satp`; `userret` → таблица процесса | таблица процесса |
| `sp`, `tp` | пользовательские | — | `kernel_sp`, `kernel_hartid` из trapframe | восстановлены |
| `sscratch` | — | — | временно хранит пользовательский `a0` в начале `uservec` | — |
| режим | U | → S | S | → U |

> [!added] спецификация RISC-V (privileged ISA), разделы про `sstatus` и `sret`
> Что делает железо при ловушке в S-mode и при `sret`, в коде xv6 не видно — это поведение процессора. При ловушке: `sepc` ← `pc`, `scause` ← причина, `stval` ← доп. сведения (для `ecall` 0), `SPP` ← прежний режим, `SPIE` ← `SIE`, `SIE` ← 0, режим ← S, `pc` ← `stvec`. При `sret`: режим ← `SPP`, `SIE` ← `SPIE`, `SPIE` ← 1, `SPP` ← 0, `pc` ← `sepc`. Таблицу страниц железо не трогает — поэтому нужен трамплин ([L5](#p=lectures/L05-2026-10-14), Def 5.8). Биты `sstatus` — [kernel/riscv.h:44-47](xv6:kernel/riscv.h#L44-L47), поля trapframe — [kernel/proc.h:40-77](xv6:kernel/proc.h#L40-L77).

Главное правило: **`a0` — и первый аргумент, и результат**. Ядро читает аргументы из trapframe до того, как `syscall()` запишет туда результат. Тот же приём даёт `fork()` два разных результата: `kfork()` копирует trapframe родителя в ребёнка и ставит ребёнку `a0 = 0` ([L17](#p=lectures/L17-2026-11-24)).

## Слой за слоем

### Пользователь: от printf до ecall

```xv6 user/printf.c#L9-L13
```

```xv6 user/usys.pl#L9-L22
```

Файл `user/usys.S` генерирует Perl-скрипт при сборке ([Makefile:112-116](xv6:Makefile#L112-L116)). Номер берётся из общего с ядром заголовка `kernel/syscall.h`: `SYS_write = 16` ([kernel/syscall.h:17](xv6:kernel/syscall.h#L17)). Прототип для компилятора — в [user/user.h:10](xv6:user/user.h#L10). Сам `ecall` с точки зрения C — обычный вызов функции, поэтому аргументы оказываются в `a0`–`a5` без всякого кода.

Откуда у процесса дескриптор 1: `init` открывает устройство `console` (`O_RDWR`) — это дескриптор 0, и дважды делает `dup(0)` — получаются 1 и 2. Все три указывают на **один** `struct file` с `type = FD_DEVICE`, `major = CONSOLE`; `fork` и `exec` их наследуют.

```xv6 user/init.c#L19-L24
```

```xv6 kernel/sysfile.c#L376-L385
```

### Трамплин и usertrap()

Подробно — в [L5](#p=lectures/L05-2026-10-14). Здесь важна только ветка системного вызова:

```xv6 kernel/trap.c#L54-L68
```

> [!oral] L5 · 14-53-31 · 0:33:14
> Сохранённый счётчик указывает на ту инструкцию, которая вызвала прерывание. Если просто продолжить, она исполнится ещё раз. Это бывает полезно для page fault. А системный вызов перезапускать не нужно — поэтому `+4`.

### syscall(): номер → функция, результат → a0

```xv6 kernel/syscall.c#L136-L151
```

Таблица `syscalls[]` — массив указателей на функции с инициализаторами по индексу `[SYS_write] = sys_write` ([kernel/syscall.c:107-134](xv6:kernel/syscall.c#L107-L134)), лектор показывал её в [L5](#p=lectures/L05-2026-10-14) и [L12](#p=lectures/L12-2026-11-12). Все `sys_*` без параметров: аргументы они достают сами.

```xv6 kernel/syscall.c#L34-L70
```

`argraw(n)` — просто `trapframe->a0 … a5`. `argint` и `argaddr` ничего не проверяют ([L6](#p=lectures/L06-2026-10-24)): число может быть любым, адрес — любым. Проверка адреса откладывается до `copyin`/`copyout` (комментарий над `argaddr`).

### sys_write и filewrite: дескриптор → struct file → драйвер

```xv6 kernel/sysfile.c#L82-L95
```

```xv6 kernel/sysfile.c#L19-L35
```

```xv6 kernel/file.c#L135-L148
```

> [!oral] L12 · 14-11-59 · 0:11:23
> Это достаточно распространённый паттерн в современных системах — по сути, некоторая аппроксимация объектно-ориентированного программирования. Есть абстрактное устройство, к нему приписаны операции `read` и `write`.

Указатель `devsw[CONSOLE].write` заполняет `consoleinit()` при загрузке, первым делом в `main()` ([kernel/main.c:14](xv6:kernel/main.c#L14), [L1](#p=lectures/L01-2026-09-23)):

```xv6 kernel/console.c#L192-L203
```

### consolewrite: из памяти процесса в ядро

```xv6 kernel/console.c#L58-L79
```

Ядро не может просто разыменовать `buf`: в таблице страниц ядра памяти процесса нет ([L5](#p=lectures/L05-2026-10-14), [Т1](#p=topics/T01-virtual-memory)). `either_copyin(…, user_src = 1, …)` вызывает `copyin()`, а она программно проходит таблицу процесса (`walkaddr`) и копирует через прямое отображение ОЗУ ([L18](#p=lectures/L18-2026-11-25)):

```xv6 kernel/vm.c#L380-L405
```

Плохой адрес (не отображён и `>= p->sz`, или страница без `PTE_U`) — `copyin` вернёт −1, и `consolewrite` вернёт число уже записанных байт. Если сбой на первом куске — 0. Это видно в программе ниже.

### uartwrite: байт в регистр, ожидание через прерывание

```xv6 kernel/uart.c#L41-L44
```

```xv6 kernel/uart.c#L77-L100
```

- `WriteReg(THR, buf[i])` — одна инструкция `sb` по адресу `0x10000000`: MMIO ([L1](#p=lectures/L01-2026-09-23), Def 1.8, разбор `WriteReg`).
- Блокировка `tx_lock` — чтобы два CPU не писали в UART одновременно ([L2](#p=lectures/L02-2026-09-26)). Перед `sleep()` её надо отпустить: спать со спинлоком нельзя.
- `sleep_prepare(&tx_chan)` стоит **до** `release`: если прерывание случится между `release` и `sleep()`, `wakeup` сбросит `p->chan`, и `sleep()` вернётся сразу. Пробуждение не теряется ([L18](#p=lectures/L18-2026-11-25), Def 18.5).

> [!nb]
> На экране лектора в [L2](#p=lectures/L02-2026-09-26) и [L18](#p=lectures/L18-2026-11-25) была другая версия `uart.c`: `tx_lock` — sleep-блокировка, готовность проверяется по `LSR_TX_IDLE`. В клоне — спинлок и флаг `tx_busy`; логика та же. Функции `uartputc` в клоне **нет**: в более ранних версиях xv6-riscv был кольцевой буфер `uart_tx_buf` с функциями `uartputc`/`uartstart`. Сейчас есть только `uartwrite()` для `write()` и `uartputc_sync()` для `printk` и эха ввода. Текущая книга (§6.2 «Code: Console output») описывает уже `uartwrite()` со `sleep` — как в клоне.

### Прерывание: UART → PLIC → devintr → uartintr

```xv6 kernel/trap.c#L187-L212
```

```xv6 kernel/uart.c#L139-L162
```

- PLIC выдаёт процессору одно «внешнее прерывание»; номер источника (`UART0_IRQ = 10`, [kernel/memlayout.h:21-22](xv6:kernel/memlayout.h#L21-L22)) узнают чтением claim-регистра, а после обработки записывают его обратно — complete ([L16](#p=lectures/L16-2026-11-21), 0:24:30).
- `uartintr()` обслуживает и передачу, и приём: одно прерывание может означать и то и другое ([L18](#p=lectures/L18-2026-11-25), [!nb] к 1:19:29).
- `wakeup()` не переключает процессы: только `SLEEPING → RUNNABLE`. Пишущий процесс продолжит, когда планировщик его выберет.

> [!oral] L18 · 1:20:11
> Очень простой драйвер. Есть статусный регистр, в нём проверяем готовность на чтение и запись; есть два регистра: в один записываем символы, из другого читаем. Поэтому он широко используется в отладочных целях.

### Обратно: prepare_return, userret, sret

```xv6 kernel/trap.c#L100-L132
```

Обратный путь разобран в [L5](#p=lectures/L05-2026-10-14) (`userret` — «то же самое в обратном порядке») и в [L17](#p=lectures/L17-2026-11-24) (биты `SPP` и `SPIE`). Для `write` важно одно: восстановленный `a0` — это уже не `fd`, а результат.

## Второй вариант: write в обычный файл

Если дескриптор открыт на обычный файл (`FD_INODE`), до `filewrite()` путь тот же, а дальше вместо драйвера — файловая система и журнал.

```xv6 kernel/file.c#L149-L174
```

```steps write(fd, buf, n) в файл на диске
kernel/file.c#L154-L159 | Запись режется на куски по `((MAXOPBLOCKS − 1 − 1 − 2) / 2) · BSIZE = 3072` байта: каждый кусок должен влезть в одну транзакцию журнала ([L12](#p=lectures/L12-2026-11-12), дополнение про `filewrite`).
kernel/log.c#L127-L150 | `begin_op()`: если идёт коммит или в журнале может не хватить места, процесс засыпает; иначе `outstanding += 1` ([L14](#p=lectures/L14-2026-11-18)).
kernel/fs.c#L554-L568 | `writei()` под `ilock`: `bmap` → номер блока (при необходимости выделяет новый), `bread`, `either_copyin` прямо в `bp->data`, `log_write(bp)` вместо записи на диск, `brelse` ([L10](#p=lectures/L10-2026-11-07), [L12](#p=lectures/L12-2026-11-12)).
kernel/fs.c#L570-L578 | Размер файла растёт, `iupdate` записывает inode (тоже через `log_write`). Возвращается, сколько байт записано; плохой адрес — меньше `n`.
kernel/file.c#L163-L166 | `f->off += r` — следующий `write` продолжит с этого места. `iunlock`, `end_op()`.
kernel/log.c#L152-L184 | `end_op()`: если операция последняя — `commit()`: блоки в журнал, заголовок (точка фиксации), блоки на места, очистка заголовка ([L14](#p=lectures/L14-2026-11-18), [L15](#p=lectures/L15-2026-11-19)). Каждая запись на диск — `virtio_disk_rw()`, сон до прерывания диска (`VIRTIO0_IRQ = 1` → `virtio_disk_intr()`).
kernel/file.c#L168-L174 | `writei` записал меньше куска — ошибка, весь `write` вернёт −1 (а не число записанных байт, как консоль).
```

Итог: на консоль `write` возвращается, когда байты ушли в UART; в файл — когда транзакция **зафиксирована** на диске. Каждый `write` в файл — свой коммит, поэтому много мелких записей намного медленнее одной большой ([L14](#p=lectures/L14-2026-11-18), опыт в «Посмотреть самому»). Канал (`FD_PIPE`) — третья ветка: `pipewrite()` ([L15](#p=lectures/L15-2026-11-19)).

## Все системные вызовы и их обработчики

> [!notes] тетрадь, стр. p19–p20
> Перечень системных вызовов лектор давал в начале [L6](#p=lectures/L06-2026-10-24), которое не записано; он сохранился только в тетради (там же — что делает каждый вызов). Тетрадь формулирует и общий принцип, на котором держится вся эта страница: **на уровне программы системный вызов выглядит как обычный вызов функции, а реализован инструкцией `ecall`; на уровне системы это прерывание.**

Путь `write` выше одинаков для всех вызовов до `syscalls[num]()`; различаются только обработчики `sys_*`. Номера — из [kernel/syscall.h](xv6:kernel/syscall.h#L1-L23), что делает каждый вызов и какие у него аргументы — в [Т0](#p=topics/T00-intro-boot), «Все системные вызовы xv6». Процессные вызовы лежат в `sysproc.c` и обычно сводятся к функции из `proc.c`; файловые — в `sysfile.c`; `sync` — в `log.c`, рядом с журналом.

| `SYS_*` | вызов | обработчик | группа |
|---|---|---|---|
| 1 | `fork` | [kernel/sysproc.c:26](xv6:kernel/sysproc.c#L26) → `kfork()` | процессы |
| 2 | `exit` | [kernel/sysproc.c:11](xv6:kernel/sysproc.c#L11) → `kexit()` | процессы |
| 3 | `wait` | [kernel/sysproc.c:32](xv6:kernel/sysproc.c#L32) → `kwait()` | процессы |
| 4 | `pipe` | [kernel/sysfile.c:502](xv6:kernel/sysfile.c#L502) | дескрипторы |
| 5 | `read` | [kernel/sysfile.c:69](xv6:kernel/sysfile.c#L69) → `fileread()` | дескрипторы |
| 6 | `kill` | [kernel/sysproc.c:93](xv6:kernel/sysproc.c#L93) → `kkill()` | процессы |
| 7 | `exec` | [kernel/sysfile.c:459](xv6:kernel/sysfile.c#L459) → `kexec()` | процессы |
| 8 | `fstat` | [kernel/sysfile.c:111](xv6:kernel/sysfile.c#L111) → `filestat()` | дескрипторы |
| 9 | `chdir` | [kernel/sysfile.c:434](xv6:kernel/sysfile.c#L434) | файловая система |
| 10 | `dup` | [kernel/sysfile.c:55](xv6:kernel/sysfile.c#L55) | дескрипторы |
| 11 | `getpid` | [kernel/sysproc.c:20](xv6:kernel/sysproc.c#L20) | процессы |
| 12 | `sbrk` | [kernel/sysproc.c:40](xv6:kernel/sysproc.c#L40) → `growproc()` или `p->sz += n` | память |
| 13 | `pause` | [kernel/sysproc.c:68](xv6:kernel/sysproc.c#L68) | время |
| 14 | `uptime` | [kernel/sysproc.c:104](xv6:kernel/sysproc.c#L104) | время |
| 15 | `open` | [kernel/sysfile.c:329](xv6:kernel/sysfile.c#L329) | файловая система |
| 16 | `write` | [kernel/sysfile.c:83](xv6:kernel/sysfile.c#L83) → `filewrite()` | дескрипторы |
| 17 | `mknod` | [kernel/sysfile.c:414](xv6:kernel/sysfile.c#L414) → `create()` | файловая система |
| 18 | `unlink` | [kernel/sysfile.c:202](xv6:kernel/sysfile.c#L202) | файловая система |
| 19 | `link` | [kernel/sysfile.c:124](xv6:kernel/sysfile.c#L124) | файловая система |
| 20 | `mkdir` | [kernel/sysfile.c:398](xv6:kernel/sysfile.c#L398) → `create()` | файловая система |
| 21 | `close` | [kernel/sysfile.c:98](xv6:kernel/sysfile.c#L98) → `fileclose()` | дескрипторы |
| 22 | `sync` | [kernel/log.c:247](xv6:kernel/log.c#L247) | журнал |

## Как добавить свой системный вызов

Пусть нужен `int getppid(void)` — pid родителя. Номер следующий за последним: в клоне последний `SYS_sync = 22`.

| # | файл | что дописать | если забыть |
|---|---|---|---|
| 1 | `kernel/syscall.h` | `#define SYS_getppid 23` | не соберутся `usys.S` и `syscall.c`: `SYS_getppid` не определён |
| 2 | `kernel/sysproc.c` | функция `uint64 sys_getppid(void)` (см. ниже) | ядро не скомпонуется: `undefined reference to sys_getppid` |
| 3 | `kernel/syscall.c` | `extern uint64 sys_getppid(void);` и строка `[SYS_getppid] = sys_getppid,` в `syscalls[]` | без `extern` — ошибка компиляции; без строки — в консоли `unknown sys call 23`, вызов вернёт −1 |
| 4 | `user/usys.pl` | `entry("getppid");` | программа не скомпонуется: `undefined reference to getppid` |
| 5 | `user/user.h` | `int getppid(void);` | `implicit declaration of function` — с `-Werror` это ошибка ([Makefile:66](xv6:Makefile#L66)) |
| 6 | `user/ppid.c` + `Makefile` | тестовая программа и строка `$U/_ppid\` в `UPROGS` | программы нет в `fs.img`: `exec ppid failed` |
| 7 | `kernel/defs.h` | только если новая функция ядра вызывается из других файлов | `implicit declaration` в ядре |

Реализация (своя, не из клона). `wait_lock` защищает `p->parent` ([kernel/proc.c:27](xv6:kernel/proc.c#L27)):

```c
// kernel/sysproc.c
extern struct spinlock wait_lock;

uint64
sys_getppid(void)
{
  struct proc *p = myproc();
  int ppid = 0;

  acquire(&wait_lock);
  if (p->parent)
    ppid = p->parent->pid;
  release(&wait_lock);
  return ppid;
}
```

Если у вызова есть аргументы — шаблон такой:

```c
uint64
sys_mycall(void)
{
  int n;
  uint64 uaddr;            // адрес в памяти процесса
  char kbuf[32];

  argint(0, &n);           // a0
  argaddr(1, &uaddr);      // a1 — не проверен!
  if (n < 0 || n > sizeof(kbuf))
    return -1;
  // ... заполнить kbuf ...
  struct proc *p = myproc();
  if (copyout(p->pagetable, p->sz, uaddr, kbuf, n) < 0)
    return -1;             // плохой адрес процесса — ошибка, не паника
  return n;
}
```

- Номер дескриптора — через `argfd`, но она `static` в `sysfile.c`: вызовы с дескрипторами пишут там же.
- Строка (путь) — `argstr(n, buf, max)`, внутри `copyinstr`.
- Никогда не разыменовывайте `uaddr` в ядре: это адрес в чужой таблице страниц, а page fault в ядре — `panic("kerneltrap")`.
- В этом клоне `copyin`/`copyout` принимают ещё и размер процесса `p->sz` (для ленивых страниц, [L6](#p=lectures/L06-2026-10-24)); в книге и старых версиях этого параметра нет.
- После правок достаточно `make qemu`: `usys.S` пересоберётся из `usys.pl`, а зависимости от `syscall.h` отследит `-MD`.

Живой пример — вызов `sync`, добавленный в этот клон ([L15](#p=lectures/L15-2026-11-19)). Он прошёл ровно по этим файлам:

```xv6 kernel/syscall.h#L23
```

```xv6 kernel/syscall.c#L132
```

```xv6 user/usys.pl#L45
```

```xv6 user/user.h#L27
```

```xv6 kernel/log.c#L246-L261
```

Реализация лежит не в `sysproc.c`/`sysfile.c`, а в `log.c`: там ей доступна `static`-структура `log`. Пользовательская команда — [user/sync.c](xv6:user/sync.c#L5-L10), в `UPROGS` — [Makefile:153](xv6:Makefile#L153).

## Где что лежит

| файл | функции | роль |
|---|---|---|
| [user/printf.c](xv6:user/printf.c#L9-L135) | `putc`, `vprintf`, `printf`, `fprintf` | форматный вывод: один `write` на символ |
| [user/usys.pl](xv6:user/usys.pl#L9-L45) → `user/usys.S` | `entry()` | заглушки: `li a7, SYS_…`, `ecall`, `ret` |
| [user/user.h](xv6:user/user.h#L5-L27) | прототипы | интерфейс системных вызовов для C |
| [kernel/syscall.h](xv6:kernel/syscall.h#L1-L23) | `SYS_*` | номера, общие для ядра и заглушек |
| [kernel/trampoline.S](xv6:kernel/trampoline.S#L16-L152) | `uservec`, `userret` | сохранение/восстановление регистров, смена `satp` |
| [kernel/proc.h](xv6:kernel/proc.h#L40-L77) | `struct trapframe` | где лежат регистры процесса, пока он в ядре |
| [kernel/trap.c](xv6:kernel/trap.c#L37-L132) | `usertrap`, `prepare_return` | разбор `scause`, `epc += 4`, подготовка возврата |
| [kernel/trap.c](xv6:kernel/trap.c#L136-L220), [kernel/kernelvec.S](xv6:kernel/kernelvec.S#L12-L64) | `kerneltrap`, `devintr`, `kernelvec` | ловушки в ядре, разбор прерываний устройств |
| [kernel/syscall.c](xv6:kernel/syscall.c#L10-L151) | `argraw`, `argint`, `argaddr`, `argstr`, `fetchaddr`, `fetchstr`, `syscalls[]`, `syscall` | аргументы из trapframe, диспетчер |
| [kernel/sysfile.c](xv6:kernel/sysfile.c#L19-L95) | `argfd`, `fdalloc`, `sys_write`, `sys_read` | проверка дескриптора |
| [kernel/file.c](xv6:kernel/file.c#L105-L180), [kernel/file.h](xv6:kernel/file.h#L1-L40) | `fileread`, `filewrite`, `devsw`, `struct file` | разветвление: канал / устройство / inode |
| [kernel/console.c](xv6:kernel/console.c#L58-L203) | `consolewrite`, `consoleread`, `consoleintr`, `consoleinit` | драйвер консоли поверх UART |
| [kernel/proc.c](xv6:kernel/proc.c#L643-L671), [kernel/vm.c](xv6:kernel/vm.c#L342-L405) | `either_copyin`, `either_copyout`, `copyin`, `copyout` | копирование между процессом и ядром |
| [kernel/proc.c](xv6:kernel/proc.c#L545-L595) | `sleep_prepare`, `sleep`, `wakeup` | ожидание передатчика |
| [kernel/uart.c](xv6:kernel/uart.c#L14-L162) | `uartinit`, `uartwrite`, `uartputc_sync`, `uartgetc`, `uartintr` | регистры 16550, передача и приём |
| [kernel/plic.c](xv6:kernel/plic.c#L11-L48) | `plicinit`, `plicinithart`, `plic_claim`, `plic_complete` | номер источника прерывания |
| [kernel/fs.c](xv6:kernel/fs.c#L536-L579), [kernel/log.c](xv6:kernel/log.c#L127-L184) | `writei`, `begin_op`, `end_op`, `log_write` | второй вариант: запись в файл |

## Тонкости и ловушки

- **`printf` — это много системных вызовов.** Пользовательский `printf` xv6 вызывает `write` на **каждый** символ. `printf("hello\n")` — шесть ловушек, двенадцать смен `satp` и сбросов TLB, шесть проходов по всей цепочке. В обычной libc вывод буферизуется (`stdout` сбрасывается по `\n` или по заполнении буфера) именно потому, что системный вызов дорог.
- **`epc += 4` делается до `syscall()`.** Иначе после возврата процесс снова выполнил бы `ecall` — бесконечный цикл. А вот page fault повторяет инструкцию: там `+4` нет ([L5](#p=lectures/L05-2026-10-14)).
- **Прерывания включаются только после чтения `sepc`, `scause`, `sstatus`.** Прерывание перезаписало бы эти регистры. По той же причине `sepc` сразу копируется в `trapframe->epc`: во время `uartwrite()` процесс засыпает, и на этом CPU успевают пройти чужие ловушки.
- **Ядро не доверяет ни одному аргументу.** `fd` проверяет `argfd`, `n < 0` — `filewrite`, права на запись — `f->writable`, адрес буфера — `copyin` через таблицу процесса. Плохой указатель — это ошибка вызова, а не паника ядра.
- **Плохой адрес: консоль вернёт 0, файл — −1.** `consolewrite` возвращает число скопированных байт, а `filewrite` для inode считает неполную запись ошибкой. Обе семантики допустимы: `write` может записать меньше `n` ([L12](#p=lectures/L12-2026-11-12), Def 12.4), проверять результат — дело программы.
- **Буфер в 32 байта на стеке ядра.** `uartwrite()` принимает только адрес ядра: драйвер UART ничего не знает о процессах и их таблицах страниц, копирование из процесса — забота консоли. Скопировать весь пользовательский буфер сразу некуда: стек ядра — одна страница. Поэтому `consolewrite` копирует и отправляет кусками.
- **Сон в драйвере, а не активное ожидание.** UART медленный (38 400 бод, ~0,26 мс на байт на настоящем железе), и `uartwrite()` отдаёт CPU, пока передатчик занят. `printk` в ядре так не может — он вызывается и из обработчиков прерываний, где спать нельзя, — поэтому использует `uartputc_sync()` с активным ожиданием и выключенными прерываниями ([L18](#p=lectures/L18-2026-11-25)).
- **Прерывание приходит «не туда».** Пишущий процесс спит, поэтому прерывание UART почти никогда не проходит через его `usertrap()`. Если CPU простаивает, планировщик стоит в `wfi` и при `intr_on()` уходит в `kernelvec` → `kerneltrap()` → `devintr()` ([kernel/proc.c:441-468](xv6:kernel/proc.c#L441-L468)). Если выполняется другой процесс — через его `uservec` и `usertrap()`. Поэтому обработчик не может опираться на `myproc()` и память текущего процесса (книга, §6.3).
- **`wakeup` не возвращает управление сразу.** Он только делает процесс `RUNNABLE`. Между последним байтом и возвратом из `write` может пройти целый квант чужого процесса.
- **Вывод ядра и процессов перемешивается.** `printk` пишет в UART мимо `tx_lock` и мимо `tx_busy`, поэтому сообщение ядра (например, `unknown sys call`) может оказаться посреди строки пользователя.
- **Убитый процесс досылает текущий `write`.** `uartwrite()` не проверяет `killed`; процесс завершится (`kexit(-1)`) после `syscall()`, в `usertrap()` ([kernel/trap.c:81-82](xv6:kernel/trap.c#L81-L82)).
- **Дескриптор 0 тоже пишет на экран.** `init` открыл консоль с `O_RDWR`, а 1 и 2 — его `dup`. В xv6 `write(0, …)` работает, как `write(1, …)`.

> [!nb]
> Книга: §4.3 «Code: Calling system calls» иллюстрирует путь на `write(2, "$ ", 2)` из `user/sh.c`, §4.4 «Code: System call arguments» — про `argint`/`argaddr`/`argfd` и `copyinstr`. Текущая редакция уже использует имя `prepare_return()` (в старых — `usertrapret()`). Номера строк и сигнатуры (`copyin` с параметром `psz`, `sleep_prepare`/`sleep` без блокировки в аргументах) — по клону.

## Посмотреть самому

Заглушка `write` в сгенерированном `usys.S` и в готовой программе, номер в `syscall.h`, таблица и диспетчер в `syscall.c`, где подключается консоль и кто пишет в UART. В конце — по каким файлам «размазан» добавленный в клон вызов `sync`.

```run-sh от usys.S до uartwrite
grep -n -B1 -A3 '^write:' user/usys.S
riscv64-unknown-elf-objdump -d user/_echo | grep -A3 '<write>:'
grep -n 'SYS_write' kernel/syscall.h kernel/syscall.c
grep -n -A15 '^syscall(void)' kernel/syscall.c
grep -n 'devsw\[CONSOLE\]\|uartwrite(\|filewrite(' kernel/*.c
grep -n 'sync' user/usys.pl user/user.h kernel/syscall.h kernel/syscall.c Makefile
grep -n -A3 '^sys_sync' kernel/log.c
```

В `objdump` — `li a7,16`, `ecall`, `ret`: макрос `SYS_write` уже заменён числом.

Программа вызывает `write` напрямую с разными дескрипторами и аргументами и печатает, что вернул вызов. Одна строка идёт через «ручной» `ecall` — то же, что делает заглушка из `usys.S`.

```run-prog wret что возвращает write
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/fcntl.h"
#include "kernel/syscall.h"
#include "user/user.h"

#define BAD ((char *)0x3000000000L)   // < MAXVA, но не отображён и >= sz

// write без заглушки: ровно то, что делает user/usys.S
int
raw_write(int fd, const void *buf, int n)
{
  register uint64 a0 asm("a0") = fd;
  register uint64 a1 asm("a1") = (uint64)buf;
  register uint64 a2 asm("a2") = n;
  register uint64 a7 asm("a7") = SYS_write;
  asm volatile("ecall" : "+r"(a0) : "r"(a1), "r"(a2), "r"(a7) : "memory");
  return (int)a0;   // a0 после sret = p->trapframe->a0
}

void
show(char *what, int r)
{
  printf("   -> %s = %d\n", what, r);
}

int
main(void)
{
  int r, fd;

  r = write(1, "hello\n", 6);
  show("write(1, \"hello\\n\", 6)", r);
  r = write(2, "to stderr\n", 10);
  show("write(2, ..., 10)", r);
  r = write(0, "via fd 0\n", 9);
  show("write(0, ..., 9)", r);
  r = raw_write(1, "raw ecall\n", 10);
  show("ecall, a7 = SYS_write", r);

  printf("--- ошибки ---\n");
  show("write(1, \"\", 0)", write(1, "", 0));
  show("write(1, buf, -5)", write(1, "abc", -5));
  show("write(1, BAD, 5), консоль", write(1, BAD, 5));
  show("write(-1, ...)", write(-1, "x", 1));
  show("write(NOFILE, ...)", write(NOFILE, "x", 1));
  fd = dup(1);
  close(fd);
  show("write(закрытый fd)", write(fd, "x", 1));

  printf("--- обычный файл ---\n");
  fd = open("t2.tmp", O_CREATE | O_RDWR);
  show("file: write(fd, \"hello\", 5)", write(fd, "hello", 5));
  show("file: write(fd, BAD, 5)", write(fd, BAD, 5));
  close(fd);
  fd = open("t2.tmp", O_RDONLY);
  show("file O_RDONLY: write", write(fd, "x", 1));
  close(fd);
  unlink("t2.tmp");
  exit(0);
}
```

Ожидаемо: 6, 10, 9 (дескриптор 0 тоже консоль), 10 через ручной `ecall`; затем 0 для `n = 0`; −1 для `n < 0`; **0** для плохого адреса на консоли (`copyin` не удался на первом куске, `consolewrite` вернула число записанных байт); −1 для `fd = −1`, `fd = NOFILE = 16` и закрытого дескриптора (`argfd`). Для файла: 5, затем **−1** для плохого адреса (`writei` записал меньше `n`) и −1 для файла, открытого только на чтение (`f->writable == 0`). Ядро ни разу не падает.

Оба варианта пути из оболочки: в первом `echo` пишет на консоль, во втором шелл перенаправил дескриптор 1 на файл, и тот же `write(1, …)` уходит в `writei` и журнал.

```run-xv6 консоль и файл через один и тот же write(1, …)
echo hello
echo hello > t2.txt
cat t2.txt
rm t2.txt
```

## Самопроверка

```quiz
? Перечислите по порядку функции и метки, через которые проходит `write(1, "hi", 2)` от `ecall` до регистра UART.
Заглушка `write` (`li a7, 16`, `ecall`) → `uservec` (трамплин) → `usertrap()` → `syscall()` → `sys_write()` (`argaddr`, `argint`, `argfd`) → `filewrite()` → `devsw[CONSOLE].write` = `consolewrite()` (`either_copyin`/`copyin`) → `uartwrite()` → `WriteReg(THR, c)`. Ожидание передатчика: `sleep` на `tx_chan`, будит `uartintr()` из `devintr()` после `plic_claim()`.
? Где ядро берёт номер системного вызова и аргументы и куда кладёт результат?
Номер — в `p->trapframe->a7` (туда его сохранил `uservec`), аргументы — в `trapframe->a0…a5` (`argraw`). Результат `syscall()` пишет в `trapframe->a0`, `userret` восстанавливает его в `a0`, и после `sret` заглушка возвращает его как значение функции.
? Почему `usertrap()` прибавляет 4 к `epc` до вызова `syscall()` и что будет без этого?
`sepc` указывает на сам `ecall`. Без `+4` после `sret` процесс снова выполнит `ecall` и бесконечно будет повторять системный вызов. Длина `ecall` — 4 байта.
? Что содержат `scause`, `sstatus.SPP` и `satp` сразу после `ecall`, ещё в `uservec`?
`scause = 8` (ecall из U-mode), `SPP = 0` (пришли из пользовательского режима). `satp` — всё ещё таблица процесса: железо таблицу не меняет, её меняет сам `uservec` после сохранения регистров. Поэтому трамплин отображён по одному адресу в обеих таблицах.
? Почему `write(1, (char *)0x3000000000, 5)` возвращает 0, а тот же вызов для обычного файла — −1? Почему ядро не падает?
`argaddr` адрес не проверяет; проверяет `copyin`: `walkaddr` не находит страницу, `vmfault` отказывает (адрес `>= p->sz`), `copyin` возвращает −1. `consolewrite` возвращает число уже записанных байт — 0, а `filewrite` считает неполную запись ошибкой — −1. Ядро не разыменовывает пользовательский адрес напрямую, поэтому page fault в ядре не случается.
? Через какую ловушку обычно приходит прерывание UART «передатчик свободен» и почему не через `usertrap()` пишущего процесса?
Пишущий процесс спит в `uartwrite()`. Если CPU простаивает в планировщике — через `kernelvec` → `kerneltrap()` → `devintr()`; если работает другой процесс — через его `uservec` → `usertrap()` → `devintr()`. Поэтому `uartintr()` не может пользоваться `myproc()`: процесс «чужой» или его нет.
? Какие файлы надо изменить, чтобы добавить системный вызов `getppid`, и что будет, если забыть строку в `syscalls[]`?
`kernel/syscall.h` (номер), `kernel/sysproc.c` (`sys_getppid`), `kernel/syscall.c` (`extern` и строка в таблице), `user/usys.pl` (`entry`), `user/user.h` (прототип), плюс тестовая программа в `UPROGS`. Без строки в таблице `syscalls[23]` = 0: `syscall()` напечатает `unknown sys call 23`, вызов вернёт −1.
? Чем запись в обычный файл отличается от записи на консоль после `filewrite()`?
Вместо `devsw` — ветка `FD_INODE`: запись кусками по 3072 байта, каждый кусок — транзакция `begin_op()` … `end_op()`; `writei()` копирует данные в блоки буферного кэша и отмечает их `log_write()`. Последний `end_op()` делает `commit()` с записью журнала на диск через virtio и прерывание диска. `write` возвращается после фиксации, `f->off` сдвигается.
```
