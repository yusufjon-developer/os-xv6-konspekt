# Литература и инструменты

<p class="lede">Всё, что лектор показывал или называл на занятиях (с местом в записи), плюс официальные материалы по xv6. Список литературы по ОС на первом занятии был «TBA» и позже не объявлялся.</p>

## Официальные материалы xv6

| что | где | зачем |
|---|---|---|
| Исходники xv6-riscv | [github.com/mit-pdos/xv6-riscv](https://github.com/mit-pdos/xv6-riscv), локально `D:\VirtualMachines\shared\xv6-riscv` | то, что разбирали на занятиях; конспект ссылается на коммит `fa2ddcb` |
| Книга «xv6: a simple, Unix-like teaching operating system» | [mit-pdos.github.io/xv6-riscv-book](https://mit-pdos.github.io/xv6-riscv-book/) (онлайн, совпадает с текущим кодом: `kexec`, `pause`) | источник всех выносок «дополнено» |
| Курс MIT 6.1810 | [расписание 2025](https://pdos.csail.mit.edu/6.1810/2025/schedule.html), [справочные материалы](https://pdos.csail.mit.edu/6.1810/2025/reference.html) | лекции и лабораторные на том же xv6 |
| RISC-V calling convention | [riscv-calling.pdf](https://pdos.csail.mit.edu/6.1810/2025/readings/riscv-calling.pdf) | регистры `a0–a7`, `ra`, `sp` |
| Тулчейн | [riscv-gnu-toolchain](https://github.com/riscv/riscv-gnu-toolchain) (ссылка из README xv6) | [L3](#p=lectures/L03-2026-09-30), 30.09: «надо собрать или скачать кросс-компилятор» |

## Что показывал или называл лектор

| ресурс | занятие | что это |
|---|---|---|
| **Elixir** — [elixir.bootlin.com](https://elixir.bootlin.com/linux/latest/source) | [L3](#p=lectures/L03-2026-09-30) (`task_struct`), [L20](#p=lectures/L20-2026-12-01) (ext4) | кросс-референсер исходников Linux: все структуры и функции кликабельны. «Очень полезный инструмент» |
| **Compiler Explorer** — [godbolt.org](https://godbolt.org) | [L19](#p=lectures/L19-2026-11-28), 0:48 | код → ассемблер разных компиляторов; разбирали атомики |
| Спецификация **virtio** (OASIS) | [L13](#p=lectures/L13-2026-11-14), 0:48–1:08 | [v1.1](https://docs.oasis-open.org/virtio/virtio/v1.1/cs01/virtio-v1.1-cs01.html), [v1.4](https://docs.oasis-open.org/virtio/virtio/v1.4/virtio-v1.4.html) — feature bits, очереди |
| Документация ядра по **ext4** | [L20](#p=lectures/L20-2026-12-01), 1:02 | [docs.kernel.org/filesystems/ext4](https://docs.kernel.org/filesystems/ext4/) |
| `readelf`, `objdump`, `nm` | [L16](#p=lectures/L16-2026-11-21), [L17](#p=lectures/L17-2026-11-24) | формат ELF; в ВМ — с префиксом `riscv64-unknown-elf-` |
| `man 2 open`, `man 7 pipe` | [L12](#p=lectures/L12-2026-11-12), [L15](#p=lectures/L15-2026-11-19) | системные вызовы Linux для сравнения |
| `debugfs` (e2fsprogs) | [L8](#p=lectures/L08-2026-10-31), 0:24 | заглянуть в структуры ext2/3/4, спасение данных |
| `htop` | [L2](#p=lectures/L02-2026-09-26), 1:09 | процессы и их состояния вживую |
| PuTTY | [L2](#p=lectures/L02-2026-09-26), 0:08 | подключение к последовательному порту (UART) в Windows |
| Э. Таненбаум, «Современные операционные системы» | [L7](#p=lectures/L07-2026-10-28), [L20](#p=lectures/L20-2026-12-01) | inode = «i-узел»; графики выбора размера блока |
| πfs (pifs) на GitHub | [L7](#p=lectures/L07-2026-10-28), 0:24 | шуточная ФС, «хранит данные в числе π» |
| Intel SDM | [L19](#p=lectures/L19-2026-11-28), [L21](#p=lectures/L21-2026-12-03) | руководство по инструкциям x86 |

## Инструменты на этом компьютере

- **ВМ `ora7-lab`** с xv6, QEMU, gcc и gdb — см. [P1 · Сборка, запуск и отладка](#p=practice/P01-build-run-debug).
- **Этот конспект:** `python serve.py` в папке `конспект` — сайт с кнопками запуска; исходники страниц — Markdown в той же папке (открываются в IntelliJ IDEA / Obsidian).
