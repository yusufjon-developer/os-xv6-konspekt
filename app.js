/* Конспект ОС: рендер Markdown, просмотрщик исходников xv6, пошаговые разборы, запуск в ora7. */
(function () {
  "use strict";
  const D = window.OS_DATA || { pages: [], src: {}, defs: {}, refs: {} };
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} },
  };
  const RUN_TOKEN = ($('meta[name="run-token"]') || {}).content || "";
  const CAN_RUN = !!RUN_TOKEN && location.protocol.startsWith("http");
  const pageById = Object.fromEntries(D.pages.map((p) => [p.id, p]));

  /* ---------- маршрут: #p=<страница>&c=<файл>&l=<a>-<b> ---------- */
  function parseHash() {
    const h = new URLSearchParams(location.hash.slice(1));
    return { p: h.get("p") || "index", c: h.get("c"), l: h.get("l"), a: h.get("a") };
  }
  function setHash(st, replace) {
    const h = new URLSearchParams();
    h.set("p", st.p);
    if (st.c) h.set("c", st.c);
    if (st.c && st.l) h.set("l", st.l);
    const s = "#" + h.toString().replace(/%2F/g, "/");
    if (replace) history.replaceState(null, "", s); else history.pushState(null, "", s);
  }
  let cur = parseHash();

  /* ---------- ссылки xv6:путь#La-Lb ---------- */
  function parseRef(s) {
    const m = /^(?:xv6:)?([^#:\s]+?)(?:(?:#L|:)(\d+)(?:-L?(\d+))?)?$/.exec(s.trim());
    if (!m) return null;
    return { path: m[1], a: m[2] ? +m[2] : null, b: m[3] ? +m[3] : (m[2] ? +m[2] : null) };
  }
  const refLabel = (r) => r.path + (r.a ? ":" + r.a + (r.b && r.b !== r.a ? "–" + r.b : "") : "");

  /* ---------- подсветка с разбиением на строки ---------- */
  function langOf(path) {
    if (/\.(c|h)$/.test(path)) return "c";
    if (/\.S$/.test(path)) return "mipsasm";
    if (/Makefile$/.test(path)) return "makefile";
    if (/\.pl$/.test(path)) return "perl";
    if (/\.py$/.test(path)) return "python";
    return "plaintext";
  }
  function hlLines(text, lang) {
    let html;
    try { html = window.hljs ? hljs.highlight(text, { language: lang, ignoreIllegals: true }).value : esc(text); }
    catch (e) { html = esc(text); }
    const out = []; let stack = []; let line = "";
    const re = /(<span[^>]*>)|(<\/span>)|(\n)|([^<\n]+|<)/g; let m;
    while ((m = re.exec(html))) {
      if (m[1]) { stack.push(m[1]); line += m[1]; }
      else if (m[2]) { stack.pop(); line += m[2]; }
      else if (m[3]) { line += "</span>".repeat(stack.length); out.push(line); line = stack.join(""); }
      else line += m[4];
    }
    out.push(line + "</span>".repeat(stack.length));
    return out;
  }
  const defsOf = (name) => (D.defs[name] || []);

  /* ---------- Markdown ---------- */
  let mermaidN = 0;
  const renderer = new marked.Renderer();
  renderer.link = function (href, title, text) {
    if (href && href.startsWith("xv6:")) {
      const r = parseRef(href);
      return `<a class="xref" data-ref="${esc(href.slice(4))}" title="${esc(refLabel(r))}">${text}</a>`;
    }
    if (href && href.startsWith("#p=")) return `<a href="${esc(href)}">${text}</a>`;
    return `<a href="${esc(href)}" target="_blank" rel="noopener">${text}</a>`;
  };
  renderer.heading = function (text, level, raw) {
    const id = "h-" + raw.toLowerCase().replace(/<[^>]+>/g, "").replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "");
    return `<h${level} id="${id}">${text}</h${level}>`;
  };
  renderer.code = function (code, info) {
    info = (info || "").trim();
    const [lang, ...rest] = info.split(/\s+/); const arg = rest.join(" ");
    if (lang === "mermaid") return `<div class="diagram"><pre class="mermaid" id="mm${++mermaidN}">${esc(code)}</pre>${arg ? `<div class="cap">${esc(arg)}</div>` : ""}</div>`;
    if (lang === "xv6") return xv6Block(arg, code);
    if (lang === "steps") return `<div class="steps" data-title="${esc(arg)}" data-src="${esc(code)}"></div>`;
    if (lang === "run-prog") return `<div class="run" data-kind="prog" data-name="${esc(rest[0] || "demo")}" data-title="${esc(rest.slice(1).join(" "))}" data-src="${esc(code)}"></div>`;
    if (lang === "run-xv6" || lang === "run-sh") return `<div class="run" data-kind="${lang.slice(4)}" data-title="${esc(arg)}" data-src="${esc(code)}"></div>`;
    if (lang === "quiz") return quizBlock(code);
    if (lang === "meta") return metaBlock(code);
    const l = lang && hljs.getLanguage(lang) ? lang : "plaintext";
    return `<pre><code class="hljs">${hlLines(code, l).join("\n")}</code></pre>`;
  };
  function xv6Block(arg, body) {
    const r = parseRef(arg || "");
    if (!r || !D.src[r.path]) return `<div class="callout ask"><span class="ctag">нет файла</span>${esc(arg)}</div>`;
    const lines = D.src[r.path].split("\n");
    const a = r.a || 1, b = r.b || lines.length;
    const own = body && body.trim();
    const text = own ? body.replace(/\n$/, "") : lines.slice(a - 1, b).join("\n");
    const hl = hlLines(text, langOf(r.path));
    const rows = hl.map((h, i) => (own ? "" : `<span class="lnum">${String(a + i).padStart(4)}</span>  `) + h).join("\n");
    return `<div class="codecap"><a class="xref" data-ref="${esc(arg)}">${esc(refLabel(r))}</a>${own ? '<span>· версия с экрана лектора</span>' : ""}</div><pre><code class="hljs">${rows}</code></pre>`;
  }
  function quizBlock(code) {
    const items = code.split(/^\?\s+/m).filter((s) => s.trim());
    return items.map((it) => {
      const nl = it.indexOf("\n"); const q = nl < 0 ? it : it.slice(0, nl); const a = nl < 0 ? "" : it.slice(nl + 1);
      return `<details class="quiz"><summary>${marked.parseInline(q.trim())}</summary>${marked.parse(a.trim())}</details>`;
    }).join("");
  }
  function metaBlock(code) {
    const rows = code.split("\n").filter((s) => s.includes(":")).map((s) => {
      const i = s.indexOf(":"); return `<dt>${esc(s.slice(0, i).trim())}</dt><dd>${marked.parseInline(s.slice(i + 1).trim())}</dd>`;
    });
    return `<div class="meta"><dl>${rows.join("")}</dl></div>`;
  }
  marked.use({ renderer, gfm: true, breaks: false });

  const CALLOUT = { board: "с экрана", oral: "устно", notes: "из тетради", added: "дополнено", nb: "NB", ask: "под вопросом", def: "Def", thm: "Thm", alg: "Alg" };
  function postProcess(root) {
    // выноски > [!type] подпись
    $$("blockquote", root).forEach((bq) => {
      const p = bq.firstElementChild; if (!p) return;
      const m = /^\s*\[!(\w+)\]\s*([^\n<]*)/.exec(p.innerHTML); if (!m || !CALLOUT[m[1]]) return;
      const type = m[1]; const label = m[2].trim();
      p.innerHTML = p.innerHTML.replace(m[0], "").replace(/^\s*<br>\s*/, "");
      if (!p.textContent.trim() && !p.querySelector("img,code")) p.remove();
      bq.classList.add("callout", type);
      const tag = document.createElement("span"); tag.className = "ctag";
      tag.textContent = CALLOUT[type] + (label ? " · " + label : "");
      bq.prepend(tag);
    });
    // inline-код: имя функции/структуры или путь → ссылка
    $$(":not(pre) > code", root).forEach((c) => {
      if (c.closest("a,h1,h2,h3")) return;
      const t = c.textContent.trim();
      const pm = /^((?:kernel|user|mkfs)\/[\w.]+)(?::(\d+)(?:-(\d+))?)?$/.exec(t);
      if (pm && D.src[pm[1]]) { const a = mk("a", "xref", t); a.dataset.ref = pm[1] + (pm[2] ? "#L" + pm[2] + (pm[3] ? "-L" + pm[3] : "") : ""); c.replaceWith(a); return; }
      const nm = /^(?:struct\s+)?([A-Za-z_]\w*)(?:\(\))?$/.exec(t);
      if (nm && D.defs[nm[1]]) { const a = mk("a", "ident", t); a.dataset.name = nm[1]; c.replaceWith(a); }
    });
    // якоря определений: абзац «Def 4.2. …» получает id="def-def-4-2"
    $$("p", root).forEach((p) => {
      const m = /^(Def|Prop|Alg|Thm) (\d+)\.(\d+)/.exec(p.textContent.trim());
      if (m && !p.id) { p.id = `def-${m[1].toLowerCase()}-${m[2]}-${m[3]}`; p.classList.add("deflabel"); }
    });
    $$(".steps", root).forEach(initSteps);
    $$(".run", root).forEach(initRun);
  }
  function mk(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  /* ---------- навигация ---------- */
  function renderNav() {
    const groups = {};
    D.pages.forEach((p) => (groups[p.group] = groups[p.group] || []).push(p));
    const nav = $("#sidebar"); nav.innerHTML = "";
    Object.entries(groups).forEach(([g, list]) => {
      const box = mk("div", "nav-group"); box.append(mk("h4", null, g));
      list.forEach((p) => {
        const a = mk("a", "nav-link"); a.href = "#p=" + p.id; a.dataset.id = p.id;
        const m = /^([LTPТВ]\d+[а-яa-z]?)\s*[·.—-]\s*(.*)$/.exec(p.title);
        if (m) { a.append(mk("span", "d", m[1] + dateOf(p.id))); a.append(document.createTextNode(m[2])); }
        else a.textContent = p.title;
        box.append(a);
      });
      nav.append(box);
    });
  }
  function dateOf(id) { const m = /(\d{4})-(\d\d)-(\d\d)/.exec(id); return m ? ` · ${m[3]}.${m[2]}` : ""; }

  function renderPage(id) {
    const p = pageById[id] || pageById.index || D.pages[0];
    const art = $("#article");
    if (!p) { art.innerHTML = "<h1>Нет страниц</h1><p>Запусти build_site.py.</p>"; return; }
    mermaidN = 0;
    art.innerHTML = marked.parse(p.md);
    postProcess(art);
    $$(".nav-link").forEach((a) => a.classList.toggle("active", a.dataset.id === p.id));
    document.title = p.title.replace(/<[^>]+>/g, "") + " — ОС";
    renderToc();
    if (window.mermaid) {
      const dark = getComputedStyle(document.documentElement).colorScheme === "dark";
      mermaid.initialize({ startOnLoad: false, theme: dark ? "dark" : "neutral", securityLevel: "strict", fontFamily: "IBM Plex Sans" });
      mermaid.run({ nodes: $$(".mermaid", art) }).catch((e) => console.warn(e));
    }
    $("#foot").textContent = `Сборка ${D.built || ""} · исходники xv6-riscv @ ${D.commit || ""}`;
    window.scrollTo(0, 0);
  }
  function renderToc() {
    const hs = $$("#article h2, #article h3");
    const toc = $("#toc"); toc.innerHTML = hs.length ? "<h4>На странице</h4>" : "";
    hs.forEach((h) => { const a = mk("a", h.tagName === "H3" ? "lvl3" : "", h.textContent); a.href = "#"; a.onclick = (e) => { e.preventDefault(); h.scrollIntoView({ behavior: "smooth" }); }; a.dataset.for = h.id; toc.append(a); });
  }
  window.addEventListener("scroll", () => {
    const hs = $$("#article h2, #article h3"); let act = null;
    hs.forEach((h) => { if (h.getBoundingClientRect().top < 120) act = h.id; });
    $$("#toc a").forEach((a) => a.classList.toggle("active", a.dataset.for === act));
  }, { passive: true });

  /* ---------- панель кода ---------- */
  const codeHist = []; let codeIdx = -1; let curFile = null;
  function openCode(ref, opts = {}) {
    const r = typeof ref === "string" ? parseRef(ref) : ref;
    if (!r || !D.src[r.path]) return;
    document.body.classList.add("drawer-open"); $("#drawer").hidden = false;
    if (!opts.noHist) { codeHist.splice(codeIdx + 1); codeHist.push(r); codeIdx = codeHist.length - 1; }
    if (curFile !== r.path) renderFile(r.path);
    $$("#code tr.hl").forEach((tr) => tr.classList.remove("hl"));
    if (r.a) {
      for (let i = r.a; i <= (r.b || r.a); i++) { const tr = $("#L" + i); if (tr) tr.classList.add("hl"); }
      const tr = $("#L" + r.a);
      if (tr) { const sc = $("#codeScroll"); sc.scrollTop = Math.max(0, tr.offsetTop - sc.clientHeight / 3); }
    }
    $("#codePath").innerHTML = r.path.split("/").map((s, i, a) => (i === a.length - 1 ? `<b>${esc(s)}</b>` : esc(s))).join(" / ") + (r.a ? ` <span class="muted">:${r.a}${r.b && r.b !== r.a ? "–" + r.b : ""}</span>` : "");
    $$("#tree a").forEach((a) => a.classList.toggle("active", a.dataset.path === r.path));
    if (!opts.noHash) { cur.c = r.path; cur.l = r.a ? r.a + (r.b && r.b !== r.a ? "-" + r.b : "") : null; setHash(cur, true); }
    if (!opts.keepSteps) $("#stepbar").hidden = true;
  }
  function renderFile(path) {
    curFile = path;
    const lines = hlLines(D.src[path], langOf(path));
    $("#code").innerHTML = lines.map((h, i) => `<tr id="L${i + 1}"><td class="ln">${i + 1}</td><td class="src">${h || " "}</td></tr>`).join("");
    linkIdents($("#code"), path);
  }
  function linkIdents(root, path) {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => (n.parentElement.closest(".ln,.hljs-comment,.hljs-string") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    const nodes = []; while (w.nextNode()) nodes.push(w.currentNode);
    nodes.forEach((n) => {
      const t = n.nodeValue; const re = /\b[A-Za-z_]\w*\b/g; let m, last = 0, frag = null;
      while ((m = re.exec(t))) {
        if (!D.defs[m[0]]) continue;
        frag = frag || document.createDocumentFragment();
        frag.append(t.slice(last, m.index));
        const a = mk("a", "id", m[0]); a.dataset.name = m[0]; frag.append(a); last = m.index + m[0].length;
      }
      if (frag) { frag.append(t.slice(last)); n.replaceWith(frag); }
    });
  }
  function renderTree() {
    const t = $("#tree"); const dirs = {};
    Object.keys(D.src).forEach((p) => { const d = p.includes("/") ? p.split("/")[0] : "."; (dirs[d] = dirs[d] || []).push(p); });
    t.innerHTML = Object.entries(dirs).map(([d, fs]) => `<div class="dir">${esc(d)}</div>` + fs.map((p) => `<a href="#" data-path="${esc(p)}">${esc(p.split("/").pop())}</a>`).join("")).join("");
  }
  function closeCode() { document.body.classList.remove("drawer-open"); $("#drawer").hidden = true; cur.c = null; cur.l = null; setHash(cur, true); }

  /* ---------- поповер идентификатора ---------- */
  function showPop(name, x, y) {
    const defs = defsOf(name); const refs = (D.refs[name] || []);
    const pages = D.pages.filter((p) => new RegExp("\\b" + name + "\\b").test(p.md)).slice(0, 8);
    let h = `<h5>${esc(name)}</h5>`;
    if (defs.length) h += `<div class="sec">Определение</div>` + defs.map((d) => `<a href="#" data-ref="${esc(d[0])}#L${d[1]}">${esc(d[0])}:${d[1]} <span class="muted">${d[2]}</span></a>`).join("");
    if (refs.length) h += `<div class="sec">Используется (${refs.length})</div>` + refs.slice(0, 40).map((r) => `<a href="#" data-ref="${esc(r[0])}#L${r[1]}">${esc(r[0])}:${r[1]}</a>`).join("");
    if (pages.length) h += `<div class="sec">В конспекте</div>` + pages.map((p) => `<a href="#p=${esc(p.id)}" data-page="1">${esc(p.title)}</a>`).join("");
    const pop = $("#pop"); pop.innerHTML = h; pop.hidden = false;
    const W = innerWidth, H = innerHeight; pop.style.left = Math.min(x, W - 440) + "px"; pop.style.top = Math.min(y + 12, H - 300) + "px";
  }
  document.addEventListener("click", (e) => {
    const pop = $("#pop");
    const id = e.target.closest("a.id"); const xr = e.target.closest("a.xref,[data-ref]"); const ident = e.target.closest("a.ident");
    if (id) { e.preventDefault(); showPop(id.dataset.name, e.clientX, e.clientY); return; }
    if (ident) { e.preventDefault(); const d = defsOf(ident.dataset.name)[0]; if (d) openCode({ path: d[0], a: d[1], b: d[1] }); return; }
    if (xr && xr.dataset.ref) { e.preventDefault(); pop.hidden = true; openCode(xr.dataset.ref); return; }
    const tr = e.target.closest("#tree a"); if (tr) { e.preventDefault(); openCode({ path: tr.dataset.path }); return; }
    const ln = e.target.closest("td.ln"); if (ln) { const n = +ln.textContent; openCode({ path: curFile, a: n, b: n }); return; }
    if (!e.target.closest("#pop")) pop.hidden = true; else if (e.target.closest("a[data-page]")) pop.hidden = true;
  });
  document.addEventListener("dblclick", (e) => {
    const id = e.target.closest("a.id"); if (!id) return;
    const d = defsOf(id.dataset.name)[0]; if (d) { $("#pop").hidden = true; openCode({ path: d[0], a: d[1], b: d[1] }); }
  });

  /* ---------- пошаговые разборы ---------- */
  function initSteps(box) {
    const steps = box.dataset.src.split("\n").filter((s) => s.trim()).map((s) => {
      const i = s.indexOf("|"); return i < 0 ? { ref: null, text: s.trim() } : { ref: s.slice(0, i).trim(), text: s.slice(i + 1).trim() };
    });
    let k = 0;
    box.innerHTML = `<div class="steps-head"><span class="t">▸ ${esc(box.dataset.title || "Пошагово")}</span><span class="steps-dots">${steps.map((_, i) => `<i data-i="${i}"></i>`).join("")}</span><button class="btn" data-a="prev">←</button><button class="btn primary" data-a="next">Дальше →</button></div><div class="step-body"></div>`;
    const body = $(".step-body", box);
    function show(i, open) {
      k = Math.max(0, Math.min(steps.length - 1, i)); const s = steps[k];
      body.innerHTML = `<span class="n">${k + 1}/${steps.length}</span>` + marked.parseInline(s.text) + (s.ref ? ` <a class="xref" data-ref="${esc(s.ref)}">${esc(refLabel(parseRef(s.ref)))}</a>` : "");
      postProcess(body);
      $$(".steps-dots i", box).forEach((d, j) => d.classList.toggle("on", j <= k));
      $('[data-a="prev"]', box).disabled = k === 0; $('[data-a="next"]', box).disabled = k === steps.length - 1;
      if (open && s.ref) {
        openCode(s.ref, { keepSteps: true });
        const sb = $("#stepbar"); sb.hidden = false;
        sb.innerHTML = `<span class="txt"><b>${k + 1}/${steps.length}.</b> ${marked.parseInline(s.text)}</span><button class="btn" id="sbPrev" ${k ? "" : "disabled"}>←</button><button class="btn primary" id="sbNext" ${k < steps.length - 1 ? "" : "disabled"}>→</button>`;
        $("#sbPrev").onclick = () => show(k - 1, true); $("#sbNext").onclick = () => show(k + 1, true);
      }
    }
    box.addEventListener("click", (e) => {
      const b = e.target.closest("[data-a]"); const d = e.target.closest(".steps-dots i");
      if (b) show(k + (b.dataset.a === "next" ? 1 : -1), true); else if (d) show(+d.dataset.i, true);
    });
    show(0, false);
  }

  /* ---------- запуск в ora7 ---------- */
  function initRun(box) {
    const kind = box.dataset.kind; const src = box.dataset.src.replace(/\n$/, "");
    const editable = kind !== "sh"; const name = box.dataset.name || "";
    const LBL = { xv6: "▶ шелл xv6 в QEMU (ora7)", sh: "▶ shell в ВМ ora7, ~/xv6-work", prog: `▶ своя программа user/${name}.c → xv6` };
    box.innerHTML = `<div class="run-head"><span class="lbl">${LBL[kind]}${box.dataset.title ? " · " + esc(box.dataset.title) : ""}</span><button class="btn" data-a="copy">Копировать</button><button class="btn primary" data-a="run" ${CAN_RUN ? "" : "disabled"}>Запустить</button></div>` +
      `<textarea spellcheck="false" ${editable ? "" : "readonly"}>${esc(src)}</textarea>` +
      (kind === "prog" ? `<div class="run-hint">Команды в шелле xv6: <input class="cmds" value="${esc(name)}" style="font:13px var(--mono);width:60%;border:1px solid var(--line);border-radius:6px;padding:3px 6px;background:var(--bg);color:var(--ink)"></div>` : "") +
      (CAN_RUN ? "" : `<div class="run-hint">Чтобы запускать прямо отсюда: <code>python serve.py</code> в папке конспекта (ВМ поднимется сама). ${kind === "xv6" ? "Вручную: <code>ssh ora7</code> → <code>cd ~/xv6-work &amp;&amp; make qemu</code> → ввести команды." : "Вручную: <code>ssh ora7</code> → <code>cd ~/xv6-work</code>."}</div>`) +
      `<pre class="run-out" hidden></pre>`;
    const ta = $("textarea", box), out = $(".run-out", box);
    ta.style.height = Math.min(320, 26 + 21 * ta.value.split("\n").length) + "px";
    box.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-a]"); if (!b) return;
      if (b.dataset.a === "copy") { navigator.clipboard && navigator.clipboard.writeText(ta.value); b.textContent = "Скопировано"; setTimeout(() => (b.textContent = "Копировать"), 1200); return; }
      b.disabled = true; out.hidden = false; out.textContent = "Выполняется… (первый запуск: старт ВМ ~1,5 мин и сборка xv6)";
      try {
        const r = await fetch("/api/run", { method: "POST", headers: { "Content-Type": "application/json", "X-Run-Token": RUN_TOKEN }, body: JSON.stringify(kind === "prog" ? { kind, name, code: ta.value, text: ($(".cmds", box) || {}).value || name } : { kind, text: ta.value }) });
        const j = await r.json(); out.textContent = (j.out || "") + (j.ok ? "" : "\n[ошибка] " + (j.error || r.status));
      } catch (err) { out.textContent = "Сервер не отвечает: " + err; }
      b.disabled = false;
    });
  }

  /* ---------- поиск ---------- */
  function search(q) {
    q = q.trim(); const box = $("#searchResults");
    if (q.length < 2) { box.hidden = true; return; }
    const ql = q.toLowerCase(); const res = [];
    D.pages.forEach((p) => {
      const txt = p.md.replace(/```[\s\S]*?```/g, " ").replace(/[#>*`_\[\]()|]/g, " ");
      const i = txt.toLowerCase().indexOf(ql); const inTitle = p.title.toLowerCase().includes(ql);
      if (i >= 0 || inTitle) {
        const s = i >= 0 ? txt.slice(Math.max(0, i - 50), i + 90).replace(/\s+/g, " ") : "";
        res.push({ score: inTitle ? 0 : 1, html: `<a class="sr-item" href="#p=${esc(p.id)}"><span class="k">стр</span>${esc(p.title)}<span class="snip">${esc(s).replace(new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "ig"), (m) => "<mark>" + m + "</mark>")}</span></a>` });
      }
    });
    Object.keys(D.defs).filter((n) => n.toLowerCase().startsWith(ql)).slice(0, 12).forEach((n) => {
      const d = D.defs[n][0]; res.push({ score: n.toLowerCase() === ql ? -1 : 2, html: `<a class="sr-item" data-ref="${esc(d[0])}#L${d[1]}"><span class="k">${d[2]}</span>${esc(n)} <span class="muted">${esc(d[0])}:${d[1]}</span></a>` });
    });
    Object.keys(D.src).filter((p) => p.toLowerCase().includes(ql)).slice(0, 6).forEach((p) => res.push({ score: 3, html: `<a class="sr-item" data-ref="${esc(p)}"><span class="k">файл</span>${esc(p)}</a>` }));
    res.sort((a, b) => a.score - b.score);
    box.innerHTML = res.slice(0, 30).map((r) => r.html).join("") || `<div class="sr-item muted">Ничего не найдено</div>`;
    box.hidden = false;
  }

  /* ---------- инициализация ---------- */
  function route() {
    const st = parseHash(); const pageChanged = st.p !== cur.p || !$("#article").innerHTML;
    cur = st;
    if (pageChanged) renderPage(st.p);
    if (st.a) {
      const el = document.getElementById(st.a);
      if (el) { el.scrollIntoView({ block: "center" }); el.classList.add("flash"); setTimeout(() => el.classList.remove("flash"), 2200); }
    }
    if (st.c) { const m = /^(\d+)(?:-(\d+))?$/.exec(st.l || ""); openCode({ path: st.c, a: m ? +m[1] : null, b: m ? +(m[2] || m[1]) : null }, { noHash: true }); }
  }
  function init() {
    renderNav(); renderTree();
    $("#article").innerHTML = ""; route();
    window.addEventListener("hashchange", route);
    $("#codeClose").onclick = closeCode;
    $("#codeToggle").onclick = () => ($("#drawer").hidden ? openCode({ path: curFile || "kernel/main.c" }) : closeCode());
    $("#treeToggle").onclick = () => ($("#tree").hidden = !$("#tree").hidden);
    $("#codeBack").onclick = () => { if (codeIdx > 0) openCode(codeHist[--codeIdx], { noHist: true }); };
    $("#codeFwd").onclick = () => { if (codeIdx < codeHist.length - 1) openCode(codeHist[++codeIdx], { noHist: true }); };
    $("#navToggle").onclick = () => document.body.classList.toggle("nav-open");
    $("#sidebar").addEventListener("click", (e) => { if (e.target.closest("a")) document.body.classList.remove("nav-open"); });
    $("#themeToggle").onclick = () => {
      const dark = getComputedStyle(document.documentElement).colorScheme === "dark";
      document.documentElement.dataset.theme = dark ? "light" : "dark"; store.set("os-theme", dark ? "light" : "dark");
      renderPage(cur.p); if (cur.c) route();
    };
    const s = $("#search");
    s.addEventListener("input", () => search(s.value));
    s.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { s.value = ""; search(""); s.blur(); }
      if (e.key === "Enter") { const a = $("#searchResults .sr-item"); if (a) a.click(); }
    });
    $("#searchResults").addEventListener("click", (e) => { if (e.target.closest(".sr-item")) { $("#searchResults").hidden = true; } });
    document.addEventListener("keydown", (e) => {
      if (e.key === "/" && document.activeElement.tagName !== "INPUT" && document.activeElement.tagName !== "TEXTAREA") { e.preventDefault(); s.focus(); }
      if (e.key === "Escape") { $("#pop").hidden = true; }
    });
    // изменение ширины панели кода
    const rz = $("#drawerResize"); let drag = false;
    rz.addEventListener("mousedown", (e) => { drag = true; e.preventDefault(); });
    window.addEventListener("mousemove", (e) => { if (!drag) return; const w = Math.max(360, Math.min(innerWidth - 420, innerWidth - e.clientX)); document.documentElement.style.setProperty("--drawer", w + "px"); });
    window.addEventListener("mouseup", () => { if (drag) { drag = false; store.set("os-drawer", getComputedStyle(document.documentElement).getPropertyValue("--drawer")); } });
    const dw = store.get("os-drawer", ""); if (dw) document.documentElement.style.setProperty("--drawer", dw);
  }
  if (!window.marked || !window.hljs) {
    document.getElementById("article").innerHTML = "<h1>Нужен интернет при первом открытии</h1><p>Библиотеки (marked, highlight.js, mermaid) грузятся с CDN.</p>";
  } else init();
})();
