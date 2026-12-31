import { api, artStyle, connect, esc, fmtBytes, fmtTime, statusText } from "./common.js";

// ---------------------------------------------------------------- icons
const svg = (d, extra = "") => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" ${extra}>${d}</svg>`;
const I = {
  home: svg('<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z"/>'),
  library: svg('<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>'),
  download: svg('<path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M5 21h14"/>'),
  plus: svg('<path d="M12 5v14M5 12h14"/>'),
  back: svg('<path d="M15 18l-6-6 6-6"/>'),
  more: svg('<circle cx="5" cy="12" r="1.4" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/><circle cx="19" cy="12" r="1.4" fill="currentColor"/>'),
  play: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z"/></svg>',
  pause: '<svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/></svg>',
  check: svg('<path d="M5 12.5l4.5 4.5L19 7.5"/>', 'stroke-width="3"'),
  restart: svg('<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>'),
  eye: svg('<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>'),
  eyeOff: svg('<path d="M3 3l18 18"/><path d="M10.6 5.1A10 10 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-3.1 3.9M6.6 6.6C3.8 8.4 2 12 2 12s3.5 7 10 7c1.7 0 3.2-.5 4.5-1.2"/>'),
  trash: svg('<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>'),
  search: svg('<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>'),
  rew: svg('<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><text x="12" y="15.5" font-size="7" text-anchor="middle" fill="currentColor" stroke="none" font-weight="800">10</text>'),
  fwd: svg('<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/><text x="12" y="15.5" font-size="7" text-anchor="middle" fill="currentColor" stroke="none" font-weight="800">30</text>'),
  vol: svg('<path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16.5 8.5a5 5 0 0 1 0 7"/>'),
  stop: '<svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>',
  prev: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M6 5h2v14H6zM20 5.5v13a1 1 0 0 1-1.5.86L9 12.86a1 1 0 0 1 0-1.72l9.5-6.5A1 1 0 0 1 20 5.5z"/></svg>',
  next: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M16 5h2v14h-2zM4 5.5v13a1 1 0 0 0 1.5.86l9.5-6.5a1 1 0 0 0 0-1.72L5.5 4.64A1 1 0 0 0 4 5.5z"/></svg>',
  clock: svg('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'),
  cc: svg('<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 10.5a2 2 0 1 0 0 3M17 10.5a2 2 0 1 0 0 3"/>'),
  gear: svg('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.9.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.9l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.9.3h.1a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.9-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.9v.1a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>', 'stroke-width="1.7"'),
};

// ---------------------------------------------------------------- state
const $ = (id) => document.getElementById(id);
let S = null;                 // latest server state
const details = {};           // "show:id" -> full details (summaries)
const seasonPick = {};        // show id -> season number
let libSeg = sessionStorage.getItem("libSeg") || "shows";
let lastToast = 0;
let sheetKind = null;
let seeking = false, volDrag = false;
const scrollMemo = {};
let lastRoute = null;

// ---------------------------------------------------------------- helpers
const cat = () => S?.catalog || { shows: [], movies: [], continue: [], recent: [] };
const findShow = (id) => cat().shows.find((s) => s.id === id);
const findMovie = (id) => cat().movies.find((m) => m.id === id);
const pct = (a, b) => (b ? Math.max(0, Math.min(100, (a / b) * 100)) : 0);

function left(pos, dur) {
  const s = Math.max(0, (dur || 0) - (pos || 0));
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return h ? `${h}h ${m}m left` : `${Math.max(1, m)}m left`;
}
const fmtDate = (d) => (d ? new Date(d + "T00:00").toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" }) : "");

function art(cls, src, key, label, extra = "") {
  return `<div class="art ${cls}" style="${artStyle(key || label || "x")}">
    <div class="ph">${esc(label || "")}</div>
    ${src ? `<img src="${esc(src)}" alt="" loading="lazy" onerror="this.remove()">` : ""}${extra}</div>`;
}
const progBar = (p) => (p > 0 ? `<div class="prog"><i style="width:${p}%"></i></div>` : "");

async function run(fn) {
  try { return await fn(); } catch (e) { toast(e.message); }
}
function toast(text, playId = null) {
  const t = $("toast");
  t.innerHTML = playId ? `<span style="flex:1">${esc(text)}</span><button class="toast-play" data-play="${esc(playId)}">Play on TV</button>`
    : esc(text);
  t.classList.toggle("action", !!playId);
  t.classList.remove("hidden");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.add("hidden"), playId ? 12000 : 2600);
}
const player = (action, value, extra = {}) => run(() => api(`/api/player/${action}`, { value, ...extra }));

function play(fid, fromStart = false) {
  const [hash, index] = splitId(fid);
  return run(async () => {
    await api("/api/play", { hash, index, from_start: fromStart });
    toast("Playing on TV");
  });
}
function splitId(fid) {
  const i = fid.lastIndexOf(":");
  return [fid.slice(0, i), +fid.slice(i + 1)];
}

// ---------------------------------------------------------------- router
function route() {
  const h = location.hash.replace(/^#\/?/, "");
  const [name, ...rest] = h.split("/");
  return { name: name || "home", id: rest.length ? decodeURIComponent(rest.join("/")) : null, key: h || "home" };
}
window.addEventListener("hashchange", () => {
  if (lastRoute) scrollMemo[lastRoute] = window.scrollY;
  closeSheet();
  render(true);
  const r = route();
  window.scrollTo(0, scrollMemo[r.key] || 0);
});
window.addEventListener("scroll", () => {
  $("appbar").classList.toggle("scrolled", window.scrollY > 180);
}, { passive: true });

// ---------------------------------------------------------------- chrome
function renderChrome(r) {
  const detail = ["show", "movie", "title", "sources", "settings"].includes(r.name);
  const bar = $("appbar");
  $("gear").classList.toggle("hidden", detail);
  $("gear").classList.toggle("has-news", !!S?.update?.available);
  bar.classList.toggle("over", detail);
  $("back").classList.toggle("hidden", !detail);
  let title = "";
  if (r.name === "home") title = `<span class="brand">Couch<span>Cast</span></span>`;
  else if (r.name === "library") title = "Library";
  else if (r.name === "downloads") title = "Downloads";
  else if (r.name === "search") title = "Search";
  else if (r.name === "sources") title = "Search sources";
  else if (r.name === "settings") title = "Settings";
  else if (r.name === "title") title = `<span class="over-title">${esc(titleCache[r.id]?.title || "")}</span>`;
  else if (detail) {
    const it = r.name === "show" ? findShow(r.id) : findMovie(r.id);
    title = `<span class="over-title">${esc(it?.title || "")}</span>`;
  }
  if ($("title").innerHTML !== title) $("title").innerHTML = title;

  const active = r.name === "title" || r.name === "sources" ? "search" : r.name === "settings" ? "" : detail ? "library" : r.name;
  const dl = (S?.items || []).filter((i) => i.progress < 1 && !i.missing).length;
  $("tabs").querySelectorAll("a").forEach((a) => {
    a.classList.toggle("on", a.dataset.tab === active);
    if (a.dataset.tab === "downloads") {
      const c = a.querySelector(".count");
      if (dl && !c) a.insertAdjacentHTML("beforeend", `<span class="count">${dl}</span>`);
      else if (dl) c.textContent = dl;
      else if (c) c.remove();
    }
  });

  renderHealth();
}

// What's wrong, in plain words, with a button when CouchCast can fix it.
let fixing = null;
function renderHealth() {
  const el = $("error");
  const list = S?.health || [];
  const html = list.map((p) => `<div class="problem ${p.level}">
      <div class="meta"><b>${esc(p.title)}</b><span>${esc(p.detail)}</span></div>
      ${p.fix ? `<button class="btn small" data-fix-health="${esc(p.id)}" ${fixing === p.id ? "disabled" : ""}>${fixing === p.id ? "Fixing…" : esc(p.fix)}</button>` : ""}
    </div>`).join("");
  if (el._html !== html) { el.innerHTML = html; el._html = html; }
  el.classList.toggle("hidden", !list.length);
  el.classList.toggle("warn-only", list.length > 0 && list.every((p) => p.level === "warn"));
}

function setView(html) {
  const v = $("view");
  if (v._html === html) return;
  const rails = {};
  v.querySelectorAll("[data-rail]").forEach((el) => (rails[el.dataset.rail] = el.scrollLeft));
  v.innerHTML = html;
  v._html = html;
  v.querySelectorAll("[data-rail]").forEach((el) => { if (rails[el.dataset.rail]) el.scrollLeft = rails[el.dataset.rail]; });
}

// ---------------------------------------------------------------- views
function posterCard(it) {
  let tag = "";
  if (it.kind === "show") {
    if (it.unwatched === 0 && it.episodes.length) tag = `<span class="tag done">${I.check}</span>`;
    else if (it.unwatched) tag = `<span class="tag">${it.unwatched}</span>`;
    if (it.downloading) tag += `<span class="tag dl">↓ ${it.downloading}</span>`;
  } else {
    if (it.watched) tag = `<span class="tag done">${I.check}</span>`;
    if (it.progress < 1) tag += `<span class="tag dl">↓ ${Math.floor(it.progress * 100)}%</span>`;
  }
  const p = it.kind === "movie" && !it.watched ? pct(it.position, it.duration) : 0;
  const sub = it.kind === "show"
    ? `${it.seasons.length > 1 ? `${it.seasons.length} seasons` : `${it.episodes.length} episode${it.episodes.length === 1 ? "" : "s"}`}`
    : it.year || "";
  return `<a class="card-p" href="#/${it.kind}/${encodeURIComponent(it.id)}">
    ${art("poster", it.poster, it.id, it.title, tag + progBar(p))}
    <div class="t">${esc(it.title)}</div><div class="s">${esc(sub)}</div></a>`;
}

function continueCard(c) {
  if (c.kind === "show") {
    const s = findShow(c.id);
    const n = s?.next;
    if (!n) return "";
    const resuming = n.position > 15;
    const sub = resuming ? `${n.code} · ${left(n.position, n.duration)}` : `Up next · ${n.code}`;
    const attrs = n.ready ? `data-play="${n.id}"` : `data-go="#/show/${encodeURIComponent(s.id)}"`;
    return `<button class="card-cw" ${attrs} style="text-align:left">
      ${art("wide", n.still || s.poster, s.id, `${s.title}`, `<span class="playglyph">${n.ready ? I.play.replace("<svg", '<svg width="18" height="18"') : "↓"}</span>${progBar(resuming ? pct(n.position, n.duration) : 0)}`)}
      <div class="meta"><div class="t">${esc(s.title)}</div><div class="s">${esc(sub)}${n.ready ? "" : " · downloading"}</div></div></button>`;
  }
  const m = findMovie(c.id);
  if (!m) return "";
  return `<button class="card-cw" ${m.ready ? `data-play="${m.id}"` : ""} style="text-align:left">
    ${art("wide", m.backdrop || m.poster, m.id, m.title, `<span class="playglyph">${I.play.replace("<svg", '<svg width="18" height="18"')}</span>${progBar(pct(m.position, m.duration))}`)}
    <div class="meta"><div class="t">${esc(m.title)}</div><div class="s">${left(m.position, m.duration)}</div></div></button>`;
}

function homeView() {
  const c = cat();
  const active = (S.items || []).filter((i) => i.progress < 1 && !i.missing);
  const np = S.player.playing ? `<section class="section np-card"><div class="section-head"><h2>Now playing on TV</h2></div>${remoteHTML("h")}</section>` : "";
  if (!c.shows.length && !c.movies.length && !active.length) {
    return `<div class="empty-state"><div class="big">Nothing to watch yet</div>
      Search for something, or add a magnet link.<br>
      <a class="btn primary" href="#/search" style="display:inline-block;text-decoration:none">Search</a></div>`;
  }
  let html = np;
  const cw = c.continue.map(continueCard).filter(Boolean);
  if (cw.length) html += section("Continue Watching", `<div class="rail" data-rail="cw">${cw.join("")}</div>`);
  if (active.length) {
    html += section("Downloading", `<div class="list">${active.slice(0, 3).map(dlRow).join("")}</div>`, active.length > 3 ? `<a href="#/downloads">See all</a>` : "");
  }
  const recent = c.recent.map((r) => (r.kind === "show" ? findShow(r.id) : findMovie(r.id))).filter(Boolean);
  html += followingSection();
  if (recent.length) html += section("Recently Added", `<div class="rail" data-rail="recent">${recent.map(posterCard).join("")}</div>`);
  if (c.shows.length) html += section("TV Shows", `<div class="rail" data-rail="shows">${c.shows.map(posterCard).join("")}</div>`, `<a href="#/library" data-seg-link="shows">See all</a>`);
  if (c.movies.length) html += section("Movies", `<div class="rail" data-rail="movies">${c.movies.map(posterCard).join("")}</div>`, `<a href="#/library" data-seg-link="movies">See all</a>`);
  return html;
}
const section = (title, body, link = "") =>
  `<section class="section"><div class="section-head"><h2>${esc(title)}</h2>${link}</div>${body}</section>`;

function libraryView() {
  const c = cat();
  const items = libSeg === "shows" ? c.shows : c.movies;
  return `<div class="seg"><button class="${libSeg === "shows" ? "on" : ""}" data-seg="shows">TV Shows · ${c.shows.length}</button>
    <button class="${libSeg === "movies" ? "on" : ""}" data-seg="movies">Movies · ${c.movies.length}</button></div>
    ${items.length ? `<div class="grid">${items.map(posterCard).join("")}</div>`
      : `<div class="empty-state">No ${libSeg === "shows" ? "shows" : "movies"} yet.</div>`}`;
}

function heroBlock(it, facts) {
  const bg = it.backdrop || it.poster;
  const blur = !it.backdrop || it.kind === "show"; // TVmaze only has portrait art
  return `<div class="hero">
    ${bg ? `<div class="bg ${blur ? "blur" : ""}" style="background-image:url('${esc(bg)}')"></div>` : `<div class="bg" style="${artStyle(it.id)}"></div>`}
    <div class="inner">${art("poster", it.poster, it.id, it.title)}
      <div><h1>${esc(it.title)}</h1><div class="facts">${facts.filter(Boolean).map((f) => `<span>${f}</span>`).join("")}</div></div>
    </div></div>`;
}

function showView(id) {
  const s = findShow(id);
  if (!s) return `<div class="empty-state" style="padding-top:120px"><div class="big">Not in your library</div><a class="link" href="#/library">Back to library</a></div>`;
  ensureDetails("show", id, s.episodes.length);
  const d = details[`show:${id}`];
  const n = s.next;
  let btn;
  if (!n) btn = `<button class="btn-play" data-play="${s.episodes[0].id}" data-from-start>${I.restart.replace("<svg", '<svg width="20" height="20"')} Watch again</button>`;
  else if (!n.ready) btn = `<button class="btn-play" disabled>Downloading ${n.code}…</button>`;
  else if (n.position > 15) btn = `<button class="btn-play" data-play="${n.id}">${I.play.replace("<svg", '<svg width="20" height="20"')} Resume ${n.code} <small>· ${left(n.position, n.duration)}</small></button>`;
  else btn = `<button class="btn-play" data-play="${n.id}">${I.play.replace("<svg", '<svg width="20" height="20"')} ${s.last_played ? "Play" : "Start"} ${n.code}</button>`;

  const season = seasonPick[id] ?? n?.season ?? s.seasons[0];
  const eps = s.episodes.filter((e) => e.season === season);
  const watchedN = eps.filter((e) => e.watched).length;
  const facts = [
    s.year,
    s.seasons.length > 1 ? `${s.seasons.length} seasons` : `${s.episodes.length} episode${s.episodes.length === 1 ? "" : "s"}`,
    s.rating ? `<span class="star">★</span> ${s.rating}` : "",
    s.genres.slice(0, 2).join(", "),
    s.disk ? fmtBytes(s.disk) : "",
  ];
  return `${heroBlock(s, facts)}
    <div class="actions">${btn}<button class="btn-ghost" data-show-menu="${esc(id)}" aria-label="More">${I.more}</button></div>
    ${n && n.title && n.ready ? `<div class="next-note">${n.position > 15 ? "Continue" : "Next"}: ${esc(n.title)}</div>` : ""}
    ${followBlock(s)}
    ${d?.summary ? `<div class="summary clamp" data-toggle-clamp>${esc(d.summary)}</div>` : ""}
    ${s.seasons.length > 1 ? `<div class="seasons">${s.seasons.map((x) => `<button class="chip ${x === season ? "on" : ""}" data-season="${x}" data-show="${esc(id)}">Season ${x}</button>`).join("")}</div>` : `<div style="height:14px"></div>`}
    <div class="season-tools"><span>${s.seasons.length > 1 ? `Season ${season} · ` : ""}${eps.length} episode${eps.length === 1 ? "" : "s"} · ${watchedN} watched</span>
      <button class="link" data-mark-season="${esc(id)}" data-watched="${watchedN === eps.length ? "0" : "1"}">${watchedN === eps.length ? "Mark unwatched" : "Mark all watched"}</button></div>
    ${eps.map(epRow).join("")}`;
}

// Following: new episodes of this show download by themselves.
const followInfo = (id) => (S.following || []).find((f) => f.id === id);
function followStatus(f) {
  if (!f.matched) return "CouchCast couldn't find this show's episode list. Use “Fix match” in the ⋯ menu.";
  if (f.getting.length) return `${f.getting.join(", ")} downloading`;
  if (f.status) return f.status;
  if (f.next) return `Next: ${f.next.code}${f.next.airdate ? ` · ${fmtDate(f.next.airdate)}` : ""}`;
  return "Up to date. No new episodes announced.";
}
function followBlock(s) {
  const f = s.followed && followInfo(s.id);
  return `<div class="follow ${f ? "on" : ""}">
      <div class="meta"><b>${f ? "Following" : "Follow this show"}</b>
        <span>${f ? esc(followStatus(f)) : "New episodes download by themselves when they air."}</span></div>
      <button class="btn small ${f ? "" : "primary"}" data-follow="${esc(s.id)}" data-on="${f ? 0 : 1}">${f ? "Unfollow" : "Follow"}</button>
    </div>`;
}
function followingSection() {
  const list = S.following || [];
  if (!list.length) return "";
  return section("Following", `<div class="list">${list.map((f) => `
    <a class="row" ${f.in_library ? `href="#/show/${encodeURIComponent(f.id)}"` : ""} style="color:inherit;text-decoration:none">
      <div class="meta"><div class="t">${esc(f.title)}</div><div class="s">${esc(followStatus(f))}</div></div>
      ${f.in_library ? "" : `<button class="btn small" data-follow="${esc(f.id)}" data-on="0">Unfollow</button>`}</a>`).join("")}</div>`);
}

function epRow(e) {
  const p = e.watched ? 0 : pct(e.position, e.duration);
  let state = "";
  if (e.progress < 1) state = e.ready ? `<div class="state ready">Ready · ${Math.floor(e.progress * 100)}% downloaded</div>`
    : `<div class="state dl">Downloading ${Math.floor(e.progress * 100)}%</div>`;
  const facts = [e.code, e.runtime ? `${e.runtime}m` : "", e.position > 15 && !e.watched ? left(e.position, e.duration) : fmtDate(e.airdate)].filter(Boolean).join(" · ");
  return `<button class="ep ${e.watched ? "watched" : ""}" data-ep="${e.id}">
    ${art("wide", e.still, e.id, e.code, (e.watched ? `<span class="check">${I.check}</span>` : "") + progBar(p))}
    <div class="meta"><div class="t">${e.episode}. ${esc(e.title)}</div><div class="s">${esc(facts)}</div>${state}</div></button>`;
}

function movieView(id) {
  const m = findMovie(id);
  if (!m) return `<div class="empty-state" style="padding-top:120px"><div class="big">Not in your library</div><a class="link" href="#/library">Back to library</a></div>`;
  ensureDetails("movie", id, 1);
  const d = details[`movie:${id}`];
  const resuming = m.position > 15 && !m.watched;
  const btn = !m.ready ? `<button class="btn-play" disabled>Downloading ${Math.floor(m.progress * 100)}%…</button>`
    : `<button class="btn-play" data-play="${m.id}">${I.play.replace("<svg", '<svg width="20" height="20"')} ${resuming ? `Resume <small>· ${left(m.position, m.duration)}</small>` : m.watched ? "Watch again" : "Play"}</button>`;
  const facts = [m.year, m.rating ? `<span class="star">★</span> ${Number(m.rating).toFixed(1)}` : "", fmtBytes(m.size),
    m.watched ? `<span style="color:var(--good)">Watched</span>` : ""];
  return `${heroBlock(m, facts)}
    <div class="actions">${btn}<button class="btn-ghost" data-movie-menu="${esc(id)}" aria-label="More">${I.more}</button></div>
    ${d?.summary ? `<div class="summary clamp" data-toggle-clamp>${esc(d.summary)}</div>` : ""}
    ${m.progress < 1 ? `<div class="list" style="margin-top:16px">${(S.items || []).filter((i) => i.hash === m.hash).map(dlRow).join("")}</div>` : ""}`;
}

function dlRow(i) {
  const f = i.files.find((x) => x.index === i.default_file) || i.files[0];
  const ready = f && f.ready;
  let sub = esc(statusText(i));
  if (i.progress < 1 && ready) sub = `<span class="badge good">READY</span> ` + sub;
  const bar = i.progress < 1 ? `<div class="bar"><i class="buf" style="width:${f ? pct(f.buffered, f.size) : 0}%"></i><i style="width:${i.progress * 100}%"></i></div>` : "";
  return `<div class="row"><div class="meta"><div class="t">${esc(i.name)}${i.autoplay ? ' <span class="badge">AUTOPLAY</span>' : ""}</div>
    <div class="s">${sub}</div>${bar}</div>
    ${ready ? `<button class="play-btn" data-play="${i.hash}:${f.index}" aria-label="Play on TV">${I.play.replace("<svg", '<svg width="18" height="18"')}</button>` : ""}
    <button class="round" data-dl-menu="${i.hash}" aria-label="Options">${I.more}</button></div>`;
}

const LOW_SPACE = 10e9;
function storageBlock() {
  const st = S.storage;
  if (!st) return "";
  const pc = (n) => `${Math.max(0, Math.min(100, (n / st.total) * 100)).toFixed(1)}%`;
  const low = st.free < LOW_SPACE;
  return `<div class="storage ${low ? "low" : ""}">
    <div class="storage-head"><b>${fmtBytes(st.free)} free</b><span>of ${fmtBytes(st.total)}</span></div>
    <div class="storage-bar"><i class="cc" style="width:${pc(st.couchcast)}"></i><i class="other" style="width:${pc(st.used - st.couchcast)}"></i></div>
    <div class="storage-key"><span><i class="cc"></i>CouchCast ${fmtBytes(st.couchcast)}</span><span><i class="other"></i>Other ${fmtBytes(Math.max(0, st.used - st.couchcast))}</span></div>
    ${low ? `<div class="storage-warn">Running low on space. Delete things you've watched to make room.</div>` : ""}
  </div>`;
}

function downloadsView() {
  const items = S.items || [];
  const active = items.filter((i) => i.progress < 1 && !i.missing);
  const done = items.filter((i) => i.progress >= 1 || i.missing);
  return `${storageBlock()}<div style="padding:8px 16px 0"><button class="btn primary" style="width:100%;padding:13px" data-open-add>${"Add a magnet link"}</button></div>
    ${active.length ? section("Downloading", `<div class="list">${active.map(dlRow).join("")}</div>`) : ""}
    ${done.length ? section("Finished", `<div class="list">${done.map(dlRow).join("")}</div>`) : ""}
    ${!items.length ? `<div class="empty-state">No downloads.</div>` : ""}
    <div class="pad muted" style="font-size:12px;margin-top:18px">Saving to ${esc(S.download_dir)}.
      To free up space, delete an episode from its menu, or a whole show or movie from its ⋯ button.</div>`;
}

// ---------------------------------------------------------------- details (long text)
const fetching = new Set();
function ensureDetails(kind, id, count) {
  const k = `${kind}:${id}`;
  const d = details[k];
  if ((d && d._count === count && d._matched === (kind === "show" ? findShow(id) : findMovie(id))?.matched) || fetching.has(k)) return;
  fetching.add(k);
  api(`/api/library/${kind}/${encodeURIComponent(id)}`).then((x) => {
    x._count = count;
    x._matched = x.matched;
    details[k] = x;
    render(true);
  }).catch(() => {}).finally(() => fetching.delete(k));
}

// ---------------------------------------------------------------- sheets
function openSheet(html, kind) {
  sheetKind = kind;
  const sh = $("sheet");
  sh.innerHTML = `<div class="grab"></div>${html}`;
  sh.classList.remove("hidden");
  $("scrim").classList.remove("hidden");
  requestAnimationFrame(() => { sh.classList.add("open"); $("scrim").classList.add("open"); });
}
function closeSheet() {
  if (!sheetKind) return;
  sheetKind = null;
  const sh = $("sheet");
  sh.classList.remove("open");
  $("scrim").classList.remove("open");
  setTimeout(() => { if (!sheetKind) { sh.classList.add("hidden"); $("scrim").classList.add("hidden"); } }, 250);
}
$("scrim").onclick = closeSheet;

const opt = (attrs, icon, label, cls = "") => `<button class="opt ${cls}" ${attrs}>${icon}${esc(label)}</button>`;

function episodeSheet(fid) {
  const s = cat().shows.find((x) => x.episodes.some((e) => e.id === fid));
  const e = s?.episodes.find((x) => x.id === fid);
  if (!e) return;
  const sum = details[`show:${s.id}`]?.episodes?.find((x) => x.id === fid)?.summary;
  const resuming = e.position > 15 && !e.watched;
  openSheet(`
    <div class="ep-hero">${art("wide", e.still, e.id, e.code, progBar(e.watched ? 0 : pct(e.position, e.duration)))}</div>
    <h3>${e.episode}. ${esc(e.title)}</h3>
    <div class="ep-facts">${[s.title, e.code, e.runtime ? `${e.runtime} min` : "", fmtDate(e.airdate)].filter(Boolean).map(esc).join(" · ")}</div>
    ${e.ready ? opt(`data-play="${e.id}"`, I.play, resuming ? `Resume from ${fmtTime(e.position)}` : "Play") : opt("disabled", I.download, `Downloading… ${Math.floor(e.progress * 100)}%`)}
    ${e.ready && resuming ? opt(`data-play="${e.id}" data-from-start`, I.restart, "Play from the beginning") : ""}
    ${opt(`data-mark="${e.id}" data-watched="${e.watched ? 0 : 1}"`, e.watched ? I.eyeOff : I.eye, e.watched ? "Mark as unwatched" : "Mark as watched")}
    ${opt(`data-del-file="${e.id}" data-name="${esc(`${s.title} ${e.code}`)}" data-size="${Math.round(e.size * e.progress)}"`, I.trash, `Delete episode${e.progress > 0 ? ` · frees ${fmtBytes(e.size * e.progress)}` : ""}`, "danger")}
    ${sum ? `<div class="ep-sum" style="padding-top:10px">${esc(sum)}</div>` : ""}
  `, "episode");
}

function showMenu(id) {
  const s = findShow(id);
  if (!s) return;
  openSheet(`<h3>${esc(s.title)}</h3>
    ${opt(`data-mark-all="${esc(id)}" data-watched="1"`, I.eye, "Mark show as watched")}
    ${opt(`data-mark-all="${esc(id)}" data-watched="0"`, I.eyeOff, "Mark show as unwatched")}
    ${S.metadata_enabled ? opt(`data-fix="${esc(s.meta_key)}" data-fix-name="${esc(s.parsed_title)}"`, I.search, s.matched ? "Wrong show? Fix match" : "Find artwork…") : ""}
    ${opt(`data-delete="${s.hashes.join(",")}" data-name="${esc(s.title)}"`, I.trash, "Delete show and files", "danger")}`, "menu");
}

function movieMenu(id) {
  const m = findMovie(id);
  if (!m) return;
  openSheet(`<h3>${esc(m.title)}</h3>
    ${m.ready && m.position > 15 ? opt(`data-play="${m.id}" data-from-start`, I.restart, "Play from the beginning") : ""}
    ${opt(`data-mark="${m.id}" data-watched="${m.watched ? 0 : 1}"`, m.watched ? I.eyeOff : I.eye, m.watched ? "Mark as unwatched" : "Mark as watched")}
    ${S.metadata_enabled ? opt(`data-fix="${esc(m.meta_key)}" data-fix-name="${esc(m.parsed_title)}"`, I.search, m.matched ? "Wrong movie? Fix match" : "Find artwork…") : ""}
    ${opt(`data-del-file="${m.id}" data-name="${esc(m.title)}" data-size="${Math.round(m.size * m.progress)}"`, I.trash, `Delete movie${m.progress > 0 ? ` · frees ${fmtBytes(m.size * m.progress)}` : ""}`, "danger")}`, "menu");
}

function dlMenu(hash) {
  const i = (S.items || []).find((x) => x.hash === hash);
  if (!i) return;
  const f = i.files.find((x) => x.index === i.default_file);
  openSheet(`<h3>${esc(i.name)}</h3>
    ${f && f.ready ? opt(`data-play="${hash}:${f.index}"`, I.play, "Play") : ""}
    ${opt(`data-remove-keep="${hash}"`, I.eyeOff, "Remove from CouchCast (keep files)")}
    ${opt(`data-delete="${hash}" data-name="${esc(i.name)}"`, I.trash, "Delete download and files", "danger")}`, "menu");
}

function addSheet() {
  openSheet(`<h3>Add a magnet link</h3>
    <form class="field" id="add-form" autocomplete="off">
      <input id="add-input" placeholder="magnet:?xt=… or a .torrent link" enterkeyhint="go">
      <button class="btn primary" id="add-btn">Add</button>
    </form>
    <label class="toggle"><input type="checkbox" id="autoplay" ${autoplayPref() ? "checked" : ""}> Tell me when it's ready to watch</label>
    <div class="pad muted" style="font-size:13px;margin-top:14px">Looking for something to watch? <a class="link" href="#/search">Search</a></div>`, "add");
  const input = $("add-input");
  setTimeout(() => input.focus(), 260);
  $("autoplay").onchange = (e) => { try { localStorage.setItem("autoplay", e.target.checked ? "1" : "0"); } catch {} };
  $("add-form").onsubmit = async (e) => {
    e.preventDefault();
    const v = input.value.trim();
    if (!v) return;
    if (!(v.startsWith("magnet:") || /^https?:\/\//.test(v))) {
      closeSheet();
      location.hash = `#/search/${encodeURIComponent(v)}`;
      return;
    }
    $("add-btn").disabled = true;
    const ok = await run(async () => { await api("/api/add", { source: v, autoplay: $("autoplay").checked }); return true; });
    if (ok) {
      toast($("autoplay").checked ? "Added. You'll get a Play button when it's ready" : "Added");
      closeSheet();
    } else if ($("add-btn")) $("add-btn").disabled = false;
  };
}
function autoplayPref() {
  try { return localStorage.getItem("autoplay") !== "0"; } catch { return true; }
}

// ---------------------------------------------------------------- search
const searchCache = Object.create(null);   // query -> response
const titleCache = {};    // title id -> ranked title
const showAll = new Set();

// ---------------------------------------------------------------- settings
const settingRow = (title, sub, extra = "") =>
  `<div class="row"><div class="meta"><div class="t">${title}</div><div class="s">${sub}</div></div>${extra}</div>`;

function updateSection() {
  const u = S.update || {};
  let sub, btn = "";
  if (u.updating) sub = `Updating to ${esc(u.latest)}… CouchCast will be back in about a minute.`;
  else if (u.available) {
    sub = `Version ${esc(u.latest)} is ready. You have ${esc(u.current)}.` +
      (u.auto && u.can_apply ? " It installs by itself once nothing has played for 20 minutes." : "");
    if (u.can_apply) btn = `<button class="btn primary small" data-update>Update now</button>`;
    else sub += " This copy wasn't set up by the installer, so update it the way you installed it.";
  } else sub = `You have the latest version (${esc(u.current)}).`;
  if (u.rolled_back && !u.updating) sub += `<br><span style="color:var(--warn)">Version ${esc(u.rolled_back)} didn't start, so CouchCast went back to this one.</span>`;
  return section("CouchCast", `<div class="list">
    ${settingRow(u.available ? "Update available" : "Up to date", sub, btn)}
    ${settingRow("Automatic updates", u.auto ? "On. If a new version doesn't start, the previous one is put back." : "Off (set in config.toml).",
      u.available || u.updating ? "" : `<button class="btn small" data-update-check>Check now</button>`)}
  </div>`);
}

// Audio and subtitle preferences: saved on the PC, used by every phone.
let prefsData = null, prefsLoading = false;
function loadPrefs() {
  if (prefsLoading) return;
  prefsLoading = true;
  api("/api/prefs").then((r) => (prefsData = r)).catch((e) => (prefsData = { error: e.message }))
    .finally(() => { prefsLoading = false; render(true); });
}
function playbackSection() {
  const d = prefsData;
  if (!d) { loadPrefs(); return section("Audio and subtitles", `<div class="pad muted">Loading…</div>`); }
  if (d.error) return section("Audio and subtitles", `<div class="pad muted">${esc(d.error)}</div>`);
  const select = (key, options) => `<select class="pref" data-pref="${key}">${Object.entries(options).map(([v, label]) =>
    `<option value="${esc(v)}" ${d.prefs[key] === v ? "selected" : ""}>${esc(label)}</option>`).join("")}</select>`;
  const sizes = Object.fromEntries(d.sub_sizes.map((s) => [s, s[0].toUpperCase() + s.slice(1)]));
  return section("Audio and subtitles", `<div class="list">
    ${settingRow("Spoken language", "Picked when a video has more than one", select("audio", d.languages))}
    ${settingRow("Subtitle language", "", select("subs", d.languages))}
    ${settingRow("Show subtitles", "", select("sub_mode", d.sub_modes))}
    ${settingRow("Subtitle size", "", select("sub_size", sizes))}
  </div>`);
}

function settingsView() {
  let html = `<div style="height:70px"></div>`;
  html += updateSection();
  html += playbackSection();
  html += section("Search", `<div class="list">${settingRow("Search sources",
    esc((S.search_sources || []).join(", ") || "None yet"), `<a class="btn small" href="#/sources" style="text-decoration:none">Manage</a>`)}</div>`);
  html += section("This PC", `<div class="list">
    ${settingRow("Videos are saved to", esc(S.download_dir))}
    ${settingRow("Phone address", esc(S.lan_url))}
    ${settingRow("Restart CouchCast", "If something seems stuck. Downloads carry on.", `<button class="btn small" data-restart>Restart</button>`)}
    ${settingRow("What CouchCast has been doing", "Its log, for when something needs explaining.", `<button class="btn small" data-show-log>Show</button>`)}</div>`);
  return html;
}

async function logSheet() {
  const r = await run(() => api("/api/log?lines=120"));
  if (!r) return;
  openSheet(`<h3>CouchCast's log</h3>
    <pre class="log">${r.lines.length ? esc(r.lines.join("\n")) : "Nothing logged yet."}</pre>
    <div class="pad muted" style="font-size:12px;margin-top:8px">${esc(r.path || "")}</div>`, "log");
  const pre = $("sheet").querySelector(".log");
  pre.scrollTop = pre.scrollHeight;
}

// Jackett's sites, managed from the phone.
let jackettData = null, jackettLoading = false, jackettFound = null, jackettQuery = "";
function loadJackett() {
  if (jackettLoading) return;
  jackettLoading = true;
  api("/api/jackett").then((r) => (jackettData = r)).catch((e) => (jackettData = { ok: false, reason: e.message, sites: [] }))
    .finally(() => { jackettLoading = false; render(true); });
}
let jkLanguage = "", jkCategory = "", jkLimit = 20, jkTesting = false;
function jackettSites() {
  const d = jackettData;
  if (!d) { loadJackett(); return `<div class="muted">Checking Jackett…</div>`; }
  if (!d.ok) return `<div>${esc(d.reason)} <button class="btn small" data-jk-refresh>Retry</button></div>`;
  const row = (s, action) => `<div class="row"><div class="meta"><div class="t">${esc(s.name)}</div>
    <div class="s">${esc([s.language, s.type !== "public" ? "Account required" : "", s.description].filter(Boolean).join(" · "))}</div>
    ${s.error ? '<div class="s" style="color:var(--warn)">Unavailable at last check</div>' :
      s.tested ? '<div class="s" style="color:var(--good)">Working</div>' : ""}</div>${action}</div>`;
  const enabled = d.sites.filter(s => s.enabled);
  const failed = enabled.filter(s => s.error).length;
  const option = (k, label, value) => `<option value="${esc(k)}" ${value === k ? "selected" : ""}>${esc(label)}</option>`;
  const langs = [...new Set((jackettFound || []).map(s => s.language.split("-")[0]).filter(Boolean))].sort();
  const names = typeof Intl.DisplayNames === "function" ? new Intl.DisplayNames(["en"], {type:"language"}) : null;
  let html = `<div class="jk-line"><b>${enabled.length} enabled${failed ? ` · ${failed} unavailable` : ""}</b>
    ${d.sites.length ? `<button class="btn small" data-jk-test ${jkTesting ? "disabled" : ""}>${jkTesting ? "Testing…" : "Test all"}</button>` : ""}</div>
    <div class="list" style="margin:0 -16px">${d.sites.map(s => row(s, `<div class="jk-actions">
      <button class="btn small ${s.enabled ? "primary" : ""}" role="switch" aria-checked="${s.enabled}" aria-label="Search ${esc(s.name)}" data-jk-toggle="${esc(s.id)}">${s.enabled ? "On" : "Off"}</button>
      <button class="link" data-jk-remove="${esc(s.id)}">Remove</button></div>`)).join("")}</div>
    <form id="jk-form" class="src-form jk-form" autocomplete="off">
      <div class="jk-line"><input id="jk-input" type="search" aria-label="Site name" placeholder="Find sites…" value="${esc(jackettQuery)}">
      <button class="btn small primary">${jackettFound ? "Find" : "Browse sites"}</button></div>`;
  if (jackettFound) {
    html += `<div class="jk-line"><select id="jk-language" aria-label="Language"><option value="">All languages</option>
      ${langs.map(k => option(k, names && /^[a-z]{2,3}$/i.test(k) ? names.of(k) : k, jkLanguage)).join("")}</select>
      <select id="jk-category" aria-label="Category"><option value="">All categories</option>
      ${[["2","Movies"],["5","TV"],["3","Audio"],["7","Books"],["4","PC"],["1","Console"]].map(([k,v]) => option(k,v,jkCategory)).join("")}</select></div>`;
  }
  html += "</form>";
  if (!jackettFound) return html;
  const matches = jackettFound.filter(s => (!jkLanguage || s.language.split("-")[0] === jkLanguage)
    && (!jkCategory || s.categories.includes(jkCategory))
    && (s.name + " " + s.description).toLowerCase().includes(jackettQuery.toLowerCase()));
  html += `<div class="muted">${matches.length} sites · Add sites requiring an account on the PC.</div>
    <div class="list" style="margin:8px -16px">${matches.slice(0,jkLimit).map(s => row(s, s.type === "public"
      ? `<button class="btn primary small" data-jk-add="${esc(s.id)}">Add</button>` : "")).join("")}</div>
    ${matches.length > jkLimit ? '<button class="btn small" data-jk-more>Show more</button>' : ""}`;
  return html;
}

let sourcesData = null, sourcesLoading = false, addKind = "web", jkTimer;
function loadSources() {
  if (sourcesLoading) return;
  sourcesLoading = true;
  api("/api/sources").then((r) => (sourcesData = r)).catch((e) => (sourcesData = { error: e.message }))
    .finally(() => { sourcesLoading = false; render(true); });
}

function sourcesView() {
  const d = sourcesData;
  if (!d) { loadSources(); return `<div class="empty-state" style="padding-top:120px">Checking your sources…</div>`; }
  if (d.error) return `<div class="empty-state" style="padding-top:120px">${esc(d.error)}</div>`;
  const row = (title, sub, extra = "") => `<div class="row"><div class="meta"><div class="t">${title}</div><div class="s">${sub}</div></div>${extra}</div>`;
  const status = (s) => !s.ok ? `<span style="color:var(--bad)">Not working: ${esc(s.error)}</span>`
    : s.sites === 0 ? `<span style="color:var(--warn)">Connected, but no sites added yet</span>`
    : `<span style="color:var(--good)">Working</span>${s.sites ? ` · ${s.sites} site${s.sites === 1 ? "" : "s"}` : ""}${s.kind === "web" ? " · website" : ""}`;
  let html = `<div style="height:${70}px"></div>`;
  html += section("Your sources", `<div class="list">
    ${d.sources.length ? "" : row("No sources yet", "Add a website or a feed below, or connect Jackett, to search from your phone")}
    ${d.sources.map((s) => row(esc(s.name), status(s) + (s.from === "config" ? " · set in config.toml" : ""),
      s.from === "app" ? `<button class="btn small" data-src-remove="${esc(s.url)}">Remove</button>` : "")).join("")}
  </div>`);
  const j = d.jackett, js = d.sources.find((s) => s.jackett);
  let jackett;
  if (j.managed && !j.dismissed && (j.status || !js || !js.ok)) {
    jackett = esc(j.status || "Connecting to Jackett…");
    clearTimeout(jkTimer);
    jkTimer = setTimeout(() => { if (route().name === "sources") { jackettData = null; loadSources(); } }, 4000);
  } else if (js) {
    jackett = jackettSites();
    if (j.url) jackett += `<div class="muted jk-help">For account settings, open ${esc(j.url)} on this PC.</div>`;
  } else if (j.installed || j.dismissed) {
    jackett = `<button class="btn small" data-jackett>Connect Jackett</button>`;
  } else {
    jackett = "Start Jackett on the PC to connect automatically.";
  }
  html += section("Search multiple sites with Jackett", `<div class="pad summary">${jackett}</div>`);
  const web = addKind === "web";
  html += section("Add a source", `<div class="seg"><button class="${web ? "on" : ""}" data-kind="web">A website</button>
      <button class="${web ? "" : "on"}" data-kind="torznab">Torznab feed</button></div>
    <form class="src-form" id="src-form" autocomplete="off">
      <input name="name" placeholder="${web ? "Name, e.g. the site's name" : "Name, e.g. Prowlarr"}">
      <input name="url" placeholder="${web ? "https://…/search?q={query}" : "Torznab feed address"}" inputmode="url" autocapitalize="off" autocorrect="off">
      ${web ? "" : `<input name="apikey" placeholder="API key" autocapitalize="off" autocorrect="off">`}
      <button class="btn primary" id="src-add">Test and add</button>
    </form>
    <div class="pad muted" style="font-size:12.5px;margin-top:10px;line-height:1.55">${web
      ? `On the site, search for anything, then copy the address of the results page and put <b>{query}</b> where your search words were. For example, if searching for <i>cats</i> gives <i>https://example.com/search?q=cats</i>, enter <i>https://example.com/search?q={query}</i>. CouchCast picks up the magnet links from the results.`
      : `For Prowlarr, Jackett and other Torznab feeds. Addresses like http://127.0.0.1:… mean the PC itself.`}</div>`);

  return html;
}

function searchView(q) {
  const box = `<form class="field" id="search-form" autocomplete="off" style="padding-top:4px">
      <input id="search-input" type="search" placeholder="Movies, shows, cartoons…" value="${esc(q || "")}" enterkeyhint="search">
    </form>`;
  if (!q) {
    const names = (S.search_sources || []).join(", ");
    return `${box}<div class="pad muted" style="margin:18px 0 10px;font-size:14px">${names ? `Searching ${esc(names)}` : "No sources to search yet"} ·
        <a class="link" href="#/sources">${names ? "Manage sources" : "Add a source"}</a></div>`;
  }
  const res = searchCache[q];
  if (!res) {
    loadSearch(q);
    return `${box}<div class="empty" style="padding-top:40px">Searching…</div>`;
  }
  if (res.error) return `${box}<div class="empty">${esc(res.error)}</div>`;
  let html = box;
  for (const sec of res.sections) {
    html += section(sec.source, sec.titles.map((t) => `
      <a class="ep" href="#/title/${encodeURIComponent(t.id)}" style="color:inherit;text-decoration:none">
        ${art("wide", t.art, t.id, t.title)}
        <div class="meta"><div class="t">${esc(t.title)}</div>
          <div class="s">${[t.year, t.subtitle].filter(Boolean).map(esc).join(" · ")}</div></div></a>`).join(""));
  }
  if (res.pending) html += `<div class="pad muted">Waiting for ${res.pending} more…</div>`;
  else if (!res.sections.length) html += `<div class="empty">Nothing found for “${esc(q)}”.</div>`;
  for (const e of res.errors || []) html += `<div class="pad muted" style="font-size:12px">⚠ ${esc(e)}</div>`;
  return html;
}

const loading = new Set();
async function loadSearch(q) {
  if (loading.has("s:" + q)) return;
  loading.add("s:" + q);
  try {
    const resp = await fetch(`/api/search/stream?q=${encodeURIComponent(q)}`);
    if (!resp.ok || !resp.body) {
      searchCache[q] = await api(`/api/search?q=${encodeURIComponent(q)}`);
      return;
    }
    const reader = resp.body.getReader(), decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream:true});
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        const result = JSON.parse(line);
        searchCache[q] = result;
        for (const sec of result.sections) for (const t of sec.titles) delete titleCache[t.id];
      }
      if (route().name === "search" && route().id === q) render();
    }
  } catch (e) {
    searchCache[q] = {error: e.message};
  } finally {
    loading.delete("s:" + q);
    render();
  }
}
function loadTitle(id) {
  if (loading.has("t:" + id)) return;
  loading.add("t:" + id);
  api(`/api/title/${encodeURIComponent(id)}`)
    .then((r) => (titleCache[id] = r))
    .catch((e) => (titleCache[id] = { error: e.message }))
    .finally(() => { loading.delete("t:" + id); render(true); });
}

const avail = (r) => (r.webseed ? "Always available" : r.seeders == null ? "Seeders unknown"
  : `${r.seeders} seed${r.seeders === 1 ? "" : "s"}`);
const sizeText = (r) => (r.size_unknown ? "size unknown" : fmtBytes(r.size));
const TAGS = { recommended: "★ Recommended", faster: "Faster to start", best: "Best quality" };

function pickCard(t, r, i) {
  const big = r.tag === "recommended";
  const noRoom = S.storage && !r.size_unknown && r.size > S.storage.free;
  return `<div class="pick ${big ? "rec" : ""}">
    <div class="pick-tag">${TAGS[r.tag]}</div>
    <div class="pick-q">${esc(r.quality)} · ${sizeText(r)}</div>
    <div class="pick-why ${r.smooth ? "" : "warn"}">${esc(r.why)}</div>
    ${noRoom ? `<div class="pick-why warn">Not enough free space (${fmtBytes(S.storage.free)} free)</div>` : ""}
    <div class="pick-src">${esc(r.source)} · ${esc(avail(r))} · ${esc(r.name)}</div>
    <div class="pick-btns">
      <button class="btn ${big ? "primary" : ""}" data-get="${i}" data-auto="1">${I.download.replace("<svg", '<svg width="16" height="16" style="vertical-align:-3px"')} Download</button>
    </div></div>`;
}

function titleView(id) {
  const t = titleCache[id];
  if (!t) { loadTitle(id); return `<div class="empty-state" style="padding-top:140px">Finding the best version…</div>`; }
  if (t.error) return `<div class="empty-state" style="padding-top:140px"><div class="big">Couldn't load this</div>${esc(t.error)}</div>`;
  const rels = t.releases;
  const tagged = rels.filter((r) => r.tag);
  const facts = [t.year, t.source, `${rels.length} version${rels.length === 1 ? "" : "s"}`];
  const speed = t.speed ? `${(t.speed / 1e6).toFixed(1)} MB/s` : "";
  let html = `<div class="hero">
      ${t.art ? `<div class="bg blur" style="background-image:url('${esc(t.art)}')"></div>` : `<div class="bg" style="${artStyle(id)}"></div>`}
      <div class="inner" style="flex-direction:column;align-items:flex-start">
        ${t.art ? `<div style="width:100%;max-width:340px">${art("wide", t.art, id, t.title)}</div>` : ""}
        <div><h1>${esc(t.title)}</h1><div class="facts">${facts.filter(Boolean).map((f) => `<span>${esc(f)}</span>`).join("")}</div></div>
      </div></div>`;
  if (t.summary) html += `<div class="summary clamp" data-toggle-clamp style="margin-top:12px">${esc(t.summary)}</div>`;
  html += `<div class="picks">${tagged.map((r) => pickCard(t, r, rels.indexOf(r))).join("") ||
    `<div class="empty">None of these can be downloaded right now.</div>`}</div>`;
  const open = showAll.has(id);
  html += `<button class="link pad" data-all="${esc(id)}" style="margin:6px 0 4px">${open ? "Hide" : "Show"} all ${rels.length} versions</button>`;
  if (open) {
    html += `<div class="list">${rels.map((r, i) => `<div class="row">
        <div class="meta"><div class="t">${esc(r.quality)} · ${sizeText(r)}${r.tag ? ` <span class="badge good">${esc(TAGS[r.tag].replace("★ ", ""))}</span>` : ""}</div>
          <div class="s">${esc(r.source)} · ${esc(avail(r))} · ${esc(r.why)}</div>
          <div class="s" style="font-size:11.5px;word-break:break-all">${esc(r.name)}</div></div>
        <button class="btn" data-get="${i}" data-auto="1" ${r.junk || !r.expected_speed ? "disabled" : ""}>Get</button></div>`).join("")}</div>`;
  }
  html += `<div class="pad muted" style="font-size:12px;margin-top:16px;line-height:1.5">
    Estimates use ${t.speed_measured ? `your measured download speed (~${speed})` : `an assumed ~${speed} until CouchCast has measured your connection`}.</div>`;
  return html;
}

async function getRelease(btn) {
  const r = route();
  const t = titleCache[r.id];
  const rel = t?.releases[+btn.dataset.get];
  if (!rel) return;
  const auto = btn.dataset.auto === "1";
  btn.disabled = true;
  const ok = await run(async () => {
    await api("/api/add", { source: rel.link, files: rel.files || null, autoplay: auto, title: t.title, year: t.year });
    return true;
  });
  btn.disabled = false;
  if (!ok) return;
  toast(rel.start_secs
    ? `Downloading. Ready to watch in about ${Math.max(10, Math.round(rel.start_secs / 5) * 5)} s, and you'll get a Play button`
    : "Downloading. You'll get a Play button when it's ready");
}

// ---------------------------------------------------------------- remote
function remoteHTML(k) {
  const p = S.player, c = p.current || {};
  return `<div class="remote" id="${k}-remote">
      ${art("wide", c.art || c.poster, c.item_id || c.title, c.show || c.title)}
      <div class="t">${esc(c.show || c.title || "")}</div>
      <div class="s"><span>${esc(c.subtitle || "")}</span><span class="buffering hidden" id="${k}-buf">BUFFERING</span></div>
      <input type="range" class="seek" id="${k}-seek" data-seek min="0" max="100" value="0" aria-label="Position">
      <div class="times"><span id="${k}-pos"></span><span id="${k}-dur"></span></div>
      <div class="controls">
        <button data-act="prev" id="${k}-prev" aria-label="Previous episode">${I.prev}</button>
        <button data-act="seek" data-v="-10" aria-label="Back 10 seconds">${I.rew}</button>
        <button class="big" data-act="toggle" id="${k}-toggle" aria-label="Play or pause"></button>
        <button data-act="seek" data-v="30" aria-label="Forward 30 seconds">${I.fwd}</button>
        <button data-act="next" id="${k}-next" aria-label="Next episode">${I.next}</button>
      </div>
      <div class="remote-btns">
        <button class="btn" data-act="subs" id="${k}-subs">${I.cc} <span>Subtitles</span></button>
        <button class="btn" data-tracks>Audio &amp; subtitle tracks</button>
        <button class="btn" data-jump>${I.clock} Jump to…</button>
        <button class="btn" data-act="stop">${I.stop} Stop</button>
      </div>
      <div class="vol">${I.vol}<input type="range" id="${k}-vol" data-vol min="0" max="130" step="5" aria-label="Volume"></div>
    </div>`;
}

function updateRemoteEls(k) {
  const p = S.player;
  const el = (x) => document.getElementById(`${k}-${x}`);
  if (!el("remote") || !p.playing) return;
  el("toggle").innerHTML = p.paused ? I.play : I.pause;
  el("buf").classList.toggle("hidden", !p.buffering);
  if (!seeking) {
    el("seek").max = Math.max(1, Math.floor(p.duration || 0));
    el("seek").value = Math.floor(p.position || 0);
    el("pos").textContent = fmtTime(p.position);
  }
  el("dur").textContent = fmtTime(p.duration);
  if (!volDrag && p.volume != null) el("vol").value = p.volume;
  el("subs").classList.toggle("on", !!p.subs_on);
  el("subs").querySelector("span").textContent = p.subs_on ? "Subtitles on" : "Subtitles off";
  el("prev").disabled = !p.prev;
  el("next").disabled = !p.next;
  el("prev").title = p.prev || "";
  el("next").title = p.next || "";
}

function remoteSheet() {
  if (!S.player.playing) return;
  openSheet(remoteHTML("r"), "remote");
  updateRemoteEls("r");
}

function updateRemote() {
  if (sheetKind === "remote") {
    if (!S.player.playing) closeSheet();
    else updateRemoteEls("r");
  }
  updateRemoteEls("h");
}

// Scrubbing and volume, for both the Home card and the full remote.
document.addEventListener("input", (e) => {
  if (e.target.matches("[data-seek]")) {
    seeking = true;
    const k = e.target.id.split("-")[0];
    document.getElementById(`${k}-pos`).textContent = fmtTime(+e.target.value);
  } else if (e.target.matches("[data-vol]")) {
    volDrag = true;
    player("volume", +e.target.value);
  }
});
document.addEventListener("change", (e) => {
  if (e.target.matches("[data-seek]")) {
    player("seek_abs", +e.target.value);
    setTimeout(() => (seeking = false), 900);
  } else if (e.target.matches("[data-vol]")) {
    setTimeout(() => (volDrag = false), 900);
  }
});

function parseTime(text) {
  const parts = String(text).trim().split(/[:.\s]+/).filter(Boolean).map(Number);
  if (!parts.length || parts.some(isNaN)) return null;
  return parts.reduce((acc, n) => acc * 60 + n, 0);
}

function tracksSheet() {
  const tracks = S.player.tracks || [];
  const group = (type, label) => {
    const list = tracks.filter((t) => t.type === type);
    const off = type === "sub" ? `<button class="opt ${list.some((t) => t.selected) ? "" : "sel"}" data-track="sub" data-id="">Off</button>` : "";
    return `<h3>${label}</h3>${off}${list.map((t) => `<button class="opt ${t.selected ? "sel" : ""}" data-track="${type}" data-id="${t.id}">
      ${esc(t.title || t.lang || `Track ${t.id}`)}${t.title && t.lang ? ` <span class="muted">(${esc(t.lang)})</span>` : ""}</button>`).join("") || '<div class="empty">None</div>'}`;
  };
  openSheet(group("audio", "Audio") + group("sub", "Subtitles"), "tracks");
}

function renderMini() {
  const p = S.player;
  const show = p && p.playing && route().name !== "home";
  document.body.classList.toggle("has-mini", !!show);
  $("mini").classList.toggle("hidden", !show);
  if (!show) return;
  const c = p.current || {};
  const html = `${art("", c.art || c.poster, c.item_id || c.title, "")}
    <div class="meta"><div class="t">${esc(c.show || c.title || "")}</div>
      <div class="s">${p.buffering ? `<span class="buffering" style="margin:0 6px 0 0">BUFFERING</span>` : ""}Tap for the remote</div></div>
    <button data-act="toggle" aria-label="Play or pause">${p.paused ? I.play : I.pause}</button>
    <div class="line"><i style="width:${pct(p.position, p.duration)}%"></i></div>`;
  if ($("mini")._html !== html) { $("mini").innerHTML = html; $("mini")._html = html; }
}
$("mini").onclick = (e) => { if (!e.target.closest("[data-act]")) remoteSheet(); };

// ---------------------------------------------------------------- actions (event delegation)
document.addEventListener("click", async (e) => {
  if (e.target.closest("[data-jump]")) {
    const p = S.player;
    const v = prompt(`Jump to what time? (e.g. 1:05:30 or 42:10)${p.duration ? `\nLength: ${fmtTime(p.duration)}` : ""}`);
    const secs = v == null ? null : parseTime(v);
    if (secs != null) player("seek_abs", secs);
    else if (v) toast("Use a time like 42:10");
    return;
  }
  const fixBtn = e.target.closest("[data-fix-health]");
  if (fixBtn) {
    fixing = fixBtn.dataset.fixHealth;
    renderHealth();
    const ok = await run(() => api("/api/health/fix", { id: fixing }));
    fixing = null;
    if (ok) toast("Fixed");
    return renderHealth();
  }
  if (e.target.closest("[data-show-log]")) return logSheet();
  if (e.target.closest("[data-restart]")) {
    if (!confirm("Restart CouchCast? It's back in a few seconds. Downloads carry on; anything playing stops.")) return;
    if (await run(() => api("/api/restart", {}))) toast("Restarting…");
    return;
  }
  if (e.target.closest("[data-jk-more]")) { jkLimit += 20; return render(true); }
  if (e.target.closest("[data-jk-refresh]")) { jackettData = null; return render(true); }
  if (e.target.closest("[data-jk-test]")) {
    jkTesting = true; render(true);
    const r = await run(() => api("/api/jackett/test", {}));
    jkTesting = false;
    if (r) jackettData = r;
    return render(true);
  }
  const toggle = e.target.closest("[data-jk-toggle]");
  if (toggle) {
    toggle.disabled = true;
    const changed = await run(() => api("/api/jackett/toggle", {
      id: toggle.dataset.jkToggle, enabled: toggle.getAttribute("aria-checked") !== "true"
    }));
    if (changed) {
      jackettData = changed;
      for (const k in searchCache) delete searchCache[k];
    }
    return render(true);
  }
  const jk = e.target.closest("[data-jk-add],[data-jk-remove]");
  if (jk) {
    const adding = jk.dataset.jkAdd !== undefined;
    if (!adding && !confirm("Remove this site and its settings from Jackett? Switch it off to keep its settings.")) return;
    jk.disabled = true;
    jk.textContent = adding ? "Adding…" : "Removing…";
    const r = await run(() => api(`/api/jackett/${adding ? "add" : "remove"}`, { id: adding ? jk.dataset.jkAdd : jk.dataset.jkRemove }));
    if (r) {
      jackettData = { ok: true, sites: r.sites };
      if (!adding) { jackettFound = null; jkLanguage = ""; jkCategory = ""; }
      loadSources();
      if (jackettFound) jackettFound = jackettFound.filter((s) => s.id !== jk.dataset.jkAdd);
      for (const k in searchCache) delete searchCache[k];
      toast(adding ? "Added. It's being searched from now on" : "Removed");
    }
    return render(true);
  }
  const fol = e.target.closest("[data-follow]");
  if (fol) {
    e.preventDefault();
    const on = fol.dataset.on === "1";
    fol.disabled = true;
    if (await run(() => api("/api/follow", { id: fol.dataset.follow, follow: on }))) {
      toast(on ? "Following. New episodes will download by themselves" : "Unfollowed");
    }
    return;
  }
  const upd = e.target.closest("[data-update],[data-update-check]");
  if (upd) {
    upd.disabled = true;
    if (upd.dataset.updateCheck !== undefined) {
      const u = await run(() => api("/api/update"));
      if (u) toast(u.available ? `Version ${u.latest} is available` : "You have the latest version");
    } else if (confirm("Update CouchCast now? It restarts and is back in about a minute. Downloads carry on.")) {
      if (await run(() => api("/api/update", {}))) toast("Updating…");
    }
    return render(true);
  }
  const kindBtn = e.target.closest("[data-kind]");
  if (kindBtn) { addKind = kindBtn.dataset.kind; return render(true); }
  const src = e.target.closest("[data-src-remove],[data-jackett],[data-copy]");
  if (src) {
    if (src.dataset.copy) {
      try { await navigator.clipboard.writeText(src.dataset.copy); toast("Copied"); }
      catch { const r = document.createRange(); r.selectNodeContents(src); getSelection().removeAllRanges(); getSelection().addRange(r); toast("Selected. Copy it from here"); }
      return;
    }
    if (src.dataset.srcRemove) {
      if (!confirm("Remove this source?")) return;
      await run(() => api("/api/sources/remove", { url: src.dataset.srcRemove }));
    } else {
      src.disabled = true;
      if (await run(() => api("/api/sources/jackett", {}))) toast("Connecting to Jackett…");
    }
    for (const k in searchCache) delete searchCache[k];
    sourcesData = null;
    return render(true);
  }
  const g = e.target.closest("[data-get],[data-all]");
  if (g) {
    if (g.dataset.all) { showAll.has(g.dataset.all) ? showAll.delete(g.dataset.all) : showAll.add(g.dataset.all); return render(true); }
    return getRelease(g);
  }
  const t = e.target.closest("[data-del-file],[data-play],[data-go],[data-ep],[data-season],[data-seg],[data-seg-link],[data-show-menu],[data-movie-menu],[data-dl-menu],[data-mark],[data-mark-all],[data-mark-season],[data-delete],[data-remove-keep],[data-fix],[data-open-add],[data-act],[data-tracks],[data-track],[data-toggle-clamp]");
  if (!t) return;
  const d = t.dataset;
  if (d.play !== undefined) { closeSheet(); return play(d.play, d.fromStart !== undefined); }
  if (d.go) return (location.hash = d.go);
  if (d.ep) return episodeSheet(d.ep);
  if (d.season) { seasonPick[d.show] = +d.season; return render(true); }
  if (d.seg) { libSeg = d.seg; sessionStorage.setItem("libSeg", libSeg); return render(true); }
  if (d.segLink) { libSeg = d.segLink; sessionStorage.setItem("libSeg", libSeg); return; }
  if (d.showMenu) return showMenu(d.showMenu);
  if (d.movieMenu) return movieMenu(d.movieMenu);
  if (d.dlMenu) return dlMenu(d.dlMenu);
  if (d.toggleClamp !== undefined) return t.classList.toggle("clamp");
  if (d.openAdd !== undefined) return addSheet();
  if (d.tracks !== undefined) return tracksSheet();
  if (d.track) { closeSheet(); return player("track", d.id ? +d.id : null, { kind: d.track }); }
  if (d.act) return player(d.act, d.v ? +d.v : undefined);
  if (d.mark) {
    closeSheet();
    return run(() => api("/api/watched_many", { ids: [d.mark], watched: d.watched === "1" }));
  }
  if (d.markAll || d.markSeason) {
    closeSheet();
    const s = findShow(d.markAll || d.markSeason);
    if (!s) return;
    const season = seasonPick[s.id] ?? s.next?.season ?? s.seasons[0];
    const eps = d.markSeason ? s.episodes.filter((x) => x.season === season) : s.episodes;
    return run(() => api("/api/watched_many", { ids: eps.map((x) => x.id), watched: d.watched === "1" }));
  }
  if (d.delFile) {
    if (!confirm(`Delete "${d.name}" from the PC?`)) return;
    closeSheet();
    const [hash, index] = splitId(d.delFile);
    const res = await run(() => api("/api/delete_file", { hash, index }));
    if (!res) return;
    toast(+d.size ? `Deleted · freed ${fmtBytes(+d.size)}` : "Deleted");
    if (route().name === "movie" || (route().name === "show" && !findShow(route().id)?.episodes.some((x) => x.id !== d.delFile))) history.back();
    return;
  }
  if (d.delete) {
    if (!confirm(`Delete "${d.name}" and its files from the PC?`)) return;
    closeSheet();
    await run(() => api("/api/remove_many", { hashes: d.delete.split(","), delete_files: true }));
    toast("Deleted");
    if (route().name === "show" || route().name === "movie") history.back();
    return;
  }
  if (d.removeKeep) {
    closeSheet();
    return run(() => api("/api/remove_many", { hashes: [d.removeKeep], delete_files: false }));
  }
  if (d.fix) {
    closeSheet();
    const q = prompt("Search for the right title:", d.fixName || "");
    if (!q) return;
    await run(() => api("/api/fix_match", { key: d.fix, query: q }));
    toast("Looking it up…");
  }
});
document.addEventListener("change", async (e) => {
  if (e.target.matches("#jk-language,#jk-category")) {
    jkLanguage = $("jk-language").value;
    jkCategory = $("jk-category").value;
    jackettQuery = $("jk-input").value.trim();
    jkLimit = 20;
    return render(true);
  }
  const sel = e.target.closest("[data-pref]");
  if (!sel) return;
  const r = await run(() => api("/api/prefs", { [sel.dataset.pref]: sel.value }));
  if (r) { prefsData.prefs = r.prefs; toast("Saved"); }
});
document.addEventListener("submit", async (e) => {
  if (e.target.id === "jk-form") {
    e.preventDefault();
    jackettQuery = $("jk-input").value.trim();
    jkLimit = 20;
    if (jackettFound) return render(true);
    e.target.querySelector("button").textContent = "Loading…";
    const r = await run(() => api("/api/jackett/catalog"));
    if (r) jackettFound = r.sites;
    return render(true);
  }
  if (e.target.id === "src-form") {
    e.preventDefault();
    const f = new FormData(e.target);
    $("src-add").disabled = true;
    $("src-add").textContent = "Testing…";
    const ok = await run(() => api("/api/sources/add", { name: f.get("name"), url: f.get("url"), apikey: f.get("apikey") || "", kind: addKind }));
    if (ok) {
      toast(ok.sites === 0 ? "Added, but it has no sites yet"
        : ok.results === 0 ? "Added, but a test search found nothing. Check the address" : "Source added");
      for (const k in searchCache) delete searchCache[k];
    }
    sourcesData = null;
    render(true);
    return;
  }
  if (e.target.id !== "search-form") return;
  e.preventDefault();
  const q = $("search-input").value.trim();
  if (q) {
    delete searchCache[q];
    $("search-input").blur();
    if (route().id === q) render(true);
    else location.hash = `#/search/${encodeURIComponent(q)}`;
  }
});
$("back").onclick = () => (history.length > 1 ? history.back() : (location.hash = "#/library"));
$("add").onclick = () => S && addSheet();

// ---------------------------------------------------------------- render
function render(force = false) {
  if (!S) return;
  const r = route();
  if (force) $("view")._html = null;
  renderChrome(r);
  renderMini();
  let html;
  if (r.name === "search") html = searchView(r.id);
  else if (r.name === "sources") html = sourcesView();
  else if (r.name === "settings") html = settingsView();
  else if (r.name === "title") html = titleView(r.id);
  else if (r.name === "library") html = libraryView();
  else if (r.name === "downloads") html = downloadsView();
  else if (r.name === "show") html = showView(r.id);
  else if (r.name === "movie") html = movieView(r.id);
  else html = homeView();
  setView(html);
  lastRoute = r.key;
  updateRemote();

  for (const t of S.toasts || []) {
    if (t.id > lastToast) {
      if (lastToast) toast(t.text, t.play);
      lastToast = t.id;
    }
  }
  if (!lastToast) lastToast = Math.max(1, ...(S.toasts || []).map((t) => t.id));
}

// static chrome
$("back").innerHTML = I.back;
$("add").innerHTML = I.plus;
$("gear").innerHTML = I.gear;
$("gear").onclick = () => (location.hash = "#/settings");
for (const [tab, icon, label] of [["home", I.home, "Home"], ["search", I.search, "Search"], ["library", I.library, "Library"], ["downloads", I.download, "Downloads"]]) {
  document.querySelector(`[data-tab="${tab}"]`).innerHTML = `${icon}<span>${label}</span>`;
}

connect((s, ok) => {
  $("conn").classList.toggle("on", ok);
  if (s) { S = s; render(); }
});
