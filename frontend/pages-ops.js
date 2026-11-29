// Halaman operasi Rintis/Lacak/Pantau/Operasi. Dimuat sebelum app.js.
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
