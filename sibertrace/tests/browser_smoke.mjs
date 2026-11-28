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
for (const route of ["/", "/jelajah", "/sidik", "/bukti", "/lapor", "/rekam"]) {
  await evaluate(`location.hash=${JSON.stringify(route)}`);
  await new Promise(resolve => setTimeout(resolve, 200));
  assert(await evaluate(`document.body.innerText.length > 100`), route);
  assert(await evaluate(`!document.body.innerText.includes('Gagal memuat:')`), route);
}
assert(await evaluate(`(async () => {
  const url='https://browser-smoke-fixture.example/';
  const response=await fetch('/api/jelajah/import',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({urls:[url]})});
  const result=await response.json();
  return response.ok && result.hasil[0].url===url && ['dibuat','duplikat'].includes(result.hasil[0].status);
})()`), 'browser import');
assert(await evaluate(`(() => {
  window.__smokeXss = false;
  const payload = '<img src=x onerror="window.__smokeXss=true">';
  const node = el('div', null, payload);
  document.body.append(node);
  return node.textContent === payload && node.children.length === 0 && !window.__smokeXss;
})()`), "unsafe DOM rendering");
console.log("browser login, six routes, literal DOM payload: PASS");
socket.close();
