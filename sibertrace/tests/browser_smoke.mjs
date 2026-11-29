// Run inside offline sandbox with app on 127.0.0.1:8765 and Chromium CDP on 9222.
import assert from "node:assert/strict";
const target = await (await fetch("http://127.0.0.1:9222/json/new?http://127.0.0.1:8765/", {method: "PUT"})).json();
const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
let sequence = 0;
const pending = new Map();
socket.onmessage = ({data}) => {
  const response = JSON.parse(data);
  const waiter = pending.get(response.id);
  if (waiter) {
    pending.delete(response.id);
    response.error ? waiter.reject(response.error) : waiter.resolve(response.result);
  }
};
function command(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++sequence;
    pending.set(id, {resolve, reject});
    socket.send(JSON.stringify({id, method, params}));
  });
}
async function evaluate(expression) {
  const response = await command("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true});
  assert(!response.exceptionDetails, JSON.stringify(response.exceptionDetails));
  return response.result.value;
}
await command("Runtime.enable");
await command("Page.enable");
await command("Network.clearBrowserCookies");
await command("Page.navigate", {url: "http://127.0.0.1:8765/"});
await evaluate(`new Promise(resolve => {
  const check = () => document.querySelector('#u') ? resolve(true) : setTimeout(check, 50);
  check();
})`);
const password = process.env.SMOKE_PASSWORD;
assert(password, "fixture password required");
const login = await evaluate(`(async () => {
  const response = await fetch('/api/auth/login', {method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({username:'admin',password:${JSON.stringify(password)}})});
  if (!response.ok) return false;
  location.reload(); return true;
})()`);
assert(login, "login failed");
// Navigation reload creates a new execution context; wait for document readiness through CDP.
await new Promise(resolve => setTimeout(resolve, 500));
assert(await evaluate(`new Promise(resolve => {
  const check = () => document.querySelector('nav') ? resolve(true) : setTimeout(check,50);
  check();
})`));
for (const route of ["/", "/operasi", "/rintis", "/lacak", "/pantau", "/jelajah",
                     "/sidik", "/bukti", "/lapor", "/tilik", "/ai", "/rekam"]) {
  await evaluate(`location.hash=${JSON.stringify(route)}`);
  await new Promise(resolve => setTimeout(resolve, 300));
  assert(await evaluate(`document.body.innerText.length > 100`), route);
  assert(await evaluate(`!document.body.innerText.includes('Gagal memuat:')`), route);
}
for (const [route, heading] of [["/operasi", "Operasi — satu pusat kendali"],
  ["/rintis", "Rintis — penemuan domain"], ["/lacak", "Lacak — korelasi & Jaring"],
  ["/pantau", "Pantau — watchlist & kasus"]]) {
  await evaluate(`location.hash=${JSON.stringify(route)}`);
  await waitFor(`document.body.innerText.includes(${JSON.stringify(heading)})`, heading);
}
async function waitFor(expression, label, timeout = 8000) {
  const started = Date.now();
  while (Date.now() - started < timeout) {
    if (await evaluate(expression)) return;
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  throw new Error("timeout menunggu " + label + ": " + await evaluate(`document.body.innerText.slice(-800)`));
}
async function clickInRow(text, label) {
  return evaluate(`(() => {
    const row = [...document.querySelectorAll('tr')].find(r => r.innerText.includes(${JSON.stringify(text)}));
    if (!row) return false;
    const button = [...row.querySelectorAll('button')].find(b => b.textContent.trim() === ${JSON.stringify(label)});
    if (!button) return false;
    button.click(); return true;
  })()`);
}
await evaluate(`location.hash="/ai"`);
await waitFor(`!!document.querySelector('#ai-nama')`, "form provider");
assert(await evaluate(`(() => {
  const set = (id, value) => { const n = document.querySelector(id); if (!n) return false; n.value = value; return true; };
  return set('#ai-nama', 'Browser Gateway') && set('#ai-slug', 'browser-gateway')
    && set('#ai-endpoint', 'https://browser-fixture.example/v1')
    && set('#ai-key', 'sk-browser-secret') && set('#ai-model', 'simulasi-ringan')
    && set('#ai-env', '');
})()`), "isi form provider");
await evaluate(`document.querySelector('#ai-save').click()`);
await waitFor(`document.body.innerText.includes('Browser Gateway')`, "provider tersimpan");
assert(await evaluate(`(() => {
  const row = [...document.querySelectorAll('tr')].find(r => r.innerText.includes('Browser Gateway'));
  const button = row && [...row.querySelectorAll('button')].find(b => b.textContent.trim() === 'Kelola');
  if (!button) return false;
  button.click(); return true;
})()`), "buka kelola provider");
await waitFor(`document.body.textContent.includes('Kelola penyedia: Browser Gateway')`, "panel kelola");
assert(await evaluate(`(() => {
  const button = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Impor model');
  if (!button) return false;
  button.click(); return true;
})()`), "impor model");
await waitFor(`document.body.innerText.includes('simulasi-ringan')`, "katalog mock");
assert(await evaluate(`(() => {
  const button = [...document.querySelectorAll('button')].find(b => b.textContent.includes('Jadikan default'));
  if (!button) return false;
  button.click(); return true;
})()`), "pilih model default");
await waitFor(`document.body.textContent.includes('Model default diganti tanpa restart')`, "default tersimpan");
assert(await evaluate(`(() => {
  const button = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Uji koneksi');
  if (!button) return false;
  button.click(); return true;
})()`), "uji koneksi");
await waitFor(`document.body.textContent.includes('Uji koneksi: mock')`, "uji koneksi mock");
assert(await evaluate(`(() => {
  const button = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Simpan perubahan');
  if (!button) return false;
  button.click(); return true;
})()`), "simpan perubahan");
await waitFor(`document.body.textContent.includes('Perubahan provider disimpan')`, "simpan provider");
assert(await evaluate(`(() => {
  const dump = JSON.stringify({ ...localStorage });
  return !dump.includes('sk-browser-secret') && !document.body.innerText.includes('sk-browser-secret')
    && document.querySelector('#ai-key').value === '' && !dump.includes('Browser Gateway');
})()`), "API key tidak bocor ke storage/DOM");
const aiState = await evaluate(`(async () => {
  const providers = await (await fetch('/api/nalar/providers')).json();
  const provider = providers.providers.find(p => p.slug === 'browser-gateway');
  if (!provider) return null;
  const models = await (await fetch('/api/nalar/providers/' + provider.id + '/models')).json();
  const chosen = models.items.find(m => m.default);
  return { providerDefault: provider.default, model: chosen && chosen.model_id, count: models.items.length };
})()`);
assert.equal(aiState.providerDefault, true);
assert.equal(aiState.model, "simulasi-ringan");
assert(aiState.count >= 3);
assert(await evaluate(`(async () => {
  const url='https://browser-smoke-fixture.example/';
  const response=await fetch('/api/jelajah/import',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({urls:[url]})});
  const result=await response.json();
  return response.ok && result.hasil[0].url===url && ['dibuat','duplikat'].includes(result.hasil[0].status);
})()`), 'browser import');
const newUrl = "https://browser-e2e-baru.example/";
const newDisplayUrl = newUrl.slice(0, -1);
await evaluate(`location.hash="/jelajah"`);
await waitFor(`!!document.querySelector('textarea')`, "fixture import form");
assert(await evaluate(`(() => {
  const area = document.querySelector('textarea');
  const button = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Impor');
  if (!area || !button) return false;
  area.value = ${JSON.stringify(newUrl)};
  button.click(); return true;
})()`), "import new E2E candidate");
await waitFor(`document.body.innerText.includes('dibuat: 1')`, "new candidate import count");
assert(await evaluate(`document.body.innerText.includes('duplikat: 0')`), "new URL not duplicate");
const newId = await evaluate(`(async () => {
  const data = await (await fetch('/api/jelajah/candidates?q=browser-e2e-baru&per_page=30')).json();
  const candidate = data.items.find(c => c.url === ${JSON.stringify(newUrl)} || c.url === ${JSON.stringify(newUrl.slice(0,-1))});
  return candidate ? candidate.id : null;
})()`);
assert(newId, "new candidate ID");
assert.equal((await evaluate(`(async () => {
  const r = await fetch('/api/jelajah/candidates/' + ${newId} + '/pipeline', {method:'POST'});
  return r.status;
})()`)), 200);
for (let i = 0; i < 8; i++) await evaluate(`fetch('/api/pipeline/process', {method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})`);
const evidenceId = await evaluate(`(async () => {
  const data = await (await fetch('/api/jelajah/candidates/' + ${newId})).json();
  return data.evidence.find(item => item.jenis === 'teks')?.id ?? null;
})()`);
assert(evidenceId, 'pipeline should create text evidence');
assert.equal(await evaluate(`(async () => {
  const response = await fetch('/api/bukti/' + ${evidenceId} + '/verify', {method: 'POST'});
  return response.status;
})()`), 200, 'verify generated local evidence');
await evaluate(`location.hash="/jelajah"`);
await waitFor(`!![...document.querySelectorAll('tr')].find(r => r.innerText.includes(${JSON.stringify(newDisplayUrl)}))`, "new candidate row");
assert(await clickInRow(newDisplayUrl, "Periksa"), "open new candidate detail");
await waitFor(`document.body.textContent.includes('Konten terperiksa')`, "new candidate inspected content");
assert(await evaluate(`document.body.textContent.includes('Bukti')`), "new candidate evidence");
await evaluate(`location.hash="/sidik"`);
await waitFor(`!![...document.querySelectorAll('tr')].find(r => r.innerText.includes(${JSON.stringify(newDisplayUrl)}))`, "new candidate review row");
assert(await clickInRow(newDisplayUrl, "Periksa"), "open new candidate review");
await waitFor(`document.body.textContent.includes('Keputusan reviewer')`, "new candidate review panel");
assert(await evaluate(`(() => {
  const button = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Klaim kandidat');
  if (!button) return false;
  button.click(); return true;
})()`), "claim new candidate");
await waitFor(`!![...document.querySelectorAll('tr')].find(r => r.innerText.includes(${JSON.stringify(newDisplayUrl)}) && r.innerText.includes('hingga'))`, "new candidate claim");
for (const status of ["sedang_dianalisis", "menunggu_validasi_manusia", "disetujui_dilaporkan"]) {
  await waitFor(`!![...document.querySelectorAll('tr')].find(r => r.innerText.includes(${JSON.stringify(newDisplayUrl)}))`, "new candidate row for " + status);
  assert(await clickInRow(newDisplayUrl, "Periksa"), "open review for " + status);
  await waitFor(`document.body.textContent.includes('Keputusan reviewer')`, "review panel " + status);
  assert(await evaluate(`(() => {
    const select = document.querySelector('select');
    const button = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Simpan keputusan');
    if (!select || !button) return false;
    select.value = ${JSON.stringify(status)};
    button.click(); return true;
  })()`), "save review " + status);
  await waitFor(`(async () => {
    const data = await (await fetch('/api/jelajah/candidates/' + ${newId})).json();
    return data.candidate && data.candidate.status === ${JSON.stringify(status)};
  })()`, "new candidate status " + status);
  await waitFor(`document.body.textContent.includes('Antrean review') && !document.body.textContent.includes('Keputusan reviewer')`, "review queue refresh " + status);
}
assert(await evaluate(`(() => {
  window.__smokeXss = false;
  const payload = '<img src=x onerror="window.__smokeXss=true">';
  const node = el('div', null, payload);
  document.body.append(node);
  return node.textContent === payload && node.children.length === 0 && !window.__smokeXss;
})()`), "unsafe DOM rendering");
await evaluate(`location.hash="/tilik"`);
await waitFor(`[...document.querySelectorAll('button')].some(b => b.textContent.trim() === 'Detail')`, "tombol detail Tilik");
assert(await evaluate(`(() => {
  const button = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Detail');
  if (!button) return false;
  button.click(); return true;
})()`), "buka detail Tilik");
await waitFor(`document.body.textContent.includes('Detail Tilik #')`, "panel detail Tilik");
assert(await evaluate(`(() => {
  const button = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Periksa API resmi');
  return !!button && button.disabled && document.body.textContent.includes('Nonaktif:');
})()`), "API resmi terkunci dengan alasan");

// Verify duplicate detection independently of new-candidate E2E.
const fixtureUrl = "https://gamblax.co.id";
await evaluate(`location.hash="/jelajah"`);
await waitFor(`!!document.querySelector('textarea') && !!document.querySelector('select')`, "form impor");
assert(await evaluate(`(() => {
  const area = document.querySelector('textarea');
  const select = document.querySelector('select');
  const option = [...select.options].find(o => o.textContent.startsWith('fixture'));
  if (!area || !option) return false;
  select.value = option.value;
  area.value = ${JSON.stringify(fixtureUrl)};
  return true;
})()`), "isi form impor");
assert(await evaluate(`(() => {
  const button = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Impor');
  if (!button) return false;
  button.click(); return true;
})()`), "klik impor");
await waitFor(`document.body.innerText.includes('dibuat:')`, "hasil impor");
assert(await evaluate(`document.body.innerText.includes('duplikat: 1')`), "impor mendeteksi duplikat seed");
await evaluate(`location.hash="/lapor"`);
await waitFor(`!!document.querySelector('input[placeholder="Draf laporan 24 jam"]')`, "form laporan");
assert(await evaluate(`(() => {
  const title = document.querySelector('input[placeholder="Draf laporan 24 jam"]');
  const ids = [...document.querySelectorAll('input')].find(i => i.placeholder === '1,2,3');
  const button = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Buat draf');
  if (!title || !ids || !button) return false;
  title.value = 'Draf E2E';
  ids.value = String(${newId});
  button.click(); return true;
})()`), "buat draf laporan");
await waitFor(`document.body.innerText.includes('Draf E2E') && document.body.innerText.includes('ekspor txt')`, "draf laporan tampil");
await waitFor(`document.body.innerText.includes('Draf E2E') && document.body.innerText.includes('ekspor txt')`, "draf laporan tampil");
const exported = await evaluate(`(async () => {
  const list = await (await fetch('/api/lapor/reports')).json();
  const report = list.items.find(r => r.judul === 'Draf E2E');
  if (!report) return null;
  const response = await fetch('/api/lapor/reports/' + report.id + '/export?format=json');
  const body = await response.json();
  return { status: response.status, urls: body.items.map(i => i.url), id: report.id };
})()`);
assert(exported, "laporan E2E tidak ditemukan");
assert.equal(exported.status, 200);
assert(exported.urls.includes(newDisplayUrl), "URL kandidat baru tidak ada di ekspor");
await evaluate(`location.hash="/"`);
await waitFor(`document.body.innerText.includes('Poin resmi')`, "ringkasan kompetisi");
assert(await evaluate(`document.body.innerText.includes('BELUM DIKETAHUI (hanya dari panitia)')`), "poin resmi tidak diklaim");
console.log("browser E2E new candidate import -> pipeline -> review -> draft -> export: PASS");
console.log("browser login, twelve routes, AI provider mock flow, Tilik lock notice, literal DOM payload: PASS");
socket.close();
