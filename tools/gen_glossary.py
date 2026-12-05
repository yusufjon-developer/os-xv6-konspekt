# Генерирует конспект\glossary.md — указатель Def/Prop/Alg/Thm всех страниц со ссылками на якоря.
# Якорь на сайте: id="def-<метка>-<N>-<k>" (ставит app.js у абзаца, начинающегося с «Def N.k.»).
import os, re, glob

ROOT = r"C:\Users\zhang\Documents\MSU\Операционные системы\конспект"
PAT = re.compile(r"^(?:> )?(Def|Prop|Alg|Thm) (\d+)\.(\d+)\.?\s+(.*)$")
rows = []
for f in sorted(glob.glob(os.path.join(ROOT, "**", "*.md"), recursive=True)):
    rel = os.path.relpath(f, ROOT).replace("\\", "/")
    if rel in ("glossary.md",) or rel.startswith("site/"):
        continue
    pid = rel[:-3]
    txt = open(f, encoding="utf-8").read().replace("\r\n", "\n")
    m0 = re.search(r"^# (.+)$", txt, re.M)
    short = (m0.group(1).split("·")[0].strip() if m0 else pid)
    for ln in txt.split("\n"):
        m = PAT.match(ln)
        if not m:
            continue
        kind, a, b, rest = m.groups()
        tm = re.match(r"\*\*(.+?)\*\*\s*(\(([^)]{1,80})\))?", rest)
        if tm:
            term, en = tm.group(1).rstrip(".:"), (tm.group(3) or "")
        else:
            term, en = re.split(r"[.:—]", rest, 1)[0][:70], ""
        term = re.sub(r"`", "", term).strip()
        en = en.strip()
        anchor = f"def-{kind.lower()}-{a}-{b}"
        rows.append((term, en, f"{kind} {a}.{b}", pid, short, anchor))

def key(r):
    t = r[0].lower().lstrip("«\"(")
    return (0 if re.match(r"[а-яё]", t) else 1, t)

rows.sort(key=key)
out = ["# Указатель определений", "",
       f'<p class="lede">Все определения, утверждения и алгоритмы конспекта ({len(rows)} шт.), по алфавиту. Ссылка ведёт прямо к абзацу на странице. Файл собирается скриптом <code>gen_glossary.py</code> — руками не править.</p>', "",
       "| термин | англ. / пояснение | метка | где |", "|---|---|---|---|"]
letter = None
for term, en, lab, pid, short, anchor in rows:
    first = term[:1].upper()
    if first != letter and re.match(r"[А-ЯЁ]", first):
        letter = first
    term_md = term.replace("|", "\\|")
    en_md = en.replace("|", "\\|")
    out.append(f"| **{term_md}** | {en_md} | {lab} | [{short}](#p={pid}&a={anchor}) |")
open(os.path.join(ROOT, "glossary.md"), "w", encoding="utf-8").write("\n".join(out) + "\n")
print(f"glossary.md: {len(rows)} записей")
