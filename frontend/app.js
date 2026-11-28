// SiberTrace SPA — rendering DOM aman (tanpa innerHTML untuk data tak tepercaya).
"use strict";

const API = "/api";
let currentUser = null;

async function api(path, opts = {}) {
  const r = await fetch(API + path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  if (r.status === 401 && path !== "/auth/login") {
    currentUser = null;
    render();
    throw new Error("Sesi tidak valid");
  }
  return r;
}

async function readJson(r) {
  let d = {};
  try { d = await r.json(); } catch (_e) { d = {}; }
  if (!r.ok) throw new Error(d.detail || ("HTTP " + r.status));
  return d;
}

function el(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, String(v));
    }
  }
  append(n, kids);
  return n;
}

function append(node, kids) {
  for (const kid of kids) {
    if (kid === undefined || kid === null || kid === false) continue;
    if (Array.isArray(kid)) append(node, kid);
    else if (kid instanceof Node) node.append(kid);
    else node.append(document.createTextNode(String(kid)));
  }
}

function table(headers, rows, empty = "Belum ada data") {
  const tbody = el("tbody");
  for (const row of rows) tbody.append(el("tr", null, ...row.map((c) => el("td", null, c))));
  if (!rows.length) tbody.append(el("tr", null, el("td", { colspan: String(headers.length), class: "muted" }, empty)));
  const thead = el("thead", null, el("tr", null, ...headers.map((h) => el("th", null, h))));
  return el("div", { class: "table-wrap" }, el("table", null, thead, tbody));
}

const fmtDate = (iso) => (iso ? new Date(iso).toLocaleString("id-ID") : "—");

function badge(status) {
  const cls = {
    disetujui_dilaporkan: "ok", sudah_dilaporkan: "ok", terindikasi_ilegal: "ok",
    duplikat: "idle", ditolak: "bad", kandidat_baru: "idle",
    menunggu_pemeriksaan: "warn", sedang_dianalisis: "warn",
    butuh_bukti_tambahan: "warn", menunggu_validasi_manusia: "warn",
    tidak_cukup_bukti: "warn", berjalan: "warn", antrian: "idle",
    selesai: "ok", gagal: "bad", dibatalkan: "idle", valid: "ok", invalid: "bad",
  }[status] || "idle";
  return el("span", { class: "badge " + cls }, status || "—");
}

function prioritasBadge(p) {
  const n = Number(p || 0);
  const cls = n >= 0.75 ? "ok" : n >= 0.4 ? "warn" : "idle";
  return el("span", { class: "badge " + cls }, n.toFixed(2));
}

function card(title, ...body) {
  return el("div", { class: "card" }, title ? el("h2", null, title) : null, ...body);
}

function route() {
  return (location.hash.replace(/^#/, "") || "/").split("?")[0];
}

function loginCard() {
  const err = el("p", { class: "err" });
  const u = el("input", { id: "u", autocomplete: "username" });
  const p = el("input", { id: "p", type: "password", autocomplete: "current-password" });
  const submit = async () => {
    err.textContent = "";
    if (!u.value.trim() || !p.value) { err.textContent = "Isi nama pengguna dan kata sandi."; return; }
    try {
      const r = await fetch(API + "/auth/login", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: u.value.trim(), password: p.value }),
      });
      if (r.status === 200) { const d = await r.json(); currentUser = d.username; render(); }
      else { const d = await r.json().catch(() => ({})); err.textContent = d.detail || "Login gagal"; }
    } catch (e) { err.textContent = "Error jaringan: " + e.message; }
  };
  p.addEventListener("keydown", (e) => { if (e.key === "Enter") submit(); });
  return el("div", { class: "card" },
    el("h1", null, "Login"),
    el("label", { for: "u" }, "Nama pengguna"), u,
    el("label", { for: "p" }, "Kata sandi"), p,
    el("div", { class: "row", style: "margin-top:.75rem" }, el("button", { onclick: submit }, "Masuk")),
    el("p", { class: "muted", style: "margin-top:.5rem" }, "Kredensial awal ada di berkas credentials profile aktif."),
    err);
}

async function render() {
  const app = document.getElementById("app");
  const nav = document.getElementById("nav");
  const authSlot = document.getElementById("auth-slot");
  if (!currentUser) {
    nav.classList.add("hidden");
    authSlot.replaceChildren();
    app.replaceChildren(loginCard());
    return;
  }
  nav.classList.remove("hidden");
  authSlot.replaceChildren(
    el("span", { class: "tag" }, currentUser),
    " ",
    el("button", { class: "ghost", onclick: async () => {
      try { await api("/auth/logout", { method: "POST" }); } catch (_e) { /* diabaikan */ }
      currentUser = null; render();
    } }, "Keluar"));
  const path = route();
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.p === path));
  app.replaceChildren(el("div", { class: "card" }, el("h2", null, "Memuat…")));
  const pages = { "/": pageKendali, "/jelajah": pageJelajah, "/sidik": pageSidik,
                  "/bukti": pageBukti, "/lapor": pageLapor, "/rekam": pageRekam };
  try {
    await (pages[path] || pageKendali)(app);
  } catch (e) {
    app.replaceChildren(el("div", { class: "card" }, el("p", { class: "err" }, "Gagal memuat: " + e.message)));
  }
}

async function pageKendali(app) {
  const d = await readJson(await api("/kendali/summary"));
  const k = d.kandidat;
  const kpi = (v, l) => el("div", { class: "kpi" }, el("div", { class: "n" }, v), el("div", { class: "l" }, l));
  const statusRows = Object.entries(k.per_status).sort((a, b) => b[1] - a[1]).map(([s, n]) => [badge(s), n]);
  const kategoriRows = Object.entries(k.per_kategori).sort((a, b) => b[1] - a[1]).map(([s, n]) => [s, n]);
  const aktivitasRows = d.aktivitas_terakhir.map((a) => [fmtDate(a.ts), a.modul, a.aksi, a.subjek]);
  app.replaceChildren(
    el("h1", null, "Kendali"),
    el("div", { class: "grid" },
      kpi(k.total, "Kandidat"), kpi(k.terindikasi_ilegal, "Terindikasi ilegal"),
      kpi(k.duplikat, "Duplikat"), kpi(d.antrean.antrian || 0, "Antrean"),
      kpi(d.laporan.jumlah, "Laporan"), kpi(d.sumber_daya.rss_mb + "MB", "RAM")),
    card("Per status", table(["Status", "Jml"], statusRows)),
    card("Per kategori", table(["Kategori", "Jml"], kategoriRows)),
    card("Mode & keamanan",
      el("p", null, "Mode: ", el("strong", null, d.mode), " · Kill switch jaringan: ",
        d.network_kill_switch ? el("span", { class: "err" }, "AKTIF") : el("span", { class: "ok" }, "nonaktif"),
        " · CPU: " + d.sumber_daya.cpu_s + "s"),
      el("p", { class: "muted" }, "Jadwal kompetisi: ",
        d.jadwal ? d.jadwal.start_submit + " → " + d.jadwal.end_submit : "belum dikonfigurasi")),
    card("Aktivitas terakhir", table(["Waktu", "Modul", "Aksi", "Subjek"], aktivitasRows)));
}

async function candidateDetail(id, review) {
  const d = await readJson(await api("/jelajah/candidates/" + id));
  const c = d.candidate;
  const risk = d.risk_score;
  const parts = [
    el("h2", null, "Detail kandidat #" + c.id),
    el("p", null, el("strong", null, c.url), " · ", badge(c.status), " · ", c.kategori || "—", " · prioritas ", prioritasBadge(c.prioritas)),
    c.simulasi ? el("p", { class: "muted" }, "Data SIMULASI — bukan investigasi nyata.") : null,
    el("p", { class: "muted" }, "Klaim: ", c.claimed_by ? ("pengguna #" + c.claimed_by) : "belum diklaim"),
  ];
  if (risk) {
    parts.push(el("h2", null, "Alasan klasifikasi (Nalar)"),
      el("p", null, "Kategori: ", el("strong", null, risk.kategori), " · skor ", String(risk.total)),
      el("ul", null, ...(risk.alasan || []).map((a) => el("li", null, a))),
      el("h2", null, "Referensi bukti"),
      el("ul", null, ...(risk.evidence_ref || []).map((a) => el("li", null, a))));
  } else {
    parts.push(el("p", { class: "muted" }, "Skor Nalar belum tersedia."));
  }
  const scans = (d.scans || []).filter((s) => s.stage === "sisir");
  for (const s of scans) {
    const t = s.data || {};
    parts.push(el("h2", null, "Konten terperiksa"),
      el("p", null, el("strong", null, t.judul || "(tanpa judul)")),
      el("p", { class: "muted" }, "Status HTTP: " + (t.status == null ? "—" : t.status)),
      el("pre", null, t.teks || "(teks kosong)"));
  }
  const evRows = (d.evidence || []).map((e) => [e.id, e.jenis, e.judul, e.integrity_status, (e.hash_sha256 || "").slice(0, 16) + "…"]);
  parts.push(el("h2", null, "Bukti"), table(["#", "Jenis", "Judul", "Integritas", "SHA-256"], evRows, "Belum ada bukti"));
  for (const e of (d.evidence || [])) {
    if (e.konten_text) parts.push(el("pre", null, e.konten_text));
  }
  const revRows = (d.reviews || []).map((r) => [r.dari, r.ke, r.alasan, fmtDate(r.ts)]);
  parts.push(el("h2", null, "Riwayat review"), table(["Dari", "Ke", "Alasan", "Waktu"], revRows));
  if (review) {
    const msg = el("p", { class: "err" });
    const claimBtn = el("button", { class: "ghost", onclick: async () => {
      try {
        await readJson(await api("/sidik/" + id + "/claim", { method: "POST" }));
        render();
      } catch (e) { msg.textContent = e.message; }
    } }, "Klaim kandidat");
    const sel = el("select", null, ...["menunggu_validasi_manusia", "disetujui_dilaporkan",
      "terindikasi_ilegal", "butuh_bukti_tambahan", "tidak_cukup_bukti", "ditolak", "duplikat"]
      .map((s) => el("option", { value: s }, s)));
    const alasan = el("input", { placeholder: "Alasan (wajib untuk ditolak/duplikat)" });
    const btn = el("button", { onclick: async () => {
      try {
        await readJson(await api("/sidik/" + id + "/transisi", {
          method: "POST", body: JSON.stringify({ ke_status: sel.value, alasan: alasan.value }),
        }));
        await render();
      } catch (e) { msg.textContent = e.message; }
    } }, "Simpan keputusan");
    parts.push(el("h2", null, "Keputusan reviewer"),
      el("div", { class: "row" }, claimBtn),
      el("label", null, "Status tujuan"), sel,
      el("label", null, "Alasan"), alasan,
      el("div", { class: "row", style: "margin-top:.5rem" }, btn), msg);
  }
  return el("div", { class: "card" }, ...parts);
}

async function pageJelajah(app) {
  const sources = (await readJson(await api("/jelajah/sources"))).sources;
  const select = el("select", null, ...sources.map((s) => el("option", { value: s.id }, s.slug + " (" + s.nama + ")")));
  const urls = el("textarea", { placeholder: "https://example.com" });
  const result = el("p", { class: "muted", style: "margin-top:.5rem" });
  const tbodyHost = el("div");
  const q = el("input", { placeholder: "Cari host/URL…" });

  const loadKandidat = async () => {
    const d = await readJson(await api("/jelajah/candidates?q=" + encodeURIComponent(q.value.trim()) + "&per_page=30"));
    const rows = d.items.map((c) => [c.id, c.url, badge(c.status), c.kategori || "—",
      prioritasBadge(c.prioritas),
      el("button", { class: "ghost", onclick: () => showDetail(c.id) }, "Periksa")]);
    tbodyHost.replaceChildren(table(["#", "URL", "Status", "Kategori", "Prioritas", ""], rows));
  };
  const detailHost = el("div");
  const showDetail = async (id) => {
    detailHost.replaceChildren(el("p", { class: "muted" }, "Memuat detail…"));
    try { detailHost.replaceChildren(await candidateDetail(id, false)); }
    catch (e) { detailHost.replaceChildren(el("p", { class: "err" }, e.message)); }
  };
  const doImport = async () => {
    const list = urls.value.split(/\n/).map((s) => s.trim()).filter(Boolean);
    if (!list.length) return;
    try {
      const d = await readJson(await api("/jelajah/import", {
        method: "POST", body: JSON.stringify({ urls: list, source_id: parseInt(select.value, 10) || null }),
      }));
      result.textContent = "dibuat: " + d.ringkasan.dibuat + " · duplikat: " + d.ringkasan.duplikat + " · invalid: " + d.ringkasan.invalid;
      await loadKandidat();
    } catch (e) { result.textContent = e.message; }
  };
  app.replaceChildren(
    el("h1", null, "Jelajah"),
    card("Impor URL", el("label", null, "Sumber"), select,
      el("label", null, "URL (satu per baris)"), urls,
      el("div", { class: "row", style: "margin-top:.5rem" }, el("button", { onclick: doImport }, "Impor")), result),
    card("Kandidat", el("div", { class: "row" }, q, el("button", { class: "ghost", onclick: loadKandidat }, "Cari")), tbodyHost),
    detailHost);
  await loadKandidat();
}

async function pageSidik(app) {
  const d = await readJson(await api("/sidik/queue?per_page=50"));
  const detailHost = el("div");
  const showDetail = async (id) => {
    detailHost.replaceChildren(el("p", { class: "muted" }, "Memuat detail…"));
    try { detailHost.replaceChildren(await candidateDetail(id, true)); }
    catch (e) { detailHost.replaceChildren(el("p", { class: "err" }, e.message)); }
  };
  const rows = d.items.map((c) => [c.id, c.url, badge(c.status), c.kategori || "—",
    prioritasBadge(c.prioritas),
    c.claimed_by ? ("#" + c.claimed_by + " hingga " + fmtDate(c.claimed_until)) : "—",
    el("button", { class: "ghost", onclick: () => showDetail(c.id) }, "Periksa")]);
  app.replaceChildren(el("h1", null, "Sidik"),
    card("Antrean review", table(["#", "URL", "Status", "Kategori", "Prioritas", "Klaim", ""], rows, "Antrean kosong")),
    detailHost);
}

async function pageBukti(app) {
  const d = await readJson(await api("/bukti"));
  const rows = d.items.map((e) => [e.id, e.candidate_id, e.jenis, e.judul,
    (e.hash_sha256 || "").slice(0, 20) + "…", e.integrity_status]);
  app.replaceChildren(el("h1", null, "Bukti"),
    card("Daftar bukti", table(["#", "Kandidat", "Jenis", "Judul", "SHA-256", "Integritas"], rows)));
}

async function pageLapor(app) {
  const judul = el("input", { placeholder: "Draf laporan 24 jam" });
  const ids = el("input", { placeholder: "1,2,3" });
  const out = el("p", { class: "muted", style: "margin-top:.5rem" });
  const listHost = el("div");
  const loadLaporan = async () => {
    const d = await readJson(await api("/lapor/reports"));
    const rows = d.items.map((r) => [r.id, r.judul, r.status, r.status_resmi || "—", r.jumlah_item,
      el("span", null,
        el("a", { href: "/api/lapor/reports/" + r.id + "/export?format=txt", target: "_blank", rel: "noopener" }, "ekspor txt"),
        " · ",
        el("a", { href: "/api/lapor/reports/" + r.id + "/export?format=json", target: "_blank", rel: "noopener" }, "json"))]);
    listHost.replaceChildren(table(["#", "Judul", "Status", "Resmi", "Item", ""], rows));
  };
  const create = async () => {
    const idList = ids.value.split(/[,،]/).map((x) => parseInt(x.trim(), 10)).filter((x) => !isNaN(x));
    if (!idList.length) { out.textContent = "Isi ID kandidat."; return; }
    try {
      await readJson(await api("/lapor/reports", {
        method: "POST", body: JSON.stringify({ judul: judul.value, candidate_ids: idList }),
      }));
      out.textContent = "Draf dibuat.";
      await loadLaporan();
    } catch (e) { out.textContent = e.message; }
  };
  app.replaceChildren(el("h1", null, "Lapor"),
    card("Buat draf laporan", el("label", null, "Judul"), judul,
      el("label", null, "ID kandidat (pisah koma)"), ids,
      el("button", { onclick: create }, "Buat draf"), out),
    card("Laporan", listHost));
  await loadLaporan();
}

async function pageRekam(app) {
  const d = await readJson(await api("/rekam/audit?per_page=30"));
  const rows = d.items.map((a) => [a.id, fmtDate(a.ts), a.modul, a.aksi, a.subjek]);
  app.replaceChildren(el("h1", null, "Rekam"),
    card("Audit terakhir", table(["#", "Waktu", "Modul", "Aksi", "Subjek"], rows)));
}

async function init() {
  try {
    const r = await fetch(API + "/auth/me", { credentials: "same-origin" });
    if (r.ok) currentUser = (await r.json()).username;
  } catch (_e) { currentUser = null; }
  await render();
  window.addEventListener("hashchange", render);
  setInterval(() => { if (currentUser && route() === "/") render(); }, 30000);
}

init();
