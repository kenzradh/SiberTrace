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
                  "/bukti": pageBukti, "/lapor": pageLapor, "/rekam": pageRekam,
                  "/tilik": pageTilik, "/ai": pageAI, "/operasi": pageOperasi,
                  "/rintis": pageRintis, "/lacak": pageLacak, "/pantau": pagePantau };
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
      kpi(d.laporan.jumlah, "Laporan"), kpi(d.sumber_daya.rss_mb + "MB", "RAM"),
      d.tilik ? kpi(d.tilik.total_kandidat, "Tilik total") : null,
      d.tilik ? kpi(d.tilik.siap_dikirim, "Tilik siap kirim") : null,
      d.tilik ? kpi(d.tilik.terkirim, "Tilik terkirim") : null,
      d.tilik ? kpi(d.tilik.valid_resmi, "Valid resmi") : null),
    card("Per status", table(["Status", "Jml"], statusRows)),
    card("Per kategori", table(["Kategori", "Jml"], kategoriRows)),
    d.tilik ? card("Tilik — kompetisi",
      table(["Metrik", "Nilai"], [
        ["Total kandidat", d.tilik.total_kandidat],
        ["Unik internal", d.tilik.unik_internal],
        ["Disetujui", d.tilik.disetujui],
        ["Siap dikirim", d.tilik.siap_dikirim],
        ["Cadangan", d.tilik.cadangan],
        ["Terkirim manual", d.tilik.terkirim],
        ["Menunggu verifikasi", d.tilik.menunggu],
        ["Valid resmi", d.tilik.valid_resmi],
        ["Ditolak resmi", d.tilik.ditolak_resmi],
        ["Duplikat resmi", d.tilik.duplikat_resmi],
        ["Belum diketahui resmi", d.tilik.belum_diketahui_resmi],
        ["Tingkat duplikasi resmi", d.tilik.tingkat_duplikasi == null ? "BELUM DIKETAHUI" : d.tilik.tingkat_duplikasi],
        ["Rata-rata investigasi (s)", d.tilik.rata2_investigasi_s == null ? "—" : d.tilik.rata2_investigasi_s],
        ["Rata-rata review (s)", d.tilik.rata2_review_manusia_s == null ? "—" : d.tilik.rata2_review_manusia_s],
        ["Rata-rata setuju → kirim (s)", d.tilik.rata2_persetujuan_ke_kirim_s == null ? "—" : d.tilik.rata2_persetujuan_ke_kirim_s],
        ["Poin resmi", "BELUM DIKETAHUI (hanya dari panitia)"],
      ]),
      el("p", { class: "muted" }, d.tilik.catatan)) : null,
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
    const sel = el("select", null, ...((d.candidate.allowed_transitions &&
      d.candidate.allowed_transitions.length) ? d.candidate.allowed_transitions
      : ["menunggu_validasi_manusia", "disetujui_dilaporkan", "terindikasi_ilegal",
         "butuh_bukti_tambahan", "tidak_cukup_bukti", "ditolak", "duplikat"])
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
  const d = await readJson(await api("/sidik/queue?status=&per_page=50"));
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

const AI_KINDS = [["openai", "OpenAI-compatible"], ["lokal", "Lokal"], ["offline", "Offline"]];
const AI_AUTHS = [["bearer", "Bearer API key"], ["env", "Environment variable"], ["none", "Tanpa autentikasi"]];
const AI_CAPS = [["vision", "Vision"], ["embedding", "Embedding"], ["structured_output", "Structured output"]];
const aiOptions = (pairs, current) => pairs.map(([v, l]) =>
  el("option", { value: v, selected: v === current }, l));
const aiNum = (node, fallback) => {
  if (node.value === "" || node.value == null) return fallback;
  const n = Number(node.value);
  return Number.isFinite(n) ? n : fallback;
};

async function pageAI(app) {
  let providers = [], selectedId = null, models = [], usage = null, egress = false;
  let modelQuery = "", catalogSynced = null, routes = [];
  const status = el("p", { class: "muted" });
  const setStatus = (text, bad) => { status.textContent = text; status.className = bad ? "err" : "muted"; };
  const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) }).then(readJson);
  const selected = () => providers.find((p) => p.id === selectedId) || null;

  async function loadProviders() {
    const d = await readJson(await api("/nalar/providers"));
    providers = d.providers;
    egress = d.egress_test;
    if (selectedId && !providers.some((p) => p.id === selectedId)) selectedId = null;
  }
  async function loadModels() {
    if (!selectedId) { models = []; catalogSynced = null; return; }
    const q = modelQuery ? "&q=" + encodeURIComponent(modelQuery) : "";
    const d = await readJson(await api("/nalar/providers/" + selectedId + "/models?per_page=200" + q));
    models = d.items;
    catalogSynced = d.disinkronkan_at;
  }
  async function loadUsage() {
    usage = await readJson(await api("/nalar/pemakaian?days=30"));
  }
  async function loadRoutes() {
    routes = (await readJson(await api("/nalar/routes"))).tasks;
  }
  async function refresh(message) {
    try {
      await Promise.all([loadProviders(), loadModels(), loadUsage(), loadRoutes()]);
      if (message) setStatus(message);
      paint();
    } catch (e) { setStatus(e.message, true); }
  }
  async function pickProvider(id) {
    selectedId = id; modelQuery = "";
    try { await loadModels(); paint(); }
    catch (e) { setStatus(e.message, true); }
  }

  function providerRows() {
    return providers.map((p) => [
      p.id, p.nama,
      el("span", null, p.koneksi, p.default ? el("span", { class: "badge ok", style: "margin-left:.35rem" }, "default") : null),
      p.endpoint || "—",
      p.has_key ? el("span", { class: "badge ok" }, "terpasang") : el("span", { class: "badge idle" }, "belum"),
      el("span", { class: "badge " + (p.enabled ? "ok" : "idle") }, p.enabled ? "aktif" : "nonaktif"),
      p.jumlah_model + " model",
      p.last_test_status + (p.last_test_at ? " · " + fmtDate(p.last_test_at) : ""),
      el("button", { class: "ghost", onclick: () => pickProvider(p.id) }, "Kelola"),
    ]);
  }

  function createCard() {
    const nama = el("input", { id: "ai-nama", placeholder: "Gateway kantor" });
    const slug = el("input", { id: "ai-slug", placeholder: "otomatis dari nama" });
    const koneksi = el("select", { id: "ai-koneksi" }, ...aiOptions(AI_KINDS, "openai"));
    const endpoint = el("input", { id: "ai-endpoint", placeholder: "https://gateway.example/v1" });
    const auth = el("select", { id: "ai-auth" }, ...aiOptions(AI_AUTHS, "bearer"));
    const key = el("input", { id: "ai-key", type: "password", autocomplete: "new-password", placeholder: "tidak pernah disimpan di browser" });
    const env = el("input", { id: "ai-env", placeholder: "MISALNYA_GATEWAY_API_KEY" });
    const model = el("input", { id: "ai-model", placeholder: "model default (opsional)" });
    const timeout = el("input", { type: "number", min: "1", max: "600", value: "30" });
    const conc = el("input", { type: "number", min: "1", max: "16", value: "2" });
    const tin = el("input", { type: "number", min: "1", value: "4000" });
    const tout = el("input", { type: "number", min: "1", value: "256" });
    const daily = el("input", { type: "number", min: "0", value: "200000" });
    const monthly = el("input", { type: "number", min: "0", value: "0" });
    const enabled = el("input", { type: "checkbox" });
    const catatan = el("textarea", { placeholder: "catatan internal (tanpa rahasia)" });
    koneksi.addEventListener("change", () => { endpoint.disabled = koneksi.value === "offline"; });
    const submit = async () => {
      setStatus("Menyimpan provider…");
      try {
        const created = await post("/nalar/providers", {
          nama: nama.value.trim(), slug: slug.value.trim(), koneksi: koneksi.value,
          endpoint: endpoint.value.trim(), auth_mode: auth.value,
          api_key: key.value, api_key_env: env.value.trim(),
          model: model.value.trim(), enabled: enabled.checked,
          catatan: catatan.value.trim(),
          timeout_s: aiNum(timeout, 30), max_concurrency: aiNum(conc, 2),
          max_input_tokens: aiNum(tin, 4000), max_output_tokens: aiNum(tout, 256),
          budget_daily_tokens: aiNum(daily, 200000),
          budget_monthly_tokens: aiNum(monthly, 0),
        });
        key.value = "";
        selectedId = created.id;
        await refresh("Provider disimpan. API key tidak ditampilkan kembali.");
      } catch (e) { setStatus(e.message, true); }
    };
    return card("Tambah penyedia AI",
      el("div", { class: "grid" },
        el("div", null, el("label", null, "Nama"), nama),
        el("div", null, el("label", null, "Slug"), slug),
        el("div", null, el("label", null, "Jenis koneksi"), koneksi),
        el("div", null, el("label", null, "Base URL"), endpoint),
        el("div", null, el("label", null, "Autentikasi"), auth),
        el("div", null, el("label", null, "API key"), key),
        el("div", null, el("label", null, "Env var API key"), env),
        el("div", null, el("label", null, "Model default"), model)),
      el("div", { class: "grid", style: "margin-top:.5rem" },
        el("div", null, el("label", null, "Timeout (detik)"), timeout),
        el("div", null, el("label", null, "Concurrency"), conc),
        el("div", null, el("label", null, "Token input"), tin),
        el("div", null, el("label", null, "Token output"), tout),
        el("div", null, el("label", null, "Anggaran token/hari"), daily),
        el("div", null, el("label", null, "Anggaran token/bulan"), monthly)),
      el("label", { style: "margin-top:.5rem" }, catatan),
      el("label", null, enabled, " Aktifkan provider"),
      el("div", { class: "row", style: "margin-top:.5rem" }, el("button", { id: "ai-save", onclick: submit }, "Simpan")),
      el("p", { class: "muted", style: "margin-top:.5rem" }, "Mengetik API key tidak mengirim request. Uji koneksi dan impor model adalah aksi terpisah."));
  }

  function manageCard(p) {
    const nama = el("input", { value: p.nama });
    const endpoint = el("input", { value: p.endpoint || "", disabled: p.koneksi === "offline" });
    const model = el("input", { value: p.model || "" });
    const timeout = el("input", { type: "number", min: "1", max: "600", value: String(p.timeout_s) });
    const conc = el("input", { type: "number", min: "1", max: "16", value: String(p.max_concurrency) });
    const tin = el("input", { type: "number", min: "1", value: String(p.max_input_tokens) });
    const tout = el("input", { type: "number", min: "1", value: String(p.max_output_tokens) });
    const daily = el("input", { type: "number", min: "0", value: String(p.budget_daily_tokens) });
    const monthly = el("input", { type: "number", min: "0", value: String(p.budget_monthly_tokens) });
    const enabled = el("input", { type: "checkbox", checked: p.enabled });
    const catatan = el("textarea", null, p.catatan || "");
    const key = el("input", { type: "password", autocomplete: "new-password", placeholder: "API key baru" });
    const save = async () => {
      try {
        await post("/nalar/providers/" + p.id, {
          nama: nama.value.trim(), endpoint: endpoint.value.trim(), model: model.value.trim(),
          catatan: catatan.value.trim(), enabled: enabled.checked,
          timeout_s: aiNum(timeout, p.timeout_s), max_concurrency: aiNum(conc, p.max_concurrency),
          max_input_tokens: aiNum(tin, p.max_input_tokens),
          max_output_tokens: aiNum(tout, p.max_output_tokens),
          budget_daily_tokens: aiNum(daily, p.budget_daily_tokens),
          budget_monthly_tokens: aiNum(monthly, p.budget_monthly_tokens),
        });
        await refresh("Perubahan provider disimpan.");
      } catch (e) { setStatus(e.message, true); }
    };
    const rotate = async () => {
      if (!key.value) { setStatus("Isi API key baru lebih dulu.", true); return; }
      try {
        await post("/nalar/providers/" + p.id + "/key", { api_key: key.value });
        key.value = "";
        await refresh("API key diganti. Nilai lama tidak dapat dipulihkan.");
      } catch (e) { setStatus(e.message, true); }
    };
    const clearKey = async () => {
      if (!confirm("Hapus API key provider ini?")) return;
      try {
        await post("/nalar/providers/" + p.id + "/key", { clear: true });
        await refresh("API key dihapus.");
      } catch (e) { setStatus(e.message, true); }
    };
    const test = async () => {
      try {
        const r = await post("/nalar/providers/" + p.id + "/test", {});
        await refresh("Uji koneksi: " + r.status +
          (r.mode === "mock" ? " (mock lokal, tanpa jaringan)" : " (jaringan)") +
          (r.pesan ? " — " + r.pesan : ""));
      } catch (e) { setStatus(e.message, true); }
    };
    const discover = async () => {
      setStatus("Mengimpor katalog model…");
      try {
        const r = await post("/nalar/providers/" + p.id + "/discover", {});
        await refresh("Katalog " + r.mode + ": +" + r.ditambah + " baru, " +
          r.diperbarui + " diperbarui, " + r.tidak_tersedia + " ditandai tidak tersedia.");
      } catch (e) { setStatus(e.message, true); }
    };
    const remove = async () => {
      if (!confirm("Hapus penyedia " + p.nama + "? Model dan riwayat analisis tetap tersimpan.")) return;
      try {
        await api("/nalar/providers/" + p.id, { method: "DELETE" }).then(readJson);
        selectedId = null;
        await refresh("Provider dihapus (soft delete).");
      } catch (e) { setStatus(e.message, true); }
    };
    return card("Kelola penyedia: " + p.nama,
      el("p", { class: "muted" }, "slug: " + p.slug + " · koneksi: " + p.koneksi +
        " · auth: " + p.auth_mode + " · key: " + (p.key_fingerprint || "belum dipasang")),
      el("div", { class: "grid" },
        el("div", null, el("label", null, "Nama"), nama),
        el("div", null, el("label", null, "Base URL"), endpoint),
        el("div", null, el("label", null, "Model fallback"), model),
        el("div", null, el("label", null, "Timeout"), timeout),
        el("div", null, el("label", null, "Concurrency"), conc),
        el("div", null, el("label", null, "Token input"), tin),
        el("div", null, el("label", null, "Token output"), tout),
        el("div", null, el("label", null, "Anggaran/hari"), daily),
        el("div", null, el("label", null, "Anggaran/bulan"), monthly)),
      el("label", { style: "margin-top:.5rem" }, catatan),
      el("label", null, enabled, " Aktif"),
      el("div", { class: "row", style: "margin-top:.5rem" },
        el("button", { onclick: save }, "Simpan perubahan"),
        el("button", { class: "ghost", onclick: test }, "Uji koneksi"),
        el("button", { class: "ghost", onclick: discover }, "Impor model"),
        el("button", { class: "ghost", onclick: remove }, "Hapus provider")),
      el("h2", { style: "margin-top:.75rem" }, "Ganti API key"),
      el("div", { class: "row" }, key, el("button", { class: "ghost", onclick: rotate }, "Ganti key"),
        el("button", { class: "ghost", onclick: clearKey }, "Hapus key")));
  }

  function modelsCard(p) {
    const q = el("input", { placeholder: "Cari model…", value: modelQuery });
    const search = async () => {
      modelQuery = q.value.trim();
      try { await loadModels(); paint(); } catch (e) { setStatus(e.message, true); }
    };
    const rows = models.map((m) => [
      el("span", null, m.model_id, m.default ? el("span", { class: "badge ok", style: "margin-left:.35rem" }, "default") : null),
      m.display_name,
      Object.keys(m.capabilities || {}).join(", ") || "tidak diketahui",
      m.context_window == null ? "tidak diketahui" : String(m.context_window),
      m.input_price == null && m.output_price == null ? "tidak diketahui"
        : (m.input_price == null ? "?" : m.input_price) + " / " + (m.output_price == null ? "?" : m.output_price),
      el("span", { class: "badge " + (m.available ? "ok" : "idle") }, m.available ? "tersedia" : "tidak tersedia"),
      m.source,
      m.available && !m.default ? el("button", { class: "ghost", onclick: async () => {
        try {
          await post("/nalar/providers/" + p.id + "/default", { model_id: m.model_id });
          await refresh("Model default diganti tanpa restart: " + m.model_id);
        } catch (e) { setStatus(e.message, true); }
      } }, "Jadikan default") : "—",
    ]);
    const manualId = el("input", { placeholder: "model-id-persis" });
    const manualName = el("input", { placeholder: "nama tampilan (opsional)" });
    const manualContext = el("input", { type: "number", min: "1", placeholder: "context window" });
    const manualIn = el("input", { type: "number", min: "0", step: "any", placeholder: "harga input" });
    const manualOut = el("input", { type: "number", min: "0", step: "any", placeholder: "harga output" });
    const caps = AI_CAPS.map(([value, label]) => [value, el("input", { type: "checkbox" }), label]);
    const addManual = async () => {
      if (!manualId.value.trim()) { setStatus("Model ID wajib diisi.", true); return; }
      const capabilities = {};
      for (const [value, box] of caps) if (box.checked) capabilities[value] = true;
      try {
        await post("/nalar/providers/" + p.id + "/models", {
          model_id: manualId.value.trim(), display_name: manualName.value.trim(),
          capabilities,
          context_window: manualContext.value === "" ? null : aiNum(manualContext, null),
          input_price: manualIn.value === "" ? null : aiNum(manualIn, null),
          output_price: manualOut.value === "" ? null : aiNum(manualOut, null),
        });
        await refresh("Model manual ditambahkan: " + manualId.value.trim());
      } catch (e) { setStatus(e.message, true); }
    };
    const resync = async () => {
      setStatus("Menyinkronkan katalog…");
      try {
        const r = await post("/nalar/providers/" + p.id + "/discover", {});
        await refresh("Katalog disinkronkan ulang (" + r.mode + ").");
      } catch (e) { setStatus(e.message, true); }
    };
    return card("Katalog model: " + p.nama,
      el("p", { class: "muted" }, "Sinkronisasi terakhir: " + fmtDate(catalogSynced) +
        " · metadata tidak diketahui tidak ditebak dari nama model."),
      el("div", { class: "row" }, q,
        el("button", { class: "ghost", onclick: search }, "Cari"),
        el("button", { class: "ghost", onclick: resync }, "Sinkronkan ulang")),
      table(["Model ID", "Nama", "Kemampuan", "Context", "Harga in/out", "Status", "Sumber", ""],
        rows, "Belum ada model. Impor atau tambah manual."),
      el("h2", { style: "margin-top:.75rem" }, "Tambah model manual"),
      el("div", { class: "grid" },
        el("div", null, el("label", null, "Model ID"), manualId),
        el("div", null, el("label", null, "Nama tampilan"), manualName),
        el("div", null, el("label", null, "Context window"), manualContext),
        el("div", null, el("label", null, "Harga input"), manualIn),
        el("div", null, el("label", null, "Harga output"), manualOut)),
      el("div", { class: "row", style: "margin-top:.5rem" },
        ...caps.map(([, box, label]) => el("label", null, box, " " + label))),
      el("div", { class: "row", style: "margin-top:.5rem" },
        el("button", { onclick: addManual }, "Tambah model manual")));
  }

  function routingCard() {
    const task = el("select", null, ...["klasifikasi", "ringkasan", "vision", "embedding"]
      .map((t) => el("option", { value: t }, t)));
    const primary = el("select", null, el("option", { value: "" }, "— pilih provider —"),
      ...providers.map((p) => el("option", { value: p.slug }, p.nama + " (" + p.slug + ")")));
    const modelId = el("input", { placeholder: "model_id (opsional)" });
    const fallback = el("select", null, el("option", { value: "" }, "— tanpa fallback —"),
      ...providers.map((p) => el("option", { value: p.slug }, p.nama + " (" + p.slug + ")")));
    const fallbackModel = el("input", { placeholder: "model fallback (opsional)" });
    const fill = () => {
      const r = routes.find((x) => x.task === task.value) || {};
      primary.value = r.provider_slug || "";
      modelId.value = r.model_id || "";
      fallback.value = r.fallback_provider_slug || "";
      fallbackModel.value = r.fallback_model_id || "";
    };
    task.addEventListener("change", fill);
    fill();
    const save = async () => {
      try {
        await post("/nalar/routes", {
          task: task.value, provider_slug: primary.value, model_id: modelId.value.trim(),
          fallback_provider_slug: fallback.value, fallback_model_id: fallbackModel.value.trim(),
        });
        await loadRoutes();
        setStatus("Routing " + task.value + " disimpan.");
        paint();
      } catch (e) { setStatus(e.message, true); }
    };
    const rows = routes.map((r) => [r.task, r.provider_slug || "—", r.model_id || "default provider",
      r.fallback_provider_slug || "—", r.fallback_model_id || "—",
      (r.targets || []).map((t) => t.slug + ": " + (t.enabled ? "aktif" : t.last_test_status)).join(" · ") || "—"]);
    return card("Routing tugas",
      el("p", { class: "muted" }, "Routing hanya menyimpan slug dan model; API key tidak ikut. Fallback dicoba bila target utama nonaktif atau gagal pada klasifikasi."),
      el("div", { class: "grid" },
        el("div", null, el("label", null, "Tugas"), task),
        el("div", null, el("label", null, "Provider utama"), primary),
        el("div", null, el("label", null, "Model"), modelId),
        el("div", null, el("label", null, "Provider fallback"), fallback),
        el("div", null, el("label", null, "Model fallback"), fallbackModel)),
      el("button", { style: "margin-top:.5rem", onclick: save }, "Simpan routing"),
      table(["Tugas", "Primary", "Model", "Fallback", "Model fallback", "Kesehatan"], rows));
  }

  function playgroundCard() {
    const title = el("input", { placeholder: "Judul sintetis" });
    const text = el("textarea", { placeholder: "Teks sintetis; jangan tempel data rahasia" });
    const provider = el("select", null, el("option", { value: "" }, "echo (offline)"),
      ...providers.map((p) => el("option", { value: p.slug }, p.nama + " (" + p.slug + ")")));
    const model = el("input", { placeholder: "model_id (opsional)" });
    const out = el("div");
    const show = (list) => out.replaceChildren(table(
      ["Provider", "Status", "Kategori", "Keyakinan", "Token in/out", "Durasi", "Alasan"],
      list.map((r) => [r.provider, badge(r.status), r.kategori || "—",
        r.keyakinan == null ? "—" : Number(r.keyakinan).toFixed(2),
        (r.token_in || 0) + "/" + (r.token_out || 0), (r.durasi_ms || 0) + " ms",
        r.alasan || "—"]), "Belum ada hasil"));
    const run = async () => {
      try {
        const d = await post("/nalar/playground", { title: title.value, text: text.value,
          provider_slug: provider.value, model_id: model.value.trim() });
        show([{ ...d.hasil, provider: d.provider }]);
        setStatus("Playground sintetis selesai. Hasil tidak disimpan ke kandidat.");
      } catch (e) { setStatus(e.message, true); }
    };
    const compare = async () => {
      const targets = providers.slice(0, 5).map((p) => ({
        provider_slug: p.slug, model_id: p.model || "" }));
      if (!targets.length) targets.push({ provider_slug: "", model_id: "" });
      try {
        const d = await post("/nalar/bandingkan", { title: title.value, text: text.value, targets });
        show(d.hasil || []);
        setStatus("Perbandingan " + (d.hasil || []).length + " target selesai; target jaringan diblokir pada simulasi.");
      } catch (e) { setStatus(e.message, true); }
    };
    return card("Playground sintetis & bandingkan model",
      el("p", { class: "muted" }, "Teks sintetis tidak menjadi kandidat. Mode simulasi hanya memanggil provider offline/echo; provider jaringan ditolak sebelum request. Biaya nyata tidak ditagihkan di sini."),
      el("div", { class: "grid" },
        el("div", null, el("label", null, "Judul"), title),
        el("div", null, el("label", null, "Provider"), provider),
        el("div", null, el("label", null, "Model"), model)),
      el("label", { style: "margin-top:.5rem" }, "Teks"), text,
      el("div", { class: "row", style: "margin-top:.5rem" },
        el("button", { onclick: run }, "Jalankan Playground"),
        el("button", { class: "ghost", onclick: compare }, "Bandingkan provider")),
      out);
  }

  function usageCard() {
    if (!usage) return card("Pemakaian AI", el("p", { class: "muted" }, "Memuat…"));
    const rows = usage.per_model.map((m) => [m.provider, m.model, m.request, m.gagal,
      m.token_in, m.token_out]);
    return card("Pemakaian AI (30 hari, data aktual)",
      el("p", { class: "muted" }, "Request: " + usage.request + " · gagal: " + usage.gagal +
        " · token in/out: " + usage.token_in + "/" + usage.token_out +
        " · P50 " + usage.p50_ms + " ms · P95 " + usage.p95_ms + " ms"),
      el("p", { class: "muted" }, "Estimasi biaya katalog: " +
        (usage.biaya ? usage.biaya.mata_uang + " " + usage.biaya.total +
          " (" + usage.biaya.request_tanpa_harga + " request tanpa harga)" : "—") +
        ". Estimasi, bukan tagihan vendor."),
      table(["Provider", "Model", "Request", "Gagal", "Token in", "Token out"], rows,
        "Belum ada pemakaian"));
  }

  function egressCard() {
    const box = el("input", { type: "checkbox", checked: egress });
    box.addEventListener("change", async () => {
      if (box.checked && !confirm("Aktifkan uji egress jaringan provider? Hanya admin, hanya endpoint tersimpan, dan bukan mode simulasi.")) {
        box.checked = false; return;
      }
      try {
        await post("/nalar/egress-test", { allow: box.checked });
        await loadProviders();
        paint();
        setStatus(box.checked ? "Uji egress diizinkan." : "Uji egress ditutup.");
      } catch (e) { setStatus(e.message, true); }
    });
    return card("Gate egress provider",
      el("p", { class: "muted" }, "Terpisah dari SSRF crawler. Mode simulasi tetap zero-network. Impor katalog dan uji koneksi memakai mock selama gate tertutup."),
      el("label", null, box, " Izinkan uji jaringan provider (admin)"));
  }

  function paint() {
    const p = selected();
    app.replaceChildren(
      el("h1", null, "Pengaturan — Kecerdasan Buatan"),
      status,
      egressCard(),
      card("Penyedia terdaftar", table(
        ["#", "Nama", "Koneksi", "Base URL", "API key", "Status", "Katalog", "Uji terakhir", ""],
        providerRows(), "Belum ada provider")),
      p ? manageCard(p) : null,
      p ? modelsCard(p) : null,
      routingCard(),
      playgroundCard(),
      createCard(),
      usageCard());
  }

  try {
    await Promise.all([loadProviders(), loadUsage(), loadRoutes()]);
  } catch (e) { setStatus(e.message, true); }
  paint();
}

const TILIK_QUEUES = ["investigasi", "review_manusia", "siap_kirim", "cadangan",
                      "duplikat", "ditolak", "menunggu_verifikasi", "valid"];
const TILIK_INTERNAL = ["kandidat_baru", "menunggu_investigasi", "sedang_diperiksa",
                        "butuh_bukti_tambahan", "menunggu_validasi_manusia", "disetujui",
                        "ditolak", "kandidat_cadangan", "siap_dikirim"];

function tilikNum(value, digits = 2) {
  return value == null || value === "" ? "—" : Number(value).toFixed(digits);
}

async function pageTilik(app) {
  let resmi = { api: false, api_alasan: "status resmi belum dimuat" };
  const status = el("p", { class: "muted" });
  const listHost = el("div");
  const detailHost = el("div");
  const queue = el("select", null, el("option", { value: "" }, "semua antrean"),
    ...TILIK_QUEUES.map((q) => el("option", { value: q }, q)));
  const statusFilter = el("select", null, el("option", { value: "" }, "semua status"),
    ...TILIK_INTERNAL.map((s) => el("option", { value: s }, s)));
  const q = el("input", { placeholder: "Cari URL…" });
  const setStatus = (text, bad) => { status.textContent = text; status.className = bad ? "err" : "muted"; };
  const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) }).then(readJson);

  const load = async () => {
    const query = new URLSearchParams({ per_page: "50" });
    if (queue.value) query.set("antrean", queue.value);
    if (statusFilter.value) query.set("status", statusFilter.value);
    if (q.value.trim()) query.set("q", q.value.trim());
    const d = await readJson(await api("/tilik/records?" + query.toString()));
    const rows = d.items.map((r) => [
      r.candidate_id, r.url, tilikNum(r.priority_score),
      el("span", { class: "badge " + (r.antrean === "duplikat" || r.antrean === "ditolak" ? "bad" : "warn") }, r.antrean),
      r.status_investigasi, r.status_pengiriman, r.status_duplikasi_internal,
      r.status_duplikasi_global, r.status_verifikasi_resmi, r.status_review,
      r.claimed_by ? ("#" + r.claimed_by) : "—",
      el("button", { class: "ghost", onclick: () => showDetail(r.candidate_id) }, "Detail"),
    ]);
    listHost.replaceChildren(table(
      ["#", "URL", "Prioritas", "Antrean", "Investigasi", "Kirim", "Dup internal",
       "Global", "Resmi", "Review", "Klaim", ""],
      rows, "Belum ada rekaman Tilik"));
  };

  const act = async (path, body, pesan) => {
    try {
      const d = await post(path, body);
      setStatus(pesan || "Aksi selesai.");
      await load();
      return d;
    } catch (e) { setStatus(e.message, true); return null; }
  };

  const showDetail = async (id) => {
    detailHost.replaceChildren(el("p", { class: "muted" }, "Memuat detail…"));
    try {
      const d = await readJson(await api("/tilik/records/" + id));
      const r = d.record;
      const komponen = (r.priority_components && r.priority_components.skor) || {};
      const bobot = (r.priority_components && r.priority_components.bobot) || {};
      const komponenRows = Object.keys(komponen).map((k) => [k, tilikNum(komponen[k], 4), tilikNum(bobot[k], 4)]);
      const resmiRows = d.riwayat.pemeriksaan_resmi.map((c) => [
        fmtDate(c.diperiksa_at), c.status_verifikasi_resmi, c.status_duplikasi_global,
        c.sumber, c.sumber_jenis, c.alasan || "—"]);
      const kirimRows = d.riwayat.pengiriman.map((e) => [
        fmtDate(e.created_at), e.aksi, e.status, e.idempotency_key || "—", e.catatan || "—"]);
      const reviewRows = d.riwayat.review_sidik.map((e) => [
        fmtDate(e.created_at), e.dari, e.ke, e.alasan || "—"]);
      const antre = (target, label, cls) => el("button", { class: cls || "ghost", onclick: async () => {
        await act("/tilik/records/" + id + "/antrean", { antrean: target }, "Antrean: " + target);
        await showDetail(id);
      } }, label);
      const key = el("input", {
        value: (crypto.randomUUID ? crypto.randomUUID() : String(Date.now())),
        placeholder: "idempotency key 8-64 karakter",
      });
      const hasil = el("select", null, ...["terkirim", "gagal", "tidak_pasti", "menunggu"]
        .map((v) => el("option", { value: v }, v)));
      const catatan = el("input", { placeholder: "catatan pengiriman manual" });
      const officialBtn = el("button", {
        disabled: !d.resmi.api,
        title: d.resmi.api ? "Panggil API resmi yang sudah diizinkan admin" : d.resmi.api_alasan,
        onclick: async () => {
          const out = await act("/tilik/records/" + id + "/official/check", {}, "Pemeriksaan resmi selesai.");
          if (out) await showDetail(id);
        },
      }, "Periksa API resmi");
      detailHost.replaceChildren(el("div", { class: "card" },
        el("h2", null, "Detail Tilik #" + r.candidate_id),
        el("p", null, el("strong", null, r.url), " · ", r.host, " · ", r.path,
          " · ", r.simulasi ? el("span", { class: "badge warn" }, "SIMULASI") : el("span", { class: "badge idle" }, "nyata")),
        el("p", { class: "muted" }, "Status dipisah: investigasi internal, pengiriman, duplikasi internal, global, verifikasi resmi, dan review. Duplikasi internal bukan putusan panitia."),
        table(["Field", "Nilai"], [
          ["dedupe_key", r.dedupe_key || "—"],
          ["Prioritas", tilikNum(r.priority_score)],
          ["Risk / bukti / freshness / relasi / dup", [r.risk_score, r.evidence_score, r.freshness_score, r.relationship_score, r.duplicate_risk_score].map((v) => tilikNum(v, 4)).join(" / ")],
          ["Pemeriksaan internal", fmtDate(r.last_internal_check_at)],
          ["Pemeriksaan resmi", fmtDate(r.last_official_check_at) + " · " + (r.official_source || "BELUM DIKETAHUI")],
          ["Observasi anggota", r.observasi_anggota],
          ["Klaim", r.claimed_by ? ("pengguna #" + r.claimed_by + " hingga " + fmtDate(r.claimed_until)) : "belum diklaim"],
          ["Catatan", r.catatan || "—"],
        ]),
        el("h2", null, "Komponen prioritas"),
        table(["Komponen", "Skor", "Bobot"], komponenRows),
        el("h2", null, "Aksi"),
        el("div", { class: "row" },
          el("button", { onclick: async () => {
            const out = await act("/tilik/records/" + id + "/periksa", {}, "Pemeriksaan internal selesai.");
            if (out) await showDetail(id);
          } }, "Periksa duplikasi internal"),
          antre("investigasi", "Investigasi"),
          antre("review_manusia", "Review manusia"),
          antre("siap_kirim", "Siap kirim"),
          antre("cadangan", "Jadikan cadangan")),
        el("div", { class: "row" },
          el("button", { class: "ghost", onclick: async () => {
            await act("/tilik/records/" + id + "/klaim", {}, "Klaim pengiriman aktif 15 menit.");
            await showDetail(id);
          } }, "Klaim kirim"),
          el("button", { class: "ghost", onclick: async () => {
            await act("/tilik/records/" + id + "/lepas", {}, "Klaim dilepas.");
            await showDetail(id);
          } }, "Lepas klaim")),
        el("h2", null, "Catat pengiriman manual (bukan submit otomatis)"),
        el("div", { class: "grid" },
          el("div", null, el("label", null, "Idempotency key"), key),
          el("div", null, el("label", null, "Hasil"), hasil),
          el("div", null, el("label", null, "Catatan"), catatan)),
        el("div", { class: "row", style: "margin-top:.5rem" },
          el("button", { onclick: async () => {
            const out = await act("/tilik/records/" + id + "/kirim", {
              idempotency_key: key.value.trim(), hasil: hasil.value, catatan: catatan.value.trim(),
            }, "Pengiriman manual dicatat.");
            if (out) await showDetail(id);
          } }, "Catat hasil")),
        el("h2", null, "Verifikasi resmi"),
        el("div", { class: "row" }, officialBtn,
          el("span", { class: d.resmi.api ? "ok" : "err" },
            d.resmi.api ? "API resmi aktif dan diizinkan." : ("Nonaktif: " + d.resmi.api_alasan))),
        el("p", { class: "muted" }, d.resmi.catatan),
        table(["Waktu", "Resmi", "Global", "Sumber", "Jenis", "Alasan"], resmiRows, "Belum ada hasil resmi"),
        el("h2", null, "Riwayat pengiriman"),
        table(["Waktu", "Aksi", "Hasil", "Idempotency", "Catatan"], kirimRows, "Belum ada pengiriman"),
        el("h2", null, "Riwayat review Sidik"),
        table(["Waktu", "Dari", "Ke", "Alasan"], reviewRows, "Belum ada review")));
    } catch (e) {
      detailHost.replaceChildren(el("div", { class: "card" }, el("p", { class: "err" }, e.message)));
    }
  };

  const format = el("select", null, ...[["manual", "Manual"], ["csv", "CSV"], ["json", "JSON"]]
    .map(([v, t]) => el("option", { value: v }, t)));
  const imporUrl = el("input", { placeholder: "https://contoh.example/laporan" });
  const imporStatus = el("select", null, ...["belum_diketahui", "menunggu", "valid", "ditolak", "duplikat"]
    .map((v) => el("option", { value: v }, v)));
  const imporDup = el("select", null, ...["belum_diketahui", "tidak_duplikat", "duplikat"]
    .map((v) => el("option", { value: v }, v)));
  const imporSumber = el("input", { placeholder: "sumber resmi (wajib dicatat)" });
  const imporRef = el("input", { placeholder: "external_ref (opsional, idempoten)" });
  const imporAlasan = el("input", { placeholder: "alasan/putusan panitia (opsional)" });
  const imporContent = el("textarea", { placeholder: "CSV/JSON hasil resmi; hanya teks yang Anda miliki" });
  const doImport = async () => {
    const payload = { format: format.value, sumber: imporSumber.value.trim() };
    if (format.value === "manual") {
      Object.assign(payload, {
        url: imporUrl.value.trim(), status_resmi: imporStatus.value,
        status_duplikasi: imporDup.value, external_ref: imporRef.value.trim(),
        alasan: imporAlasan.value.trim(),
      });
    } else {
      payload.content = imporContent.value;
    }
    try {
      const d = await post("/tilik/official/import", payload);
      setStatus("Resmi diimpor: " + d.diimpor + " · tidak ditemukan: " + d.tidak_ditemukan.length +
        " · idempoten: " + d.idempoten.length + ". Tidak ada pengiriman otomatis.");
      await load();
    } catch (e) { setStatus(e.message, true); }
  };

  try {
    resmi = await readJson(await api("/tilik/official/availability"));
  } catch (e) { setStatus(e.message, true); }
  app.replaceChildren(
    el("h1", null, "Tilik"),
    status,
    card("Ringkasan Tilik", listHost),
    card("Cari & filter",
      el("div", { class: "row" }, q, queue, statusFilter,
        el("button", { class: "ghost", onclick: load }, "Terapkan"),
        el("button", { class: "ghost", onclick: async () => { await act("/tilik/rintis", {}, "Rintis selesai."); await load(); } }, "Rintis kandidat lama"),
        el("button", { class: "ghost", onclick: async () => { await act("/tilik/cadangan/ambil", {}, "Cadangan diambil bila lolos integritas."); await load(); } }, "Ambil cadangan"))),
    card("Impor hasil resmi panitia",
      el("p", { class: "muted" }, "Hanya manual/CSV/JSON milik Anda atau API resmi yang dikonfigurasi admin. Tanpa hasil resmi, status global tetap BELUM DIKETAHUI. Tidak ada endpoint panitia atau akun peserta lain."),
      el("div", { class: "grid" },
        el("div", null, el("label", null, "Format"), format),
        el("div", null, el("label", null, "Sumber"), imporSumber),
        el("div", null, el("label", null, "URL (manual)"), imporUrl),
        el("div", null, el("label", null, "Status resmi"), imporStatus),
        el("div", null, el("label", null, "Status duplikasi"), imporDup),
        el("div", null, el("label", null, "External ref"), imporRef),
        el("div", null, el("label", null, "Alasan"), imporAlasan)),
      el("label", { style: "margin-top:.5rem" }, "Isi CSV/JSON"), imporContent,
      el("div", { class: "row", style: "margin-top:.5rem" },
        el("button", { onclick: doImport }, "Impor hasil resmi"))),
    detailHost);
  try { await load(); }
  catch (e) { setStatus(e.message, true); }
}

function svgNode(tag, attrs) {
  const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, String(v));
  return n;
}

async function pageRintis(app) {
  const status = el("p", { class: "muted" });
  const hosts = { ringkasan: el("div"), domains: el("div"), runs: el("div") };
  const adapter = el("select", null, el("option", { value: "fixture_domain" }, "fixture_domain (offline)"),
    el("option", { value: "public_mirror" }, "public_mirror (terkunci)"));
  const setStatus = (text, bad) => { status.textContent = text; status.className = bad ? "err" : "muted"; };

  async function load() {
    const [ringkasan, adapters, domains, runs] = await Promise.all([
      api("/rintis/ringkasan").then(readJson), api("/rintis/adapters").then(readJson),
      api("/rintis/domains?per_page=50").then(readJson), api("/rintis/runs?per_page=20").then(readJson),
    ]);
    hosts.ringkasan.replaceChildren(el("div", { class: "grid" },
      el("div", { class: "kpi" }, el("div", { class: "n" }, ringkasan.domain), el("div", { class: "l" }, "Domain ditemukan")),
      el("div", { class: "kpi" }, el("div", { class: "n" }, ringkasan.run), el("div", { class: "l" }, "Run"))));
    hosts.domains.replaceChildren(table(["Host", "Status", "Kandidat", "Sumber", "Ref", "Lisensi", "Terlihat"],
      domains.items.map((d) => [d.host, badge(d.status), d.candidate_id == null ? "—" : d.candidate_id,
        d.provenance.sumber || "—", d.provenance.ref || "—", d.provenance.lisensi || "—",
        fmtDate(d.last_seen)]), "Belum ada domain ditemukan"));
    hosts.runs.replaceChildren(table(["#", "Adapter", "Status", "Total", "Diterima", "Duplikat", "Ditolak", "Cursor", "Waktu"],
      runs.items.map((r) => [r.id, r.adapter, badge(r.status), r.total, r.diterima, r.duplikat, r.ditolak,
        r.cursor, fmtDate(r.finished_at || r.started_at)]), "Belum ada run"));
    const adapterRows = adapters.adapters.map((a) => [a.slug, a.jenis, a.verified ? "terverifikasi" : "belum",
      a.license || "—", a.izin && a.izin.allowed ? "diizinkan" : "terkunci", a.catatan || "—"]);
    document.querySelector("#rintis-adapters").replaceChildren(
      table(["Adapter", "Jenis", "Verifikasi", "Lisensi", "Izin", "Catatan"], adapterRows));
  }

  const run = async () => {
    setStatus("Menjalankan Rintis…");
    try {
      const d = await readJson(await api("/rintis/run", { method: "POST",
        body: JSON.stringify({ adapter: adapter.value, queue: false }) }));
      setStatus("Run #" + d.run_id + ": diterima " + d.diterima + ", duplikat " + d.duplikat +
        ", ditolak " + d.ditolak + ", cursor " + d.cursor + ".");
      await load();
    } catch (e) { setStatus(e.message, true); }
  };

  app.replaceChildren(el("h1", null, "Rintis — penemuan domain"),
    status,
    card("Batas sumber", el("p", { class: "muted" },
      "Integration hanya dari sumber/pantulan yang sah dan terverifikasi. public_mirror tetap terkunci sampai izin dan lisensi dicatat admin. Fixture offline adalah jalur default.")),
    hosts.ringkasan,
    card("Jalankan penemuan", el("div", { class: "row" }, adapter,
      el("button", { onclick: run }, "Jalankan Rintis")), status),
    card("Adapter", el("div", { id: "rintis-adapters" })),
    card("Domain ditemukan", hosts.domains),
    card("Riwayat run", hosts.runs));
  try { await load(); } catch (e) { setStatus(e.message, true); }
}

async function pageLacak(app) {
  const status = el("p", { class: "muted" });
  const graphHost = el("div");
  const relationHost = el("div");
  const setStatus = (text, bad) => { status.textContent = text; status.className = bad ? "err" : "muted"; };

  function drawGraph(g) {
    if (!g.nodes.length) { graphHost.replaceChildren(el("p", { class: "muted" }, "Belum ada relasi dengan bukti.")); return; }
    const width = 760, height = 420, cx = width / 2, cy = height / 2, radius = 150;
    const pos = {};
    g.nodes.forEach((n, i) => {
      const a = (Math.PI * 2 * i) / g.nodes.length - Math.PI / 2;
      pos[n.id] = [cx + radius * Math.cos(a), cy + radius * Math.sin(a)];
    });
    const svg = svgNode("svg", { viewBox: "0 0 " + width + " " + height, width: "100%",
      role: "img", "aria-label": "Graf relasi Lacak" });
    for (const e of g.edges) {
      const a = pos[e.from], b = pos[e.to];
      if (!a || !b) continue;
      svg.append(svgNode("line", { x1: a[0], y1: a[1], x2: b[0], y2: b[1],
        stroke: e.verdict === "terkait_kuat" ? "#2f9e6e" : "#c9a227",
        "stroke-width": 1 + 4 * Number(e.relationship_score || 0), "stroke-opacity": "0.7" }));
    }
    for (const n of g.nodes) {
      const p = pos[n.id];
      svg.append(svgNode("circle", { cx: p[0], cy: p[1], r: 7,
        fill: n.jenis === "diblokir_resmi" ? "#c0392b" : "#3577c9" }));
      const label = svgNode("text", { x: p[0] + 10, y: p[1] + 4, "font-size": "11", fill: "#e8e8e8" });
      label.textContent = n.label;
      svg.append(label);
    }
    graphHost.replaceChildren(el("div", { class: "table-wrap" }, svg));
  }

  async function load() {
    const [ringkasan, relations, graph] = await Promise.all([
      api("/lacak/ringkasan").then(readJson), api("/lacak/relations?per_page=100").then(readJson),
      api("/lacak/graph").then(readJson),
    ]);
    const verdictRows = Object.entries(ringkasan.per_verdict || {}).map(([k, v]) => [k, v]);
    drawGraph(graph);
    relationHost.replaceChildren(table(
      ["#", "URL kandidat", "URL diblokir", "Verdict", "Hubungan", "Risiko", "Bukti", "Sinyal", "Review", ""],
      relations.items.map((r) => [r.id, r.url, r.url_diblokir, r.verdict,
        tilikNum(r.relationship_score), tilikNum(r.risk_score), tilikNum(r.evidence_score),
        (r.signal_groups || []).join(", ") || "—", r.review_status,
        el("button", { class: "ghost", onclick: async () => {
          try {
            await readJson(await api("/lacak/relations/" + r.id + "/review", {
              method: "POST", body: JSON.stringify({ status: r.review_status === "belum_direview" ? "dikonfirmasi" : "belum_direview" }),
            }));
            setStatus("Review relasi #" + r.id + " diperbarui.");
            await load();
          } catch (e) { setStatus(e.message, true); }
        } }, r.review_status === "belum_direview" ? "Konfirmasi" : "Batalkan")]),
      "Belum ada relasi"));
    document.querySelector("#lacak-summary").replaceChildren(
      el("p", null, "Relasi: " + ringkasan.relasi + " · " + (verdictRows.map(([k, v]) => k + ": " + v).join(" · ") || "belum ada verdict")),
      el("p", { class: "muted" }, ringkasan.catatan));
  }

  const analyze = async () => {
    setStatus("Menganalisis korelasi…");
    try {
      const d = await readJson(await api("/lacak/analisis", { method: "POST", body: "{}" }));
      setStatus("Pasangan: " + d.pasangan + " · terkait kuat: " + d.terkait_kuat +
        " · perlu review: " + d.perlu_review + ". Skor bukan putusan hukum.");
      await load();
    } catch (e) { setStatus(e.message, true); }
  };

  app.replaceChildren(el("h1", null, "Lacak — korelasi & Jaring"),
    status,
    card("Batas korelasi", el("p", { class: "muted" },
      "Hanya kandidat dan catatan blokir resmi yang sudah ada di bank kandidat. Hubungan tidak disimpulkan dari satu sinyal; skor hubungan, risiko, dan bukti dipisah. Grafik hanya menampilkan relasi yang didukung bukti.")),
    card("Ringkasan", el("div", { id: "lacak-summary" })),
    card("Analisis", el("button", { onclick: analyze }, "Jalankan korelasi"), status),
    card("Jaring — graf relasi berbukti", graphHost),
    card("Relasi", relationHost));
  try { await load(); } catch (e) { setStatus(e.message, true); }
}

async function pagePantau(app) {
  const status = el("p", { class: "muted" });
  const summaryHost = el("div");
  const caseHost = el("div");
  const watchHost = el("div");
  const notifHost = el("div");
  const setStatus = (text, bad) => { status.textContent = text; status.className = bad ? "err" : "muted"; };
  const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) }).then(readJson);

  const judul = el("input", { placeholder: "Nama kasus" });
  const prioritas = el("select", null, ...[["1", "1 — tinggi"], ["2", "2 — sedang"], ["3", "3 — rendah"]]
    .map(([v, t]) => el("option", { value: v }, t)));
  const deskripsi = el("input", { placeholder: "Deskripsi singkat" });
  const caseId = el("select", null, el("option", { value: "" }, "tanpa kasus"));
  const candidateId = el("input", { type: "number", min: "1", placeholder: "candidate_id (opsional)" });
  const host = el("input", { placeholder: "host (bila tanpa kandidat)" });
  const interval = el("input", { type: "number", min: "1", max: "720", value: "24" });
  const alasan = el("input", { placeholder: "alasan pantau" });

  async function load() {
    const [sum, cases, watches, notifs] = await Promise.all([
      api("/pantau/ringkasan").then(readJson), api("/pantau/kasus").then(readJson),
      api("/pantau/pantauan").then(readJson), api("/pantau/notifikasi?per_page=50").then(readJson),
    ]);
    summaryHost.replaceChildren(el("div", { class: "grid" },
      el("div", { class: "kpi" }, el("div", { class: "n" }, sum.kasus), el("div", { class: "l" }, "Kasus")),
      el("div", { class: "kpi" }, el("div", { class: "n" }, sum.pantauan), el("div", { class: "l" }, "Pantauan")),
      el("div", { class: "kpi" }, el("div", { class: "n" }, sum.aktif), el("div", { class: "l" }, "Aktif")),
      el("div", { class: "kpi" }, el("div", { class: "n" }, sum.jatuh_tempo), el("div", { class: "l" }, "Jatuh tempo")),
      el("div", { class: "kpi" }, el("div", { class: "n" }, sum.notifikasi_baru), el("div", { class: "l" }, "Notifikasi baru")),
      el("div", { class: "kpi" }, el("div", { class: "n" }, sum.target_diblokir), el("div", { class: "l" }, "Target diblokir"))),
      el("p", { class: "muted" }, sum.catatan));
    caseHost.replaceChildren(table(["#", "Judul", "Status", "Prioritas", "Pantauan", ""],
      cases.items.map((c) => [c.id, c.judul, badge(c.status), c.prioritas,
        c.pantauan_aktif + "/" + c.pantauan,
        el("span", null, ...["terbuka", "dijeda", "diarsipkan"].map((s) =>
          el("button", { class: "ghost", onclick: async () => {
            try { await post("/pantau/kasus/" + c.id + "/status", { status: s }); setStatus("Kasus #" + c.id + ": " + s); await load(); }
            catch (e) { setStatus(e.message, true); }
          } }, s)))]), "Belum ada kasus"));
    const caseOptions = [el("option", { value: "" }, "tanpa kasus"),
      ...cases.items.filter((c) => c.status !== "diarsipkan").map((c) => el("option", { value: String(c.id) }, "#" + c.id + " " + c.judul))];
    const chosen = caseId.value;
    caseId.replaceChildren(...caseOptions);
    caseId.value = chosen;
    watchHost.replaceChildren(table(
      ["#", "Host", "Kasus", "Status", "Blokir resmi", "Interval", "Cek berikut", "Aksi"],
      watches.items.map((w) => [w.id, w.host, w.case_id == null ? "—" : ("#" + w.case_id), badge(w.status),
        w.official_block_status, w.interval_hours + " jam", fmtDate(w.next_check_at),
        el("span", null, ...["aktif", "dijeda", "diarsipkan"].map((s) =>
          el("button", { class: "ghost", onclick: async () => {
            try { await post("/pantau/pantauan/" + w.id + "/status", { status: s }); setStatus("Pantauan #" + w.id + ": " + s); await load(); }
            catch (e) { setStatus(e.message, true); }
          } }, s)))]), "Belum ada pantauan"));
    notifHost.replaceChildren(table(["#", "Level", "Judul", "Pesan", "Status", "Waktu", ""],
      notifs.items.map((n) => [n.id, n.level, n.judul, n.pesan, n.status, fmtDate(n.created_at),
        n.status === "baru" ? el("button", { class: "ghost", onclick: async () => {
          try { await post("/pantau/notifikasi/" + n.id + "/baca", {}); setStatus("Notifikasi #" + n.id + " dibaca."); await load(); }
          catch (e) { setStatus(e.message, true); }
        } }, "Tandai dibaca") : "—"]), "Belum ada notifikasi"));
  }

  const buatKasus = async () => {
    try {
      await post("/pantau/kasus", { judul: judul.value.trim(), deskripsi: deskripsi.value.trim(),
        prioritas: parseInt(prioritas.value, 10) });
      judul.value = ""; deskripsi.value = "";
      setStatus("Kasus dibuat.");
      await load();
    } catch (e) { setStatus(e.message, true); }
  };
  const buatPantauan = async () => {
    const payload = { case_id: caseId.value ? parseInt(caseId.value, 10) : null,
      interval_hours: parseInt(interval.value, 10) || 24, alasan: alasan.value.trim() };
    if (candidateId.value.trim()) payload.candidate_id = parseInt(candidateId.value, 10);
    else payload.host = host.value.trim();
    try {
      const d = await post("/pantau/pantauan", payload);
      candidateId.value = ""; host.value = ""; alasan.value = "";
      setStatus("Pantauan #" + d.id + " dibuat untuk " + d.host + ".");
      await load();
    } catch (e) { setStatus(e.message, true); }
  };
  const jalankan = async () => {
    try {
      const d = await post("/pantau/jalankan", { limit: 50 });
      setStatus("Jatuh tempo: " + d.diperiksa + " diperiksa, " + d.terkunci + " terkunci, " +
        d.notifikasi + " notifikasi.");
      await load();
    } catch (e) { setStatus(e.message, true); }
  };

  app.replaceChildren(el("h1", null, "Pantau — watchlist & kasus"),
    status,
    card("Batas pelaksanaan", el("p", { class: "muted" },
      "Simulasi adalah default. Jadwal hanya menjalankan sumber yang diizinkan; tanpa izin, pemeriksaan dicatat terkunci. Pause/resume/arsip dan notifikasi tercatat audit.")),
    card("Ringkasan", summaryHost),
    card("Buat kasus", el("div", { class: "grid" },
      el("div", null, el("label", null, "Judul"), judul),
      el("div", null, el("label", null, "Prioritas"), prioritas),
      el("div", null, el("label", null, "Deskripsi"), deskripsi)),
      el("button", { style: "margin-top:.5rem", onclick: buatKasus }, "Buat kasus")),
    card("Kasus", caseHost),
    card("Tambah pantauan", el("div", { class: "grid" },
      el("div", null, el("label", null, "Kasus"), caseId),
      el("div", null, el("label", null, "Candidate ID"), candidateId),
      el("div", null, el("label", null, "Host"), host),
      el("div", null, el("label", null, "Interval (jam)"), interval),
      el("div", null, el("label", null, "Alasan"), alasan)),
      el("div", { class: "row", style: "margin-top:.5rem" },
        el("button", { onclick: buatPantauan }, "Tambah pantauan"),
        el("button", { class: "ghost", onclick: jalankan }, "Jalankan yang jatuh tempo"))),
    card("Pantauan", watchHost),
    card("Notifikasi", notifHost));
  try { await load(); } catch (e) { setStatus(e.message, true); }
}

const OPERASI_STAGES = "Rintis → Impor → Saring → Sisir → Nalar → Mata → Jejak → Bukti → Lacak/Jaring → Pantau → Sidik/Tilik → Lapor";

async function pageOperasi(app) {
  const status = el("p", { class: "muted" });
  const listHost = el("div");
  const detailHost = el("div");
  const setStatus = (text, bad) => { status.textContent = text; status.className = bad ? "err" : "muted"; };
  const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) }).then(readJson);
  let selectedId = null;

  const nama = el("input", { placeholder: "Operasi harian" });
  const adapter = el("select", null, el("option", { value: "fixture_domain" }, "fixture_domain (offline)"),
    el("option", { value: "public_mirror" }, "public_mirror (terkunci)"));
  const urls = el("textarea", { placeholder: "URL tambahan, satu per baris (opsional)" });
  const engines = {};
  const engineBoxes = ["rintis", "impor", "pipeline", "mata", "lacak", "pantau"].map((k) => {
    engines[k] = el("input", { type: "checkbox", checked: true });
    return el("label", null, engines[k], " " + k);
  });

  async function loadList() {
    const d = await readJson(await api("/operasi"));
    listHost.replaceChildren(table(["#", "Nama", "Status", "Tahap", "Siklus", "Mulai", ""],
      d.items.map((o) => [o.id, o.nama, badge(o.status), o.current_stage || "—",
        o.checkpoint.siklus || 0, fmtDate(o.started_at),
        el("button", { class: "ghost", onclick: () => showDetail(o.id) }, "Buka")]), "Belum ada operasi"));
  }

  async function showDetail(id) {
    selectedId = id;
    try {
      const d = await readJson(await api("/operasi/" + id));
      const stats = d.stats || {};
      const stageRows = (d.events || []).map((e) => [fmtDate(e.created_at), e.stage, e.status,
        Object.keys(e.detail || {}).length ? JSON.stringify(e.detail) : "—"]);
      detailHost.replaceChildren(el("div", { class: "card" },
        el("h2", null, "Operasi #" + d.id + " — " + d.nama),
        el("p", null, "Status ", badge(d.status), " · tahap ", d.current_stage || "—",
          " · siklus ", d.checkpoint.siklus || 0, d.error ? el("span", { class: "err" }, " · " + d.error) : null),
        el("p", { class: "muted" }, "Satu bank kandidat: " + OPERASI_STAGES),
        el("div", { class: "row" },
          el("button", { onclick: async () => {
            try { const r = await post("/operasi/" + d.id + "/siklus", { siklus: 1 });
              setStatus("Siklus " + r.siklus + " selesai."); await showDetail(d.id); await loadList();
            } catch (e) { setStatus(e.message, true); }
          } }, "Jalankan 1 siklus"),
          ...["berjalan", "dijeda", "dihentikan", "selesai"].map((s) =>
            el("button", { class: "ghost", onclick: async () => {
              try { await post("/operasi/" + d.id + "/status", { status: s });
                setStatus("Status operasi: " + s + "."); await showDetail(d.id); await loadList();
              } catch (e) { setStatus(e.message, true); }
            } }, s))),
        el("h2", null, "Statistik aktual"),
        el("pre", null, JSON.stringify(stats, null, 2)),
        el("h2", null, "Jejak tahap"),
        table(["Waktu", "Tahap", "Status", "Detail"], stageRows, "Belum ada event")));
    } catch (e) { detailHost.replaceChildren(el("p", { class: "err" }, e.message)); }
  }

  const buat = async () => {
    const list = urls.value.split(/\n/).map((s) => s.trim()).filter(Boolean);
    const mesin = {};
    for (const [k, box] of Object.entries(engines)) mesin[k] = box.checked;
    try {
      const d = await post("/operasi", { nama: nama.value.trim() || "Operasi",
        config: { rintis_adapter: adapter.value, impor_urls: list, mesin } });
      nama.value = ""; urls.value = "";
      setStatus("Operasi #" + d.id + " dibuat (draf). Jalankan siklus untuk memproses.");
      await loadList(); await showDetail(d.id);
    } catch (e) { setStatus(e.message, true); }
  };

  app.replaceChildren(el("h1", null, "Operasi — satu pusat kendali"),
    status,
    card("Batas operasi", el("p", { class: "muted" },
      "Operasi memakai bank kandidat, investigasi, bukti, Tilik, dan laporan yang sama. Tidak ada mesin kedua. Mode simulasi tetap default; sumber nyata butuh izin.")),
    card("Buat operasi", el("div", { class: "grid" },
      el("div", null, el("label", null, "Nama"), nama),
      el("div", null, el("label", null, "Adapter Rintis"), adapter)),
      el("label", { style: "margin-top:.5rem" }, "URL impor tambahan"), urls,
      el("div", { class: "row", style: "margin-top:.5rem" }, ...engineBoxes),
      el("button", { style: "margin-top:.5rem", onclick: buat }, "Buat operasi")),
    card("Daftar operasi", listHost),
    detailHost);
  try { await loadList(); } catch (e) { setStatus(e.message, true); }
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
