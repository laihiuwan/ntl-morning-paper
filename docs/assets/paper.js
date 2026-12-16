(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];

  // ---- reading list: ids kept in this browser, shared by every issue ----
  const KEY = "ntl-morning-paper:saved";
  const load = () => { try { return new Set(JSON.parse(localStorage.getItem(KEY)) || []); } catch { return new Set(); } };
  let saved = load();
  const paintSaved = () => {
    $$("[data-save]").forEach(b => {
      const on = saved.has(b.dataset.save);
      b.setAttribute("aria-pressed", on);
      b.textContent = on ? "已收藏" : "收藏";
    });
    $$("[data-saved-count]").forEach(n => { n.textContent = saved.size || ""; });
  };
  document.addEventListener("click", e => {
    const b = e.target.closest("[data-save]");
    if (!b) return;
    saved = load();
    const id = b.dataset.save;
    saved.has(id) ? saved.delete(id) : saved.add(id);
    try { localStorage.setItem(KEY, JSON.stringify([...saved])); } catch { /* private mode: lasts for this page only */ }
    paintSaved();
  });
  window.addEventListener("storage", e => { if (e.key === KEY) { saved = load(); paintSaved(); } });

  // ---- light / dark: follows the system until the reader picks one ----
  const THEME = "ntl-morning-paper:theme", root = document.documentElement;
  const systemDark = matchMedia("(prefers-color-scheme: dark)"), themeBtn = $("[data-theme-toggle]");
  const paintTheme = () => {
    const to = (root.dataset.theme || (systemDark.matches ? "dark" : "light")) === "dark" ? "light" : "dark";
    const label = to === "dark" ? "深色模式" : "浅色模式";
    themeBtn.dataset.to = to;
    themeBtn.setAttribute("aria-label", "切换到" + label);
    themeBtn.title = "切换到" + label;
    $("span", themeBtn).textContent = label;
    themeBtn.hidden = false;
  };
  themeBtn.addEventListener("click", () => {
    root.dataset.theme = themeBtn.dataset.to;
    try { localStorage.setItem(THEME, root.dataset.theme); } catch { /* private mode: lasts for this page only */ }
    paintTheme();
  });
  systemDark.addEventListener("change", paintTheme);
  window.addEventListener("storage", e => {
    if (e.key === THEME && (e.newValue === "dark" || e.newValue === "light")) { root.dataset.theme = e.newValue; paintTheme(); }
  });
  paintTheme();

  // ---- tooltip for lights and raster cells ----
  let tip;
  const showTip = el => {
    if (!tip) { tip = document.createElement("div"); tip.className = "tip"; tip.append(document.createElement("b"), document.createElement("span")); document.body.append(tip); }
    tip.children[0].textContent = el.dataset.tip;
    tip.children[1].textContent = el.dataset.sub || "";
    tip.hidden = false;
    const r = el.getBoundingClientRect(), t = tip.getBoundingClientRect();
    tip.style.left = Math.max(8, Math.min(r.left + r.width / 2 - t.width / 2, innerWidth - t.width - 8)) + "px";
    tip.style.top = (r.top - t.height - 8 > 0 ? r.top - t.height - 8 : r.bottom + 8) + "px";
  };
  const hideTip = () => { if (tip) tip.hidden = true; };
  for (const [on, off] of [["pointerover", "pointerout"], ["focusin", "focusout"]]) {
    document.addEventListener(on, e => { const el = e.target.closest?.("[data-tip]"); if (el) showTip(el); });
    document.addEventListener(off, hideTip);
  }
  window.addEventListener("scroll", hideTip, { passive: true });

  paintSaved();
  $$(".rs-scroll").forEach(n => { n.scrollLeft = n.scrollWidth; }); // newest days first on small screens

  // ---- archive: one chart at a time ----
  const views = $(".views");
  if (views) {
    const pick = id => {
      $$("[data-view]", views).forEach(b => {
        b.setAttribute("aria-pressed", b.dataset.view === id);
        $("#" + b.dataset.view).hidden = b.dataset.view !== id;
      });
      $$(".rs-scroll").forEach(n => { n.scrollLeft = n.scrollWidth; });
    };
    views.hidden = false;
    views.addEventListener("click", e => { const b = e.target.closest("[data-view]"); if (b) pick(b.dataset.view); });
    pick("view-map");
  }

  // ---- archive search ----
  const q = $("#q");
  if (!q) return;
  const track = $("#track"), only = $("#only-saved"), list = $("#res-list"), LIMIT = 60;
  let papers = null, hits = [];

  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text) n.textContent = text; return n; };
  const card = p => {
    const a = el("article", "paper"), meta = el("div", "meta"), copy = el("div", "copy");
    meta.append(el("span", "journal", p.journal), el("span", "", p.online || "待刊"));
    if (p.title_only) meta.append(el("span", "badge", "仅据标题"));
    const issue = el("a", "", p.issue + " 期"); issue.href = `${p.issue}.html#p${p.n}`;
    const b = el("button", "save"); b.type = "button"; b.dataset.save = p.id;
    meta.append(issue, b);
    const h = el("h3"), link = el("a", "", p.title_zh || p.title);
    if (/^https?:\/\//.test(p.url)) link.href = p.url;
    link.target = "_blank"; link.rel = "noopener"; h.append(link);
    copy.append(h);
    if (p.title_zh) copy.append(el("p", "orig", p.title)); else h.lang = "en";
    copy.append(el("p", "authors", p.authors.join(", ")));
    if (p.takeaway) copy.append(el("p", "takeaway", p.takeaway));
    if (p.plain) { const d = el("div", "plain"); d.append(el("span", "plain-label", "白话"), el("p", "", p.plain)); copy.append(d); }
    a.append(meta, copy);
    return a;
  };

  const run = async () => {
    const words = q.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const active = words.length || track.value || only.checked;
    $("#results").hidden = !active;
    $("#issues").hidden = !!active;
    if (!active) return;
    if (!papers) {
      try { papers = await (await fetch("papers.json")).json(); }
      catch { $("#res-count").textContent = "论文索引没有加载成功，请刷新重试。"; return; }
      papers.forEach(p => { p.hay = [p.title, p.title_zh, p.journal, p.places.join(" "), p.authors.join(" "), p.takeaway, p.plain].join(" ").toLowerCase(); });
    }
    saved = load();
    const seen = new Set();
    hits = papers.filter(p => {
      if (seen.has(p.id) || (track.value && p.track !== track.value) || (only.checked && !saved.has(p.id))) return false;
      // "地点：成都" comes from the map and matches study areas only, so counts agree with the map.
      if (!words.every(w => w.startsWith("地点：") ? p.places.some(x => x.toLowerCase() === w.slice(3)) : p.hay.includes(w))) return false;
      return seen.add(p.id);
    });
    $("#res-count").textContent = hits.length
      ? `${hits.length} 篇` + (hits.length > LIMIT ? `，显示最近 ${LIMIT} 篇` : "")
      : only.checked && !saved.size ? "还没有收藏。在任意一期点“收藏”，论文会出现在这里。" : "没有匹配的论文，换个关键词试试。";
    $$("[data-export]").forEach(b => { b.hidden = !hits.length; });
    list.replaceChildren(...hits.slice(0, LIMIT).map(card));
    paintSaved();
  };

  const md = p => `- **${p.title}** (*${p.journal}*, ${p.online || "in press"}) ${p.url}`;
  const bib = p => {
    const year = (p.online || p.issue).slice(0, 4);
    const last = ((p.authors[0] || "anon").split(" ").pop().normalize("NFD").match(/[A-Za-z]+/g) || ["anon"]).join("");
    const word = (p.title.match(/[A-Za-z]{4,}/) || ["paper"])[0].toLowerCase();
    const f = [["title", `{${p.title}}`], ["author", p.authors.join(" and ")], ["journal", p.journal.replace(/&/g, "\\&")], ["year", year], ["doi", p.doi], ["url", p.url]];
    return `@article{${last}${year}${word},\n` + f.filter(x => x[1]).map(([k, v]) => `  ${k} = {${v}}`).join(",\n") + "\n}";
  };
  $$("[data-export]").forEach(b => b.addEventListener("click", async () => {
    const label = b.textContent;
    try { await navigator.clipboard.writeText(hits.map(b.dataset.export === "md" ? md : bib).join("\n")); b.textContent = `已复制 ${hits.length} 篇`; }
    catch { b.textContent = "复制失败"; }
    setTimeout(() => { b.textContent = label; }, 1600);
  }));

  let timer;
  q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 120); });
  q.form.addEventListener("submit", e => { e.preventDefault(); run(); });
  track.addEventListener("change", run);
  only.addEventListener("change", run);
  document.addEventListener("click", e => {
    const j = e.target.closest("[data-search]");
    if (j) { q.value = j.dataset.search; run(); q.form.scrollIntoView({ block: "start" }); }
  });
  const fromHash = () => { if (location.hash === "#saved") { only.checked = true; run(); } };
  window.addEventListener("hashchange", fromHash);
  fromHash();
})();
