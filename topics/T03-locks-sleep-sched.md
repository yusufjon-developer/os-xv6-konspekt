# Т3 · Блокировки, сон и планирование: как процессы делят CPU и ждут событий

> [!added] сквозной разбор по лекциям L1, L2, L3, L14, L15, L17, L18, L19 + исходники клона + книга xv6, гл. 7 «Locking», гл. 8 «Scheduling», гл. 9 «Sleep and Wakeup»
> Новой теории здесь нет: всё это было на занятиях, но разбросано по восьми из них. Главный источник — [L18](#p=lectures/L18-2026-11-25): там разобраны реализации спинлока, sleep-блокировки, `sleep_prepare`/`sleep`/`wakeup`, `sched` и `yield`. Здесь эти куски собраны в одну цепочку «таймер → `yield` → `sched` → `swtch` → `scheduler` → другой процесс». Кроме того, сведены в таблицы все блокировки ядра и правила обращения с ними. Что взято не из лекций, помечено: книга, комментарий в коде или разбор исходников.

**О чём страница**

- спинлок: `acquire`/`release`, `push_off`/`pop_off`, почему при захвате выключаются прерывания и что было бы без этого;
- порядок памяти: что дают `__ATOMIC_ACQUIRE` и `__ATOMIC_RELEASE` и во что они компилируются на RISC-V;
- sleep-блокировка: зачем она, где используется (inode, буфер диска), почему её нельзя брать в обработчике прерывания;
- сон и пробуждение в этом клоне: `sleep_prepare` → `release` → `sleep`, потерянное пробуждение и роль `p->lock`;
- переключение контекста от прерывания таймера до другого процесса: два вызова `swtch` через планировщик;
- состояния процесса и функции, которые их меняют; `wait`/`exit`/`kill` и `pipe` как примеры сна и пробуждения;
- какая блокировка что защищает и правила блокировок xv6.

## Где тема в лекциях

| занятие | что было |
|---|---|
| [L1](#p=lectures/L01-2026-09-23) | гонки, мьютекс и спинлок (Def 1.4–1.7), атомарные операции, `amoswap` в `acquire()` |
| [L2](#p=lectures/L02-2026-09-26) | кооперативная и вытесняющая многозадачность, квант времени, состояния процесса в Unix (R, S, D, Z) |
| [L3](#p=lectures/L03-2026-09-30) | `struct context`, `swtch` и «нелинейное исполнение», `struct proc`, `scheduler()` (round robin, `wfi`) |
| [L4](#p=lectures/L04-2026-10-10) | `kmem.lock` в аллокаторе страниц |
| [L5](#p=lectures/L05-2026-10-14), [L6](#p=lectures/L06-2026-10-24) | `usertrap()`, `devintr()`: прерывание таймера → `yield()` |
| [L9](#p=lectures/L09-2026-11-04), [L10](#p=lectures/L10-2026-11-07), [L12](#p=lectures/L12-2026-11-12) | `bcache.lock` и sleep-блокировка буфера; `itable.lock` и `ip->lock`; `ftable.lock` и «спать со спинлоком нельзя» в `fileclose()` |
| [L14](#p=lectures/L14-2026-11-18) | сон в драйвере диска (`b->disk`, канал `b`), сон в `begin_op()`, коммит без `log.lock` |
| [L15](#p=lectures/L15-2026-11-19) | канал `pipe`: производитель и потребитель на каналах `&pi->nread` и `&pi->nwrite` |
| [L17](#p=lectures/L17-2026-11-24) | `allocproc`, `kfork`, `forkret`, `kexit`, `reparent`; диаграмма состояний |
| [L18](#p=lectures/L18-2026-11-25) | **главное:** `kwait`, `kkill`, `sys_pause`, `uptime`; спинлок и sleep-блокировка изнутри; `sleep_prepare`/`sleep`/`wakeup`; `sched`, `yield`; UART |
| [L19](#p=lectures/L19-2026-11-28) | порядок памяти: `relaxed`, `seq_cst`, `acquire`/`release`, `fence` на RISC-V |

## Общая картина

```mermaid
flowchart TD
  TMR["прерывание таймера: clockintr, ticks++, wakeup &ticks"] --> TRAP["usertrap или kerneltrap: which_dev == 2"]
  TRAP --> Y["yield: acquire p->lock, state = RUNNABLE"]
  SYS["системный вызов ждёт события: read пустого pipe, wait, pause, диск"] --> SP["под блокировкой условия: sleep_prepare chan, release"]
  SP --> SL["sleep: acquire p->lock; если chan != 0, state = SLEEPING"]
  EX["exit: kexit, state = ZOMBIE"] --> SCHED
  Y --> SCHED["sched: проверки, swtch из p->context в cpu->context"]
  SL --> SCHED
  SCHED --> S["scheduler: release p->lock, дальше по кругу по proc"]
  S --> PICK["acquire q->lock; q RUNNABLE → RUNNING; swtch из cpu->context в q->context"]
  PICK --> RET["q продолжает внутри своего sched: release q->lock, возврат в usertrap и в user space"]
  WK["wakeup chan: другой процесс или обработчик прерывания"] -. "chan = 0; SLEEPING → RUNNABLE" .-> S
  KL["kill: killed = 1; SLEEPING → RUNNABLE"] -. "процесс снова виден планировщику" .-> S
```

Механизм держится на трёх вещах:

1. **Спинлок** — короткое взаимное исключение между CPU; на время захвата на своём CPU выключены прерывания.
2. **Сон** — процесс, которому нечего делать, отдаёт CPU и становится `SLEEPING`, пока кто-то не сделает `wakeup` на его канале.
3. **Планировщик** — на каждом CPU отдельный поток ядра `scheduler()`. Процессы не переключаются друг на друга напрямую: всегда «процесс → планировщик → процесс», два `swtch`.

## Спинлок

Def Т3.1. **Спинлок** — блокировка, которая при неудаче не усыпляет поток, а крутится в цикле, пока не захватит ([L1](#p=lectures/L01-2026-09-23), Def 1.7). Нужен, чтобы несколько CPU не работали с одними данными одновременно.

> [!oral] L18 · 0:31:00
> Напомню, у нас два типа блокировок. Спинлоки: если не можем захватить блокировку, входим в бесконечный цикл и ждём. Второй тип — sleep-lock, который логичнее было бы назвать тем самым mutex: когда он не может захватить блокировку, он передаёт управление планировщику, чтобы тот поставил какой-то другой процесс.

```xv6 kernel/spinlock.h#L1-L8
```

```xv6 kernel/spinlock.c#L19-L42
```

```steps acquire() и release()
kernel/spinlock.c#L24 | `push_off()`: выключить прерывания на **этом** CPU (со счётчиком вложенности). Это делается **до** захвата: иначе было бы окно, когда блокировка уже наша, а прерывания ещё включены (книга, §7.5).
kernel/spinlock.c#L25-L26 | Этот же CPU уже держит блокировку — ошибка программирования, `panic("acquire")`. Повторного (рекурсивного) захвата xv6 не допускает.
kernel/spinlock.c#L37-L38 | Атомарный обмен: записать 1 и получить старое значение. 0 — блокировка наша; 1 — держит другой CPU, крутимся. Компилируется в `amoswap.w.aq` ([L1](#p=lectures/L01-2026-09-23)).
kernel/spinlock.c#L41 | Запомнить, какой CPU держит блокировку: это нужно `holding()`.
kernel/spinlock.c#L48-L51 | `release()`: держит не этот CPU — `panic("release")`; обнулить `cpu`.
kernel/spinlock.c#L73 | Атомарная запись 0 с порядком `release`: все записи критической секции станут видны другим CPU раньше, чем блокировка освободится ([L19](#p=lectures/L19-2026-11-28)).
kernel/spinlock.c#L75 | `pop_off()`: вернуть прерывания, если это была самая внешняя блокировка и до неё они были включены.
```

### Почему выключаются прерывания: взаимоблокировка с обработчиком

Некоторые блокировки берёт и обычный код, и обработчик прерывания: `tickslock` берут `sys_pause()`/`sys_uptime()` и `clockintr()`, `cons.lock` — `consoleread()` и `consoleintr()`, `disk.vdisk_lock` — `virtio_disk_rw()` и `virtio_disk_intr()`, `tx_lock` — `uartwrite()` и `uartintr()`. Кроме того, `wakeup()` из любого обработчика берёт `p->lock` всех процессов.

```mermaid
sequenceDiagram
  participant P as sys_uptime на CPU 0
  participant L as tickslock
  participant I as clockintr на CPU 0
  P->>L: acquire — взяли
  Note over P,I: пришло прерывание таймера, P прерван
  I->>L: acquire — занято
  Note over I: крутится — отпустить может только P,<br/>а P продолжит, лишь когда обработчик вернётся
```

> [!added] книга xv6, §7.5 «Locks and interrupts» + комментарий kernel/spinlock.c:24
> Поэтому правило: если блокировку берёт обработчик прерывания, держать её с включёнными прерываниями нельзя. xv6 поступает проще и строже: **любой** `acquire()` выключает прерывания на своём CPU. Другие CPU прерывания получают как обычно и, если надо, честно ждут блокировку. В самом xv6 сценарий с картинки закончился бы не вечным циклом, а `panic("acquire")`: `holding()` увидит, что блокировку держит тот же CPU.

```xv6 kernel/spinlock.c#L88-L116
```

`push_off`/`pop_off` — это `intr_off`/`intr_on` «со счётчиком» ([L18](#p=lectures/L18-2026-11-25), 0:37:18). Код часто держит две блокировки сразу (`wait_lock` и `pp->lock` в `kwait()`), и отпускание внутренней не должно включить прерывания. `noff` считает глубину, `intena` помнит, были ли прерывания включены до первого `push_off`. Чтение и сброс бита `SIE` делаются одной инструкцией `csrrc` ([kernel/riscv.h:76-81](xv6:kernel/riscv.h#L76-L81)).

Следствие, которое важно для всего остального: **пока CPU держит хоть один спинлок, на нём нет прерываний, а значит, нет и вытеснения по таймеру.** Критические секции под спинлоком должны быть короткими, и спать в них нельзя.

## Порядок памяти: acquire и release

Атомарность обмена — только половина дела. Данные, которые защищает блокировка, — обычные переменные, и компилятор с процессором могут переставить обращения к ним через захват или освобождение ([L19](#p=lectures/L19-2026-11-28)).

Def Т3.2. Операция с порядком **`acquire`** (для загрузки): ничего, что идёт после неё, нельзя выполнить раньше неё. Операция с порядком **`release`** (для сохранения): ничего, что идёт до неё, нельзя выполнить позже неё ([L19](#p=lectures/L19-2026-11-28), Def 19.6–19.7).

| где | порядок | что гарантирует | RISC-V |
|---|---|---|---|
| `acquire()`, [spinlock.c:37](xv6:kernel/spinlock.c#L37) | `__ATOMIC_ACQUIRE` | обращения критической секции не «всплывут» выше захвата | `amoswap.w.aq` |
| `release()`, [spinlock.c:73](xv6:kernel/spinlock.c#L73) | `__ATOMIC_RELEASE` | записи критической секции видны до того, как другой CPU увидит `locked = 0` | по комментарию `fence rw,w` + `sw`; в сборке клона `fence iorw,ow` + `amoswap.w` ([L19](#p=lectures/L19-2026-11-28)) |
| флаг `started`, [main.c:33-36](xv6:kernel/main.c#L33-L36) | release / acquire | CPU 1, 2 видят всё, что построил CPU 0 | `fence` вокруг записи и чтения |

Prop Т3.1. Если CPU 1 отпустил блокировку, а CPU 2 её затем взял, то CPU 2 видит все записи, которые CPU 1 сделал под этой блокировкой. Это пара release → acquire из [L19](#p=lectures/L19-2026-11-28) (Prop 19.1). Поэтому поля под блокировкой (`p->state`, `pi->nread`, `ticks`…) — обычные переменные: ни `volatile`, ни атомарные операции им не нужны.

> [!added] книга xv6, §7.6 «Instruction and memory ordering»
> Книга приводит пример: без барьера запись в новый элемент списка могла бы «уехать» за `release()`, и другой CPU, взяв блокировку, увидел бы элемент с неинициализированным `next`.

## Sleep-блокировка

Def Т3.3. **Sleep-блокировка** — блокировка, при неудачном захвате которой процесс **засыпает** и отдаёт CPU ([L18](#p=lectures/L18-2026-11-25), Def 18.4). Её можно держать долго, в том числе пока сам процесс спит в ожидании диска. Прерывания она не выключает.

```xv6 kernel/sleeplock.h#L1-L9
```

```xv6 kernel/sleeplock.c#L21-L44
```

Внутри — обычный спинлок `lk`, который защищает поля `locked` и `pid`. Ожидание — тот же паттерн сна, что и везде: канал — сама блокировка `lk`.

> [!oral] L18 · 0:49:02
> Поскольку sleep-lock отдаёт управление планировщику, если блокировку нельзя взять, значит, мы действуем в контексте какого-то процесса. В этом и вся суть sleep-lock'а.

Где в xv6 sleep-блокировки и почему не спинлок:

| блокировка | что держат под ней | почему нужен сон |
|---|---|---|
| `b->lock`, [kernel/buf.h:6](xv6:kernel/buf.h#L6) | содержимое блока между `bread()` и `brelse()` | `bread()` → `virtio_disk_rw()` спит до прерывания диска, держа `b->lock` ([L9](#p=lectures/L09-2026-11-04), [L14](#p=lectures/L14-2026-11-18)) |
| `ip->lock`, [kernel/file.h:21](xv6:kernel/file.h#L21) | поля inode между `ilock()` и `iunlock()` | `ilock()` читает inode с диска, `readi`/`writei` читают и пишут блоки ([L10](#p=lectures/L10-2026-11-07)) |

> [!added] книга xv6, §7.8 «Sleep locks»
> Почему не спинлок: держать его, пока ждёшь диск, — значит на миллисекунды выключить прерывания (а прерывание диска как раз и нужно, чтобы дождаться). Хуже того, нельзя уступить CPU со спинлоком: другой поток, который на этом же CPU закрутится на этой блокировке, не даст держателю продолжить. Обратное ограничение: sleep-блокировку нельзя брать в обработчике прерывания (там нет процесса, который мог бы уснуть) и внутри критической секции спинлока. Спинлок внутри sleep-блокировки — можно.

## Сон и пробуждение

> [!oral] L18 · 0:53:28
> Достаточно часто встречался такой паттерн: `sleep_prepare`, потом отпускаем какую-нибудь внутреннюю блокировку, потом вызываем `sleep`.

Паттерн всегда один и тот же. Пример — ожидание данных в канале:

```xv6 kernel/pipe.c#L118-L128
```

```xv6 kernel/proc.c#L545-L595
```

Def Т3.4. **Канал** (`chan`) — произвольный адрес, который договорились использовать как имя события ([L18](#p=lectures/L18-2026-11-25), Def 18.5). `sleep_prepare(chan)` записывает его в `p->chan`; `wakeup(chan)` обнуляет `chan` у всех, кто его ждёт, и переводит уже уснувших в `RUNNABLE`; `sleep()` усыпляет процесс, только если `p->chan` всё ещё не 0.

### Потерянное пробуждение

Def Т3.5. **Потерянное пробуждение** (lost wakeup): ждущий проверил условие («данных нет») и собирается уснуть, а будящий успел изменить условие и вызвать `wakeup` **до** того, как ждущий уснул. `wakeup` никого не нашёл, а ждущий потом уснёт и, возможно, навсегда.

Наивная версия «проверить под блокировкой → отпустить → уснуть» именно так и ломается. Блокировку условия надо отпустить до сна (иначе будящий не сможет изменить условие, а спать со спинлоком нельзя). Значит, между `release` и сном всегда есть окно. В этом клоне окно закрывает регистрация **до** `release`:

```mermaid
sequenceDiagram
  participant R as читатель pipe
  participant P as pi->lock + данные
  participant W as писатель
  R->>P: acquire, nread == nwrite: пусто
  R->>R: sleep_prepare &nread: p.chan = &nread
  R->>P: release
  W->>P: acquire, пишет байты
  W->>R: wakeup &nread: p.chan = 0, state ещё RUNNING
  W->>P: release
  R->>R: sleep: acquire p.lock, chan == 0 → не спать
  R->>P: acquire, данные есть — читаем
```

Если бы `wakeup` пришёл позже, `sleep()` уже поставил бы `SLEEPING`, и `wakeup` перевёл бы процесс в `RUNNABLE`. В обоих порядках пробуждение не теряется.

> [!added] разбор kernel/proc.c:545-595 + книга xv6, §9.1–9.2
> Зачем здесь `p->lock`:
> - **В `sleep()`** проверка `p->chan != 0`, запись `SLEEPING` и `sched()` идут под одним захватом `p->lock`. `wakeup` тоже берёт `p->lock`, поэтому он не может вклиниться между «chan ещё не 0» и «state = SLEEPING». Иначе: `wakeup` обнулил бы `chan`, увидел `RUNNING` и ушёл, а процесс уснул бы навсегда.
> - **Отпускает этот `p->lock` уже планировщик** ([kernel/proc.c:463](xv6:kernel/proc.c#L463)), после того как `swtch` полностью сохранил регистры процесса. Поэтому `wakeup` на другом CPU не сделает процесс `RUNNABLE`, пока тот ещё работает на своём стеке, и второй CPU не запустит его посреди `swtch`.
> - **В `sleep_prepare()`** `p->lock` нужен потому, что `p->chan` читает `wakeup` на другом CPU: поле защищено `p->lock` ([kernel/proc.h:85-87](xv6:kernel/proc.h#L85-L87)), и пара release → acquire гарантирует, что запись `chan` видна.
> - **`sleep_prepare` строго до `release` блокировки условия.** Если поменять порядок, между `release` и `sleep_prepare` будящий успеет сделать `wakeup`, не найдёт подписчика, и пробуждение потеряется.

> [!nb]
> В оригинальном xv6-riscv (и в книге прошлых лет) была одна функция `sleep(chan, lk)`: она брала `p->lock`, отпускала `lk`, ставила `chan` и `SLEEPING` и вызывала `sched`. В клоне курса она разделена на `sleep_prepare(chan)` + `sleep()`, а `lk` отпускает сам вызывающий. Текущая редакция книги (гл. 9) уже описывает версию клона. В книге глава «Locking» — 7, «Scheduling» — 8, «Sleep and Wakeup» — 9; на некоторых страницах конспекта стоят номера старой редакции.

### Сон всегда в цикле

`wakeup` будит **всех** на канале, а `kill` будит процесс вообще без события. Поэтому после пробуждения условие всегда проверяется заново: `while (условие не выполнено) { sleep_prepare; release; sleep; acquire; }`. Книга называет лишние пробуждения ложными (spurious): «с их точки зрения пробуждение было ложным, и они должны снова уснуть» (§9.3). Отсюда же: каналы можно делить, это лишь лишние пробуждения.

Кто на чём спит в ядре клона:

| кто спит | условие | канал | блокировка условия | кто будит |
|---|---|---|---|---|
| `kwait()` | нет детей-зомби | `p` (сам родитель) | `wait_lock` | `kexit()` ребёнка: `wakeup(p->parent)`; `reparent()` |
| `sys_pause()` | прошло < n тиков | `&ticks` | `tickslock` | `clockintr()` на каждом тике |
| `piperead()` | канал пуст и писатель есть | `&pi->nread` | `pi->lock` | `pipewrite()`, `pipeclose()` |
| `pipewrite()` | канал полон | `&pi->nwrite` | `pi->lock` | `piperead()`, `pipeclose()` |
| `consoleread()` | нет целой строки | `&cons.r` | `cons.lock` | `consoleintr()` |
| `uartwrite()` | `tx_busy` | `&tx_chan` | `tx_lock` | `uartintr()` |
| `virtio_disk_rw()` | нет свободных дескрипторов / `b->disk == 1` | `&disk.free[0]` / `b` | `disk.vdisk_lock` | `free_desc()` / `virtio_disk_intr()` |
| `begin_op()`, `sys_sync()` | идёт коммит / нет места в журнале | `&log` | `log.lock` | `end_op()` |
| `acquiresleep()` | блокировка занята | `lk` | `lk->lk` | `releasesleep()` |

## Переключение контекста

Def Т3.6. **Контекст** в смысле `swtch` — регистры `ra`, `sp`, `s0`–`s11` ([L3](#p=lectures/L03-2026-09-30), Def 3.1). Остальные регистры либо уже сохранил компилятор (caller-saved), либо лежат в `trapframe` (пользовательские).

```xv6 kernel/swtch.S#L8-L40
```

> [!oral] L3 · 19-50-21 · 0:02:42
> После работы `swtch` мы в ту процедуру, в которой работали, не возвращаемся. Мы вернёмся в неё когда-нибудь в другое время — когда восстановим тот контекст, который вызвал эту функцию `swtch`.

Квант времени отмеряет таймер: `timerinit()` в M-mode разрешает S-mode пользоваться `stimecmp` ([kernel/start.c:56-65](xv6:kernel/start.c#L56-L65)), а `clockintr()` после каждого тика заводит следующий через `1000000` единиц `time` — около 0,1 с в QEMU ([L18](#p=lectures/L18-2026-11-25), 0:24:08).

### Процесс A уступает CPU процессу B

```mermaid
sequenceDiagram
  participant A as процесс A, поток ядра
  participant S as scheduler, поток CPU
  participant B as процесс B, поток ядра
  Note over A: user mode, пришло прерывание таймера
  A->>A: uservec → usertrap → devintr → clockintr, вернул 2
  A->>A: yield: acquire A.lock, A.state = RUNNABLE
  A->>A: sched: проверки, intena в локальную переменную
  A->>S: swtch 1: регистры в A.context, загрузить cpu.context
  Note over S: ret в scheduler, на строку после своего swtch
  S->>S: intena = 0, c.proc = 0, release A.lock
  S->>S: дальше по proc: acquire B.lock, B RUNNABLE
  S->>S: B.state = RUNNING, c.proc = B
  S->>B: swtch 2: регистры в cpu.context, загрузить B.context
  Note over B: ret внутрь sched, где B когда-то уснул или уступил
  B->>B: восстановить intena, вернуться из sched
  B->>B: yield или sleep: release B.lock
  B->>B: usertrap → prepare_return → userret → sret
```

```steps Код переключения: от таймера до другого процесса
kernel/trampoline.S#L21-L97 | Прерывание таймера в user mode: `uservec` сохраняет пользовательские регистры в `trapframe`, переходит на стек ядра процесса и таблицу страниц ядра, вызывает `usertrap()` ([L5](#p=lectures/L05-2026-10-14)).
kernel/trap.c#L213-L216 | `devintr()`: `scause = 0x8000000000000005` — прерывание таймера, вернуть 2 ([L6](#p=lectures/L06-2026-10-24)).
kernel/trap.c#L166-L180 | `clockintr()`: на CPU 0 `ticks++` и `wakeup(&ticks)` под `tickslock`; на каждом CPU — следующий тик через `stimecmp`.
kernel/trap.c#L84-L86 | Таймер (`which_dev == 2`) — уступить CPU: `yield()`. Так же в `kerneltrap()`, если процесс был в ядре с включёнными прерываниями ([kernel/trap.c:156-158](xv6:kernel/trap.c#L156-L158)).
kernel/proc.c#L500-L508 | `yield()`: `acquire(&p->lock)`, `p->state = RUNNABLE`, `sched()`. `release` в строке 507 выполнится, когда процесс снова получит CPU.
kernel/proc.c#L485-L492 | `sched()` проверяет инварианты: держим `p->lock`, и **только** его (`noff == 1`); состояние уже не `RUNNING`; прерывания выключены.
kernel/proc.c#L494-L495 | Запомнить `intena` (это свойство потока, а не CPU) и `swtch(&p->context, &mycpu()->context)` — **первый** `swtch`: в поток планировщика этого CPU.
kernel/proc.c#L453-L463 | Планировщик «возвращается» из своего `swtch` в строке 453. `intena = 0`, `c->proc = 0` и `release(&p->lock)` — блокировку A, взятую в `yield()`, отпускает другой поток.
kernel/proc.c#L441-L442 | Новый оборот: на миг включить прерывания (если все спят, разбудить их может только прерывание), снова выключить.
kernel/proc.c#L445-L452 | Round robin: идём по `proc[]`, под `p->lock` ищем `RUNNABLE`. Нашли B: `RUNNING`, `c->proc = B`.
kernel/proc.c#L453 | **Второй** `swtch(&c->context, &p->context)`: регистры планировщика в `cpu->context`, загрузить контекст B. `B.lock` остаётся взятым — его отпустит B.
kernel/proc.c#L496 | B оказывается на строке после своего `swtch` в `sched()` — там, где он когда-то уступил CPU. Восстанавливает свой `intena`.
kernel/proc.c#L507 | B выходит из `sched()` в `yield()` (или в `sleep()`, если спал) и отпускает `B.lock`.
kernel/trap.c#L88-L94 | B возвращается из `usertrap()`: `prepare_return()` и `satp` процесса для `userret`.
kernel/trampoline.S#L100-L152 | `userret` ставит таблицу страниц B, восстанавливает его регистры из `trapframe`, `sret` — B в user mode.
kernel/proc.c#L465-L468 | Если на обороте никого `RUNNABLE` не нашлось — `wfi` до прерывания ([L3](#p=lectures/L03-2026-09-30), Def 3.4).
```

Новый процесс в первый раз попадает не в `sched()`, а в `forkret()`: `allocproc()` кладёт её адрес в `p->context.ra` ([kernel/proc.c:143-147](xv6:kernel/proc.c#L143-L147)), и `forkret()` первым делом отпускает `p->lock`, взятый планировщиком ([kernel/proc.c:519-520](xv6:kernel/proc.c#L519-L520), [L17](#p=lectures/L17-2026-11-24)).

> [!added] книга xv6, §8.3–8.4 + комментарии kernel/proc.c
> `p->lock` нарушает обычное правило «кто взял, тот и отпускает»: его берут в одном потоке, а отпускают в другом. Причина — `p->state` и `p->context` должны меняться как одно целое. Если бы `yield()` отпустил блокировку до `swtch`, другой CPU мог бы увидеть `RUNNABLE` и запустить A, пока регистры A ещё сохраняются, — два CPU на одном стеке ядра.

## Состояния процесса

```xv6 kernel/proc.h#L79-L93
```

```mermaid
stateDiagram-v2
  [*] --> UNUSED: procinit
  UNUSED --> USED: allocproc из kfork или userinit
  USED --> UNUSED: freeproc при ошибке kfork
  USED --> RUNNABLE: kfork или userinit
  RUNNABLE --> RUNNING: scheduler, swtch в процесс
  RUNNING --> RUNNABLE: yield по таймеру
  RUNNING --> SLEEPING: sleep после sleep_prepare, если chan не 0
  SLEEPING --> RUNNABLE: wakeup chan или kkill
  RUNNING --> ZOMBIE: kexit
  ZOMBIE --> UNUSED: kwait родителя, freeproc
```

| переход | функция | строка | под какой блокировкой |
|---|---|---|---|
| `UNUSED → USED` | `allocproc()` | [proc.c:114-126](xv6:kernel/proc.c#L114-L126) | `p->lock` (возвращается взятой) |
| `USED → RUNNABLE` | `kfork()`, `userinit()` | [proc.c:300-302](xv6:kernel/proc.c#L300-L302), [proc.c:228](xv6:kernel/proc.c#L228) | `p->lock` |
| `RUNNABLE → RUNNING` | `scheduler()` | [proc.c:446-452](xv6:kernel/proc.c#L446-L452) | `p->lock` (отпустит процесс) |
| `RUNNING → RUNNABLE` | `yield()` | [proc.c:504-506](xv6:kernel/proc.c#L504-L506) | `p->lock` (отпустит планировщик) |
| `RUNNING → SLEEPING` | `sleep()` | [proc.c:566-570](xv6:kernel/proc.c#L566-L570) | `p->lock` |
| `SLEEPING → RUNNABLE` | `wakeup()`, `kkill()` | [proc.c:581-593](xv6:kernel/proc.c#L581-L593), [proc.c:609-616](xv6:kernel/proc.c#L609-L616) | `p->lock` |
| `RUNNING → ZOMBIE` | `kexit()` | [proc.c:355-358](xv6:kernel/proc.c#L355-L358) | `wait_lock` + `p->lock` |
| `ZOMBIE → UNUSED` | `kwait()` → `freeproc()` | [proc.c:384-401](xv6:kernel/proc.c#L384-L401) | `wait_lock` + `pp->lock` |

Сравнение с Unix-состояниями R, S, D, Z — в [L2](#p=lectures/L02-2026-09-26): в xv6 `RUNNABLE` и `RUNNING` вместе — это R, а сон один (`SLEEPING`) на месте S и D. «Прерываемость» сна в xv6 решает сам код ожидания: проверяет он `killed()` в цикле или нет.

## wait, exit, kill: сон и пробуждение на примере процессов

```mermaid
sequenceDiagram
  participant Rd as родитель: kwait
  participant WL as wait_lock
  participant Ch as ребёнок: kexit
  Rd->>WL: acquire
  Rd->>Rd: обход proc: детей-зомби нет
  Rd->>Rd: sleep_prepare p, release wait_lock, sleep → SLEEPING
  Ch->>WL: acquire
  Ch->>Ch: reparent: дети уходят к init
  Ch->>Rd: wakeup p.parent → RUNNABLE
  Ch->>Ch: acquire Ch.lock, xstate, state = ZOMBIE
  Ch->>WL: release
  Ch->>Ch: sched → scheduler, тот отпустит Ch.lock
  Rd->>WL: acquire — проснулся, снова обход
  Rd->>Rd: acquire Ch.lock — ждёт, пока scheduler её не отпустит
  Rd->>Rd: ZOMBIE: copyout xstate, freeproc, return pid
```

```steps kexit() и kwait() — где блокировки
kernel/proc.c#L347-L353 | `kexit()`: под `wait_lock` отдать детей `init`'у и разбудить родителя. Будить до `ZOMBIE` безопасно: родитель не продвинется дальше `acquire(&wait_lock)`, пока ребёнок её держит (книга, §9.4).
kernel/proc.c#L355-L360 | Под `p->lock` — `xstate` и `ZOMBIE`, затем `release(&wait_lock)`. Порядок захвата `wait_lock` → `p->lock`.
kernel/proc.c#L363-L364 | `sched()` и больше никогда не вернуться. `p->lock` отпустит планировщик.
kernel/proc.c#L376-L386 | `kwait()`: `wait_lock`, потом `pp->lock` каждого ребёнка. `pp->lock` гарантирует, что ребёнок не посреди `kexit()`/`swtch()`: пока он ещё исполняется на своём стеке ядра, планировщик держит его `p->lock`.
kernel/proc.c#L397-L401 | Зомби найден: `freeproc()` освобождает `trapframe` и таблицу страниц. Сам `kexit()` этого сделать не мог — он на них исполнялся ([L17](#p=lectures/L17-2026-11-24)).
kernel/proc.c#L408-L417 | Детей нет или нас убили — −1. Иначе спать на канале `p`, условие защищено `wait_lock`.
```

`kill` ([L18](#p=lectures/L18-2026-11-25), Def 18.2) — тоже «пробуждение без события»: `kkill()` ставит `killed = 1` и спящего переводит в `RUNNABLE` ([kernel/proc.c:609-616](xv6:kernel/proc.c#L609-L616)). Процесс выходит из `sleep()`, его цикл ожидания либо сам видит `killed()` (`kwait`, `sys_pause`, `piperead`, `pipewrite`, `consoleread`) и возвращает −1, либо снова засыпает (диск, журнал), и тогда процесс умрёт на проверке `killed(p)` в `usertrap()` ([kernel/trap.c:81-82](xv6:kernel/trap.c#L81-L82)).

> [!added] книга xv6, §9.4
> Почему драйвер диска не проверяет `killed`: дисковая операция может быть частью многошаговой транзакции ФС. Бросить её посередине — испортить файловую систему.

## pipe: производитель и потребитель

Подробно — [L15](#p=lectures/L15-2026-11-19). С точки зрения синхронизации канал — образцовый пример:

```steps pipewrite / piperead — синхронизация
kernel/pipe.c#L13-L20 | Условие — счётчики `nread`, `nwrite` и флаги концов, всё под одним спинлоком `pi->lock`. Пусто: `nwrite == nread`; полно: `nwrite == nread + PIPESIZE`.
kernel/pipe.c#L82-L87 | Писатель берёт `pi->lock`. Читателей нет или писатель убит — −1.
kernel/pipe.c#L88-L93 | Полно: разбудить читателей (`&pi->nread`), подписаться на `&pi->nwrite`, отпустить `pi->lock`, уснуть. После пробуждения — снова под блокировку и проверка.
kernel/pipe.c#L95-L102 | Есть место: по байту `copyin` и в кольцевой буфер. Всё это время `pi->lock` держится, поэтому читатель видит только целые порции.
kernel/pipe.c#L105-L106 | Конец записи: разбудить читателей, отпустить блокировку.
kernel/pipe.c#L118-L128 | Читатель: пусто и писатель жив — спать на `&pi->nread`; проверка `killed`.
kernel/pipe.c#L129-L141 | Забрать всё, что есть (не больше `n`), и разбудить писателей на `&pi->nwrite`.
kernel/pipe.c#L58-L74 | Закрытие конца тоже будит: читатели увидят конец файла, писатели — ошибку.
```

Два разных канала (`&nread` и `&nwrite`) нужны, чтобы писатели не будили писателей, а читатели — читателей (книга, §9.3).

## Какая блокировка что защищает

Сверено по клону: объявления, `initlock`/`initsleeplock` и комментарии.

| блокировка | тип | объявление | что защищает | берёт обработчик прерывания? | лекция |
|---|---|---|---|---|---|
| `p->lock` | спин | [proc.h:83](xv6:kernel/proc.h#L83) | `state`, `chan`, `killed`, `xstate`, `pid`; захват слота в `allocproc`; передачу процесса между ним и планировщиком через `swtch` | да: `wakeup()` из `clockintr`, `uartintr`, `consoleintr`, `virtio_disk_intr` | [L3](#p=lectures/L03-2026-09-30), [L18](#p=lectures/L18-2026-11-25) |
| `wait_lock` | спин | [proc.c:23-27](xv6:kernel/proc.c#L23-L27) | `p->parent` у всех процессов; условие сна в `kwait`; упорядочивает одновременные `exit` | нет | [L18](#p=lectures/L18-2026-11-25) |
| `pid_lock` | спин | [proc.c:16](xv6:kernel/proc.c#L16) | счётчик `nextpid` | нет | — |
| `tickslock` | спин | [trap.c:9-10](xv6:kernel/trap.c#L9-L10) | `ticks`; условие сна в `sys_pause` | да: `clockintr` | [L18](#p=lectures/L18-2026-11-25) |
| `cons.lock` | спин | [console.c:47-56](xv6:kernel/console.c#L47-L56) | буфер ввода консоли `cons.buf` и индексы `r`, `w`, `e` | да: `consoleintr` | [L1](#p=lectures/L01-2026-09-23) (init) |
| `tx_lock` | спин | [uart.c:41-44](xv6:kernel/uart.c#L41-L44) | `tx_busy` и запись в регистр `THR` | да: `uartintr` | [L18](#p=lectures/L18-2026-11-25) |
| `bcache.lock` | спин | [bio.c:25-33](xv6:kernel/bio.c#L25-L33) | LRU-список и поля `dev`, `blockno`, `refcnt` всех буферов | нет | [L9](#p=lectures/L09-2026-11-04) |
| `b->lock` | **sleep** | [buf.h:6](xv6:kernel/buf.h#L6) | данные блока `b->data`, `valid`, пока буфер у процесса; держится и во время обмена с диском | нельзя | [L9](#p=lectures/L09-2026-11-04), [L14](#p=lectures/L14-2026-11-18) |
| `itable.lock` | спин | [fs.c:169-181](xv6:kernel/fs.c#L169-L181) | `ip->ref`, `ip->dev`, `ip->inum` (кто занимает слот таблицы inode) | нет | [L10](#p=lectures/L10-2026-11-07) |
| `ip->lock` | **sleep** | [file.h:21](xv6:kernel/file.h#L21) | все остальные поля inode: `valid`, `type`, `nlink`, `size`, `addrs`; заодно `f->off` в `fileread`/`filewrite` | нельзя | [L10](#p=lectures/L10-2026-11-07) |
| `log.lock` | спин | [log.c:40-48](xv6:kernel/log.c#L40-L48) | `outstanding`, `committing`, `lh`, `ncommit`; условие сна в `begin_op`/`sys_sync` | нет | [L14](#p=lectures/L14-2026-11-18) |
| `pi->lock` | спин | [pipe.c:13-20](xv6:kernel/pipe.c#L13-L20) | `data`, `nread`, `nwrite`, `readopen`, `writeopen` одного канала | нет | [L15](#p=lectures/L15-2026-11-19) |
| `kmem.lock` | спин | [kalloc.c:21-24](xv6:kernel/kalloc.c#L21-L24) | список свободных страниц `freelist` | нет | [L4](#p=lectures/L04-2026-10-10) |
| `ftable.lock` | спин | [file.c:17-20](xv6:kernel/file.c#L17-L20) | `f->ref` и тип всех `struct file`: выделение и закрытие | нет | [L12](#p=lectures/L12-2026-11-12) |
| `disk.vdisk_lock` | спин | [virtio_disk.c:57](xv6:kernel/virtio_disk.c#L57) | дескрипторы virtio, `free[]`, `used_idx`, `info[]`, `b->disk` | да: `virtio_disk_intr` | [L14](#p=lectures/L14-2026-11-18) |
| `lk->lk` в sleep-блокировке | спин | [sleeplock.h:4](xv6:kernel/sleeplock.h#L4) | `locked`, `pid` самой sleep-блокировки | нет | [L18](#p=lectures/L18-2026-11-25) |
| `pr.lock` | спин | [printk.c:23](xv6:kernel/printk.c#L23) | вывод `printk` целиком: строки разных CPU не перемешиваются | при панике не берётся | [L18](#p=lectures/L18-2026-11-25) |

> [!nb]
> Поля `struct proc` ниже `parent` (`kstack`, `sz`, `pagetable`, `trapframe`, `context`, `ofile`, `cwd`, `name`) блокировкой не защищены: их трогает только сам процесс ([kernel/proc.h:95](xv6:kernel/proc.h#L95)). Исключение — `freeproc()` в `kwait()`, но к этому моменту ребёнок уже не исполняется, и это гарантирует `pp->lock`.

## Правила блокировок xv6

1. **Порядок захвата один на всё ядро.** Если путь держит две блокировки сразу, он берёт их в фиксированном порядке, иначе два CPU возьмут их «крест-накрест» и встанут навсегда (книга, §7.4). В клоне:
   - `wait_lock` → `p->lock` (комментарий [proc.c:26](xv6:kernel/proc.c#L26); `kwait`, `kexit`, `reparent` → `wakeup`);
   - любая блокировка условия → `p->lock`: `wakeup`, `sleep_prepare` и `killed()` берут `p->lock`, пока держится `pi->lock`, `tickslock`, `cons.lock`, `tx_lock`, `vdisk_lock`, `log.lock`, `lk->lk`;
   - `log.lock` → `bcache.lock` (`log_write` → `bpin`, [log.c:228-243](xv6:kernel/log.c#L228-L243));
   - inode каталога → inode файла (`create`, `unlink` в `sysfile.c`), дальше буфер → `vdisk_lock` (книга, §7.4);
   - наоборот нельзя: держа `p->lock`, другие блокировки не берут. Поэтому `kfork()` отпускает `np->lock` перед `acquire(&wait_lock)` и берёт её снова потом ([kernel/proc.c:294-302](xv6:kernel/proc.c#L294-L302)).
2. **Нельзя спать и уступать CPU со спинлоком.** `sched()` проверяет `noff == 1` (только `p->lock`) и паникует `"sched locks"`. Поэтому блокировку условия отпускают между `sleep_prepare` и `sleep`, `end_op()` вызывает `commit()` без `log.lock` ([L14](#p=lectures/L14-2026-11-18)), `fileclose()` отпускает `ftable.lock` до `iput` ([L12](#p=lectures/L12-2026-11-12)), `bget()` отпускает `bcache.lock` до `acquiresleep` ([L9](#p=lectures/L09-2026-11-04)).
3. **Перед `sched()`:** взять свой `p->lock`, сменить `p->state` (не `RUNNING`), не держать ничего другого; прерывания выключены ([L18](#p=lectures/L18-2026-11-25), таблица проверок `sched`).
4. **Спинлок — с выключенными прерываниями**, это делает сам `acquire()`. Критические секции короткие.
5. **Без повторного захвата.** Второй `acquire` той же блокировки на том же CPU — `panic("acquire")`.
6. **Sleep-блокировка — только в контексте процесса.** Не в обработчике прерывания, не в планировщике и не под спинлоком. Спинлок под sleep-блокировкой — можно.
7. **Поля `state`, `chan`, `killed`, `xstate`, `pid` меняют только под `p->lock`**, `parent` — только под `wait_lock`.
8. **Сон всегда в цикле `while`** с перепроверкой условия под его блокировкой; циклы, которые можно прервать, проверяют `killed()`.
9. **Подписка на канал — до отпускания блокировки условия, `wakeup` — под ней** (или после изменения условия под ней). Тогда пробуждение не теряется.

## Где что лежит

| файл | функции | роль |
|---|---|---|
| [kernel/spinlock.h](xv6:kernel/spinlock.h#L1-L8), [kernel/spinlock.c](xv6:kernel/spinlock.c#L11-L116) | `initlock`, `acquire`, `release`, `holding`, `push_off`, `pop_off` | спинлок и выключение прерываний со счётчиком |
| [kernel/sleeplock.h](xv6:kernel/sleeplock.h#L1-L9), [kernel/sleeplock.c](xv6:kernel/sleeplock.c#L12-L55) | `initsleeplock`, `acquiresleep`, `releasesleep`, `holdingsleep` | долгие блокировки с засыпанием |
| [kernel/proc.c](xv6:kernel/proc.c#L545-L595) | `sleep_prepare`, `sleep`, `wakeup` | сон и пробуждение на каналах |
| [kernel/proc.c](xv6:kernel/proc.c#L421-L543) | `scheduler`, `sched`, `yield`, `forkret` | планировщик и уход в него |
| [kernel/proc.c](xv6:kernel/proc.c#L105-L419), [kernel/proc.c](xv6:kernel/proc.c#L597-L641) | `allocproc`, `freeproc`, `kfork`, `reparent`, `kexit`, `kwait`, `kkill`, `killed` | жизненный цикл и состояния процесса |
| [kernel/proc.h](xv6:kernel/proc.h#L1-L104) | `struct context`, `struct cpu` (`noff`, `intena`), `enum procstate`, `struct proc` | что сохраняется и под какой блокировкой |
| [kernel/swtch.S](xv6:kernel/swtch.S#L8-L40) | `swtch` | сохранить 14 регистров, загрузить другие 14 |
| [kernel/trap.c](xv6:kernel/trap.c#L37-L95), [kernel/trap.c](xv6:kernel/trap.c#L136-L220) | `usertrap`, `kerneltrap`, `clockintr`, `devintr` | таймер → `yield()` |
| [kernel/start.c](xv6:kernel/start.c#L54-L66) | `timerinit` | первый тик, доступ S-mode к `stimecmp` |
| [kernel/riscv.h](xv6:kernel/riscv.h#L76-L81), [kernel/riscv.h](xv6:kernel/riscv.h#L308-L328) | `rc_sstatus`, `intr_on`, `intr_off`, `intr_get` | бит `SIE` в `sstatus` |
| [kernel/sysproc.c](xv6:kernel/sysproc.c#L67-L112) | `sys_pause`, `sys_kill`, `sys_uptime` | сон по тикам, `ticks` под `tickslock` |
| [kernel/pipe.c](xv6:kernel/pipe.c#L58-L143) | `pipeclose`, `pipewrite`, `piperead` | производитель и потребитель |
| [kernel/main.c](xv6:kernel/main.c#L33-L44) | флаг `started`, вызов `scheduler()` | release/acquire при загрузке; вход каждого CPU в планировщик |

## Тонкости и ловушки

- **`p->lock` через `swtch`.** Это единственная блокировка, которую берёт один поток, а отпускает другой: `yield`/`sleep`/`kexit` берут — `scheduler` отпускает; `scheduler` берёт — `yield`/`sleep`/`forkret` отпускают. Отпусти её раньше `swtch` — и второй CPU может запустить процесс, чьи регистры ещё не сохранены.
- **`intena` сохраняется в `sched()`, а планировщик обнуляет его** ([kernel/proc.c:456](xv6:kernel/proc.c#L456), [kernel/proc.c:494-496](xv6:kernel/proc.c#L494-L496)). `intena` лежит в `struct cpu`, но по смыслу принадлежит потоку. Процесс, который уснул из системного вызова с включёнными прерываниями, оставил в `mycpu()->intena` единицу. Если бы планировщик её не обнулил, его `release(&p->lock)` включил бы прерывания посреди обхода таблицы и перед `wfi`. Вернувшись в процесс, `sched()` кладёт обратно его собственное значение.
- **Зачем `intr_on(); intr_off();` в начале оборота планировщика.** Если все процессы спят, разбудить кого-то может только прерывание, а планировщик всё время держит прерывания выключенными. Короткое окно даёт отложенным прерываниям сработать ([L3](#p=lectures/L03-2026-09-30)).
- **Вытеснение бывает и в ядре.** `kerneltrap()` тоже вызывает `yield()` по таймеру. Это возможно, только если прерывания включены, то есть код не держит ни одного спинлока. Поэтому `kerneltrap` сохраняет `sepc` и `sstatus` в локальных переменных и восстанавливает их после `yield()`: пока он был снят с CPU, другие ловушки их перезаписали ([kernel/trap.c:160-163](xv6:kernel/trap.c#L160-L163)).
- **`myproc()` сам выключает прерывания** ([kernel/proc.c:82-90](xv6:kernel/proc.c#L82-L90)): между чтением `tp` и чтением `c->proc` процесс могли бы снять и продолжить на другом CPU. `holding()` и `mycpu()` вызываются только с уже выключенными прерываниями.
- **`wakeup()` проходит по всей таблице и будит всех на канале.** Это просто, но дорого, и все разбуженные, кроме одного, обычно сразу засыпают снова (книга, §9.6). В Linux вместо этого очереди ожидания (wait queues).
- **Комментарий в `wakeup()` неточен:** «set it back to RUNNING», а код ставит `RUNNABLE` ([L18](#p=lectures/L18-2026-11-25)). Запускает процесс только планировщик.
- **`kill` может опоздать.** `kkill()` будит только процесс в состоянии `SLEEPING`. Если `kill` придёт после проверки `killed()` в цикле, но до `sleep()` (процесс ещё `RUNNING` и только подписан на канал), процесс уснёт и заметит `killed` лишь после настоящего события. Книга (§9.6) признаёт эту гонку. `kkill()` не обнуляет `p->chan`; это безвредно, потому что следующий `sleep_prepare` его перезапишет.
- **`wakeup` из обработчика прерывания — ещё одна причина выключать прерывания под `p->lock`.** Процесс в `sleep()` держит свой `p->lock`; если бы на этом CPU пришёл таймер, `clockintr()` → `wakeup(&ticks)` попытался бы взять тот же `p->lock`.
- **`iput()` берёт sleep-блокировку под спинлоком `itable.lock`** ([kernel/fs.c:360-363](xv6:kernel/fs.c#L360-L363)). Это исключение из правила 6, и оно корректно только потому, что `ref == 1`: никто другой этот inode держать не может, и `acquiresleep` не уснёт.
- **В `pipewrite` вся порция копируется под спинлоком `pi->lock`.** Читатель не увидит половину записи, но и не сможет читать, пока писатель не заполнит канал или не закончит. Отсюда ровно 512 байт на `read` в запуске ниже.
- **`sys_pause` может «проспать».** Процесс просыпается на тике, но запустится, когда до него дойдёт планировщик ([L18](#p=lectures/L18-2026-11-25), 0:27:32).
- **Планировщик без приоритетов.** Каждый оборот — проход по всей таблице `proc[]`, и каждый `RUNNABLE` процесс получает за проход не больше одного кванта: после возврата из процесса обход продолжается со следующего слота. Приоритетов, nice и учёта прошлого потребления CPU нет; про них в Unix — [L2](#p=lectures/L02-2026-09-26).

## Посмотреть самому

Программа показывает три вещи. (1) `pause` и `uptime`: сон по тикам. (2) Производитель и потребитель через `pipe`: производитель одним `write` отдаёт 4096 байт, а медленный потребитель читает с паузами в 2 тика. Канал вмещает 512 байт, поэтому `write` много раз засыпает на `&pi->nwrite`, и его длительность — это время сна. (3) Четыре счётных процесса на трёх CPU: никто не голодает, все крутятся по очереди за счёт `yield` по таймеру. Дети ничего не печатают сами (вывод в xv6 идёт по символу, и строки перемешались бы), а возвращают результат через код `exit`.

```run-prog prodcons pipe-производитель и потребитель, pause, uptime, вытеснение
#include "kernel/types.h"
#include "user/user.h"

#define TOTAL 4096
static char buf[TOTAL];

int
main(void)
{
  int p[2], st, n, reads, total, t0;

  // 1. pause и uptime: сон на канале &ticks
  t0 = uptime();
  pause(10);
  printf("pause(10): прошло %d тиков\n", uptime() - t0);

  // 2. производитель и потребитель через pipe (PIPESIZE = 512)
  pipe(p);
  int pid = fork();
  if (pid == 0) {
    close(p[0]);
    memset(buf, 'x', TOTAL);
    int t = uptime();
    n = write(p[1], buf, TOTAL);  // канал полон -> sleep на &pi->nwrite
    exit(n == TOTAL ? uptime() - t : -1);
  }
  close(p[1]);
  reads = total = 0;
  pause(5);                       // производитель заполнит канал и уснёт
  while ((n = read(p[0], buf, TOTAL)) > 0) {
    reads++;
    total += n;
    if (reads <= 2)
      printf("read #%d: %d байт\n", reads, n);
    pause(2);                     // медленный потребитель
  }
  wait(&st);
  printf("потребитель: %d байт за %d read, последний read = %d (EOF)\n",
         total, reads, n);
  printf("производитель: write(%d) длился %d тиков\n", TOTAL, st);

  // 3. вытеснение: 4 счётных процесса на 3 CPU, по 20 тиков
  int start = uptime();
  for (int i = 0; i < 4; i++) {
    if (fork() == 0) {
      int cnt = 0;
      while (uptime() < start + 20)
        cnt++;
      exit(cnt / 1000);
    }
  }
  for (int i = 0; i < 4; i++) {
    int w = wait(&st);
    printf("pid %d: %d тыс. вызовов uptime\n", w, st);
  }
  printf("всего прошло %d тиков\n", uptime() - start);
  exit(0);
}
```

Ожидается: `pause(10)` — 10 или 11 тиков; каждый `read` получает ровно 512 байт (писатель держит `pi->lock`, пока не заполнит канал), всего 4096 байт за 8 `read`, затем `read = 0` — писатель завершился, `pipeclose` разбудил читателя; `write(4096)` длится порядка 15–20 тиков, хотя сам ничего не считает — это время сна. В части 3 у всех четырёх процессов счётчики одного порядка, а общее время — около 20 тиков: никто не ждал, пока другие закончат.

`forktest` заполняет всю таблицу процессов: `fork` до отказа `allocproc()` (свободных слотов `UNUSED` больше нет, `NPROC = 64`), потом `wait` по каждому. Это массовый проход `UNUSED → USED → RUNNABLE → RUNNING → ZOMBIE → UNUSED`. Тест `preempt` из `usertests`: два процесса в бесконечном цикле не мешают родителю дочитать канал, потому что таймер их вытесняет; потом `kill` и `wait`.

```run-xv6 forktest: NPROC процессов, fork/exit/wait
forktest
```

> [!nb]
> Тест вытеснения `usertests preempt` в QEMU на ВМ идёт дольше 5 минут, поэтому в кнопку он не включён. Запуск вручную: `ssh ora7` → `cd ~/xv6-work && make qemu` → `usertests preempt`.

Сколько раз каждая блокировка берётся в коде ядра, где они создаются и сам `swtch` в собранном ядре:

```run-sh блокировки ядра: подсчёт acquire, initlock, swtch
grep -c 'acquire(' kernel/*.c | grep -v ':0$'
grep -oh 'acquire(&[a-z_.>-]*' kernel/*.c | sort | uniq -c | sort -rn
grep -n 'initlock(&\|initsleeplock(&' kernel/*.c
riscv64-unknown-elf-objdump -d kernel/kernel | awk '/<swtch>:/,/^$/' | head -32
```

В первом списке больше всего `acquire` в `proc.c` (`p->lock`, `wait_lock`). Во втором видно, что `p->lock` (под именами `p`, `pp`, `np`) берут чаще всего, а `lk->lk` — внутренний спинлок sleep-блокировок. В `spinlock.c` одна строка с `acquire(` — это определение функции. `swtch` в дизассемблере — ровно 14 `sd`, 14 `ld` и `ret`.

## Самопроверка

```quiz
? Зачем `acquire()` выключает прерывания, и почему делает это до атомарного обмена?
Блокировку может брать обработчик прерывания (`tickslock` — `clockintr`, `cons.lock` — `consoleintr`, `p->lock` — `wakeup` из обработчиков). Если прерывание придёт на CPU, который её держит, обработчик будет ждать держателя, а держатель не продолжит, пока обработчик не вернётся (в xv6 сработает `panic("acquire")`). Выключить нужно до обмена, иначе остаётся миг, когда блокировка уже взята, а прерывания ещё включены.
? Что будет, если вызвать `sleep_prepare(chan)` после `release` блокировки условия, а не до?
Между `release` и `sleep_prepare` будящий может изменить условие и вызвать `wakeup(chan)`. Подписчика ещё нет, пробуждение пропадёт; потом процесс подпишется, `sleep()` увидит `chan != 0` и уснёт, возможно навсегда (lost wakeup).
? Почему `sleep()` держит `p->lock` от проверки `p->chan` до `sched()`, и кто этот `p->lock` отпускает?
`wakeup` тоже берёт `p->lock`, поэтому он не вклинится между «chan ещё не 0» и «state = SLEEPING» (иначе обнулил бы `chan`, увидел `RUNNING` и ушёл). Отпускает блокировку планировщик после `swtch`, когда регистры процесса уже сохранены: до этого никакой другой CPU не сделает процесс `RUNNABLE` и не запустит его.
? Процесс A по таймеру уступает CPU процессу B. Какие два `swtch` выполняются и куда возвращается каждый?
`sched()` в A: `swtch(&A->context, &cpu->context)` — возврат в `scheduler()` на строку после его `swtch`; там `release(A->lock)`. Затем `scheduler()` находит B: `swtch(&cpu->context, &B->context)` — возврат внутрь `sched()` B, откуда B когда-то ушёл; B отпускает свой `p->lock` в `yield()`/`sleep()` и возвращается в `usertrap()`.
? Почему у inode и буфера sleep-блокировка, а у `pi->lock` и `kmem.lock` — спинлок? Можно ли взять sleep-блокировку в обработчике прерывания?
Под `ip->lock` и `b->lock` процесс ждёт диск — это долго, а со спинлоком нельзя спать и нельзя надолго выключать прерывания. Под `pi->lock` и `kmem.lock` — несколько инструкций, спинлок дешевле. В обработчике прерывания нет процесса, которого можно усыпить, поэтому sleep-блокировку там брать нельзя.
? Почему `kfork()` отпускает `np->lock` перед `acquire(&wait_lock)`?
Порядок захвата в xv6 — `wait_lock`, потом `p->lock` (`kwait`, `kexit`). Взять `wait_lock`, держа `np->lock`, — обратный порядок; вместе с `kwait` другого процесса это могло бы дать взаимоблокировку. Поэтому `np->lock` отпускается, `parent` записывается под `wait_lock`, и затем `np->lock` берётся снова, чтобы поставить `RUNNABLE`.
? Почему `kexit()` не освобождает память процесса сам и как `kwait()` не освобождает её слишком рано?
`kexit()` исполняется на стеке ядра процесса и с его таблицей страниц, освобождать их под собой нельзя. Освобождает родитель в `kwait()` через `freeproc()`. Он берёт `pp->lock` ребёнка, а её держит планировщик, пока ребёнок не закончит `swtch`; поэтому родитель видит `ZOMBIE` только у процесса, который уже не исполняется.
? Что дают `__ATOMIC_ACQUIRE` в `acquire()` и `__ATOMIC_RELEASE` в `release()` и почему не хватило бы обычного `lk->locked = 0`?
`acquire` не даёт обращениям критической секции выполниться раньше захвата, `release` — позже освобождения; в итоге тот, кто возьмёт блокировку следующим, видит все записи предыдущего держателя. Обычное присваивание не даёт ни барьера (на RISC-V нужен `fence`), ни гарантии атомарности записи по стандарту C.
```
