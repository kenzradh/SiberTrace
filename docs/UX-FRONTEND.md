# Audit frontend SiberTrace

Pembaruan: 2026-11-29. Baseline source: `a98543f2fd38a329c46bf8def64d4dfb91434f58`.

## Route dan kontrak API yang digunakan

| Route UI | API yang dipanggil dari frontend | Modul/akses terkait |
|---|---|---|
| Kendali `/` | `/api/auth/me`, `/api/auth/login`, `/api/auth/logout`, `/api/kendali/summary` | Kendali, Tameng |
| Jelajah `/jelajah` | `/api/jelajah/sources`, `/api/jelajah/candidates`, `/api/jelajah/import`, `/api/jelajah/candidates/{id}` | Jelajah, Saring, Sisir, Jejak, Nalar, Bukti |
| Sidik `/sidik` | `/api/sidik/queue`, `/api/sidik/{id}/claim`, `/api/sidik/{id}/transisi` | Sidik / human review |
| Bukti `/bukti` | `/api/bukti` | Bukti |
| Lapor `/lapor` | `/api/lapor/reports`, `/api/lapor/reports/{id}/export` | Lapor; ekspor manual |
| Rekam `/rekam` | `/api/rekam/audit` | Rekam |
| Tilik `/tilik` | `/api/tilik/records`, `/api/tilik/official/availability`, related record actions | Tilik; status resmi terpisah |
| AI `/ai` | `/api/nalar/providers`, `/api/nalar/routes`, `/api/nalar/pemakaian`, provider/model/playground endpoints | Nalar; provider nyata bukan default |
| Operasi `/operasi` | `/api/operasi`, `/api/operasi/{id}`, cycle/status actions | Operasi |
| Rintis `/rintis` | `/api/rintis/ringkasan`, `/api/rintis/adapters`, `/api/rintis/domains`, `/api/rintis/runs`, `/api/rintis/run` | Rintis; sumber publik tetap terkunci sesuai izin |
| Lacak `/lacak` | `/api/lacak/ringkasan`, `/api/lacak/relations`, `/api/lacak/graph`, analysis/review actions | Lacak, Jaring |
| Pantau `/pantau` | `/api/pantau/ringkasan`, `/api/pantau/kasus`, `/api/pantau/pantauan`, `/api/pantau/notifikasi` | Pantau |

Endpoint di atas dibaca dari `frontend/app.js`, `frontend/pages-ops.js` jika tersedia pada baseline integrasi, dan router FastAPI di source. Tidak ada route/API backend yang diubah atau diasumsikan. Konfirmasi kontrak ATLAS belum tercatat.

**13 modul inti:** Kendali, Jelajah, Saring, Sisir, Jejak, Nalar, Mata, Jaring, Sidik, Bukti, Lapor, Tameng, Rekam. UI punya 12 route; modul pipeline (Saring/Sisir/Jejak/Mata) dan keamanan (Tameng) dicapai melalui alur lain, bukan halaman sendiri. Operasi/Rintis/Lacak/Pantau/Tilik adalah lapisan operasional tambahan.

## Temuan audit awal

- `frontend/app.js` adalah SPA satu file. Baseline Main mengandung routing, API fetch, shared DOM helpers, state user, tabel, dan page renderers; pemisahan `frontend/pages-ops.js` sudah ada di referensi integrasi `06131d8`, tidak disalin ke main.
- Render data menggunakan DOM node/text; audit statis awal tidak menemukan `innerHTML`, `eval`, atau `localStorage` di frontend.
- Desain awal CSS belum memiliki skala spacing/radius/surface dan belum mengatur fokus keyboard eksplisit. Tabel bisa scroll horizontal tetapi wrapper tidak fokus keyboard/bernama.
- Render SPA menandai route aktif dengan class saja sebelum perubahan ini. Loading/error memerlukan status yang dapat diumumkan.
- Ringkasan Kendali memakai data API aktual; belum ada kontrak telemetry GPU, thermal, worker, PSS, atau engine availability yang boleh ditampilkan.

## Foundation RUANG

Perubahan lokal di branch `agent-06/ruang`: token CSS ringan, focus-visible, skip link, label nav, status `aria-current`, tabel region yang fokus-scroll, semantic column headers, loading/error live semantics, reduced motion/forced colors, rules layout mobile, focus ke H1 setelah route render, abort khusus GET page requests, staging render per-route, dan polling Kendali single-instance saat terlihat/aktif. Bukti source: `api()` memasang AbortSignal hanya bila method GET; seluruh POST/DELETE lewat `...opts` tanpa signal route, jadi browser navigation tidak mengirim pembatalan untuk mutasi yang server mungkin sudah menerima. Ini bukan bukti runtime status mutasi. Tidak menambah dependency atau mengubah API.

## Baseline dan pengukuran

- Runtime yang tersedia: Python 3.14.10, Node 24.21.0, `/usr/bin/chromium` (versi Chromium dicatat saat slot browser tersedia).
- Existing browser test: `python -m sibertrace.tests.run_browser_smoke` memakai Chromium CDP + Node built-in WebSocket, fixture lokal/offline. Snapshot sebelum perubahan: smoke pernah PASS untuk login, 12 route, alur provider mock, Tilik lock, dan literal payload DOM; bukan angka benchmark.
- Baseline asset source: `frontend/app.js` 73,534 byte; `frontend/styles.css` 3,326 byte; `frontend/index.html` 1,109 byte. Angka ini source bytes, bukan transfer gzip/network.
- Initial/cold load, warm navigation, request count, heap, Long Tasks, DOM count, table/graph time: **belum diukur**. Catat pada slot HEAVY; jangan simpulkan peningkatan performa dari perubahan baris/ukuran source.
- Queue dan dependensi resource: `.agent/coordinator/RUANG-RESOURCE-QUEUE.md`. Browser smoke/responsive verification menunggu kapasitas MEDIUM; browser performance benchmark dan full pytest menunggu exclusive HEAVY lock.

## Residual

- Lifecycle request/polling dan API cancellation boundary baru lulus static contract test (`sibertrace/tests/frontend_contract.test.mjs`); browser verification belum dilakukan. GET cancellation tidak membatalkan request mutasi; render DOM staging mencegah hasil halaman basi masuk ke DOM. Server-side operation cancellation/status tetap bergantung pada endpoint dan tidak disamakan dengan browser abort.
- Browser E2E serta screenshot before/after belum dijalankan setelah perubahan karena slot MEDIUM belum tersedia.
- Contrast belum diverifikasi melalui alat browser, screen reader belum diuji; ini bukan klaim WCAG conformance.
- UI tetap satu `app.js` pada baseline Main. Refactor modular menunggu branch integrasi/ATLAS.
