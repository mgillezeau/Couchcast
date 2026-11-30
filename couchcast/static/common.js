// Shared helpers for the phone and TV pages.
export function connect(onStateRaw) {
  // Live updates over a WebSocket; if that can't connect, check in every
  // second instead so the app still works.
  let ws, timer, pollTimer, failures = 0, live = false, appVersion = null;
  // After CouchCast updates, its pages change. Load the new ones instead of
  // carrying on with the old page talking to the new server.
  const onState = (s, ok) => {
    if (s && s.app_version) {
      if (appVersion && appVersion !== s.app_version) return location.reload();
      appVersion = s.app_version;
    }
    onStateRaw(s, ok);
  };
  const poll = async () => {
    clearTimeout(pollTimer);
    if (live) return;
    try {
      const r = await fetch("/api/state", { cache: "no-store" });
      if (r.ok) onState(await r.json(), true);
      else onState(null, false);
    } catch { onState(null, false); }
    pollTimer = setTimeout(poll, 1000);
  };
  const open = () => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    try { ws = new WebSocket(`${proto}://${location.host}/ws`); } catch { failures++; poll(); return; }
    ws.onopen = () => { live = true; failures = 0; clearTimeout(pollTimer); };
    ws.onmessage = (e) => onState(JSON.parse(e.data), true);
    ws.onclose = () => {
      live = false;
      failures++;
      if (failures >= 2) poll(); else onState(null, false);
      clearTimeout(timer);
      timer = setTimeout(open, Math.min(30000, 1500 * failures));
    };
    ws.onerror = () => ws.close();
  };
  poll();   // show something straight away
  open();
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && (!ws || ws.readyState > 1)) open();
  });
}

export async function api(path, body) {
  const r = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || data.detail || `HTTP ${r.status}`);
  return data;
}

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export function fmtTime(s) {
  if (s == null || isNaN(s)) return "--:--";
  s = Math.max(0, Math.floor(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  const mm = String(m).padStart(h ? 2 : 1, "0"), ss = String(sec).padStart(2, "0");
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

export function fmtBytes(n) {
  if (!n) return "0 B";
  const u = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(u.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
  return `${(n / 1024 ** i).toFixed(i > 1 ? 1 : 0)} ${u[i]}`;
}

export function fmtEta(s) {
  if (!s || s >= 8640000) return "";
  if (s < 60) return `${s}s left`;
  if (s < 3600) return `${Math.round(s / 60)} min left`;
  return `${(s / 3600).toFixed(1)} h left`;
}

// Deterministic warm gradient per title, standing in for poster art.
export function artStyle(key) {
  let h = 0;
  for (const c of key) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  const a = h % 360, b = (a + 40 + (h >> 8) % 60) % 360;
  return `background: linear-gradient(150deg, hsl(${a} 60% 42%), hsl(${b} 55% 18%));`;
}

export const initials = (name) =>
  name.replace(/\(.*?\)|·.*$/g, "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "▶";

export function statusText(item) {
  if (item.missing) return "Removed from qBittorrent";
  if (!item.metadata) return "Finding peers…";
  if (!item.files.length) return "No video files in this torrent";
  const f = item.files.find((x) => x.index === item.default_file) || item.files[0];
  if (item.progress >= 1) return item.files.length > 1 ? `${item.files.length} episodes` : fmtBytes(f.size);
  const parts = [`${Math.floor(item.progress * 100)}%`];
  if (item.dlspeed) parts.push(`${fmtBytes(item.dlspeed)}/s`);
  const eta = fmtEta(item.eta);
  if (eta) parts.push(eta);
  parts.push(item.http ? "direct download" : `${item.seeds} seeds`);
  if (item.state.includes("stalled") && !item.dlspeed) parts.push("stalled");
  return parts.join(" · ");
}
