'use strict';
/* Công cụ tính toán — số dư cuối buổi, âm/dương, chốt buổi, tổng tuần.
 * Vanilla JS, không build. Toàn bộ dữ liệu nằm trên server (/api/state); client giữ một bản
 * trong S.data, sửa trực tiếp khi nhập số rồi tự lưu (debounce) lên server, từng người một.
 * Máy khác sửa thì server báo qua luồng SSE /api/events; client lấy lại state rồi gộp với phần
 * mình chưa lưu xong (applyState), không làm mất ô đang gõ. */

/* ================================================================ utils */

const $ = (sel, root = document) => root.querySelector(sel);
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ESC[c]);
const MINUS = '−';
const fmt = (n) => Math.abs(n).toLocaleString('vi-VN');
const signed = (n) => (n > 0 ? '+' : n < 0 ? MINUS : '') + fmt(n);
const tone = (n) => (n > 0 ? 'pos' : n < 0 ? 'neg' : 'zero');
const pad2 = (n) => String(n).padStart(2, '0');
const WEEKDAYS = ['Chủ nhật', 'Thứ hai', 'Thứ ba', 'Thứ tư', 'Thứ năm', 'Thứ sáu', 'Thứ bảy'];
const dm = (d) => `${pad2(d.getDate())}/${pad2(d.getMonth() + 1)}`;
const ymd = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
const hm = (d) => `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
const dateLong = (iso) => {
  const d = new Date(iso);
  return `${WEEKDAYS[d.getDay()]}, ${dm(d)}/${d.getFullYear()}`;
};
const casefold = (s) => s.normalize('NFC').toLocaleLowerCase('vi');
// Tìm không dấu: "phu" khớp "Phú", "duc" khớp "Đức".
const fold = (s) => casefold(s).normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/đ/g, 'd');
const digits = (s) => String(s).replace(/\D/g, '');

const svg = (p) =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
const I = {
  plus: svg('<path d="M12 5v14M5 12h14"/>'),
  more: svg('<circle cx="5" cy="12" r="1.3" fill="currentColor"/><circle cx="12" cy="12" r="1.3" fill="currentColor"/><circle cx="19" cy="12" r="1.3" fill="currentColor"/>'),
  x: svg('<path d="M17 7 7 17M7 7l10 10"/>'),
  chev: svg('<path d="m9 6 6 6-6 6"/>'),
  back: svg('<path d="m15 6-6 6 6 6"/>'),
  down: svg('<path d="m6 9 6 6 6-6"/>'),
  check: svg('<path d="m5 12.5 4.5 4.5L19 7.5"/>'),
  camera: svg('<path d="M4 8.5A2.5 2.5 0 0 1 6.5 6h1.8l1.4-2h4.6l1.4 2h1.8A2.5 2.5 0 0 1 20 8.5v9a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 17.5z"/><circle cx="12" cy="12.5" r="3.5"/>'),
  lock: svg('<rect x="4.5" y="10.5" width="15" height="10" rx="2.5"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>'),
  userPlus: svg('<path d="M15 20v-1.5a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4V20"/><circle cx="8.5" cy="7.5" r="3.5"/><path d="M19 8v6M22 11h-6"/>'),
  share: svg('<path d="M12 3v12"/><path d="m7.5 7.5 4.5-4.5 4.5 4.5"/><path d="M5 12v6.5A2.5 2.5 0 0 0 7.5 21h9a2.5 2.5 0 0 0 2.5-2.5V12"/>'),
  coins: svg('<ellipse cx="9" cy="6.5" rx="6" ry="2.8"/><path d="M3 6.5v4c0 1.5 2.7 2.8 6 2.8s6-1.3 6-2.8v-4"/><path d="M3 10.5v4c0 1.5 2.7 2.8 6 2.8.9 0 1.8-.1 2.5-.3"/><ellipse cx="17" cy="14.5" rx="4" ry="2"/><path d="M13 14.5v3.5c0 1.1 1.8 2 4 2s4-.9 4-2v-3.5"/>'),
  tabSession: svg('<rect x="3" y="3.5" width="18" height="17" rx="4"/><path d="M7.5 9h9M7.5 13h5.5M7.5 17h3"/>'),
  tabHistory: svg('<path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1L3.5 8.5"/><path d="M3.5 4v4.5H8"/><path d="M12 7.5V12l3 2"/>'),
  tabWeek: svg('<rect x="3" y="4.5" width="18" height="16.5" rx="4"/><path d="M3 9.5h18M8 2.5v4M16 2.5v4"/><path d="M7.5 13.5h2M11 13.5h2M14.5 13.5h2M7.5 17h2M11 17h2"/>'),
  tabPlayers: svg('<path d="M16 20v-1.5a4 4 0 0 0-4-4H6.5a4 4 0 0 0-4 4V20"/><circle cx="9.2" cy="7.5" r="3.6"/><path d="M21.5 20v-1.5a4 4 0 0 0-3-3.9M15.5 4.1a3.6 3.6 0 0 1 0 6.8"/>'),
};

// Màu chip sòng bài: mỗi người một màu cố định theo tên.
const CHIP_COLORS = ['#b8323a', '#2f5da8', '#1d1d1f', '#6b3fa0', '#c4671b', '#0f7c8c', '#8a2252', '#3d7a2e'];
function chipColor(name) {
  let h = 7;
  for (const ch of casefold(name)) h = (h * 31 + ch.codePointAt(0)) >>> 0;
  return CHIP_COLORS[h % CHIP_COLORS.length];
}
const avatar = (name, cls = '') =>
  `<div class="avatar ${cls}" style="--c:${chipColor(name)}">${esc([...name.trim()][0] || '?')}</div>`;
const evidenceUrl = (ev) => `/api/evidence/${encodeURIComponent(ev.file)}`;
/** Avatar trong buổi: có ảnh evidence thì ảnh hiện mờ trong avatar, bấm để xem hoặc chụp lại. */
function evAvatar(s, pid, name, cls = '') {
  const ev = evidenceOf(s, pid);
  const canShoot = canEditSession(s);
  if (!ev && !canShoot) return avatar(name, cls);
  const label = ev ? `Xem ảnh cashout của ${esc(name)}` : `Chụp ảnh cashout của ${esc(name)}`;
  return `<button class="avatar-btn ${ev ? 'has-photo' : ''}" data-action="evidence" data-pid="${pid}" aria-label="${label}">
    ${ev ? `<div class="avatar ${cls} photo" style="--c:${chipColor(name)}"><img alt="" loading="lazy" src="${evidenceUrl(ev)}"><span>${esc([...name.trim()][0] || '?')}</span></div>` : avatar(name, cls)}
    ${ev ? '' : `<span class="cam">${I.camera}</span>`}</button>`;
}

/* ================================================================ state */

const S = {
  data: null,          // {settings:{unit}, players:[], sessions:[]}
  loadError: null,
  tab: localStorage.getItem('calc.tab') || 'session',
  viewId: null,        // buổi đang xem ở tab "Buổi"; null = buổi đang mở mới nhất
  justPaid: null,       // người vừa được tick: nút "nảy" một lần ở lần render kế tiếp
  paidOrder: new Map(), // ymd tuần → Set người đã thanh toán lúc mở trang, để sắp thứ tự hàng
  weekKey: null,       // tuần đang xem ở tab "Theo tuần" (ymd thứ hai); null = tuần này
  animate: true,       // chỉ chạy animation vào màn khi đổi tab/đổi buổi, không phải mỗi lần render lại
};
const TAB_KEYS = ['session', 'history', 'weeks', 'players', 'fund']; // fund: trang Quỹ, mở từ tab Theo tuần
// URL #weeks mở thẳng tab đó; #session-12 mở buổi số 12.
{
  const [tab, id] = location.hash.slice(1).split('-');
  if (TAB_KEYS.includes(tab)) S.tab = tab;
  if (tab === 'session' && +id) S.viewId = +id;
}
if (!TAB_KEYS.includes(S.tab)) S.tab = 'session';

const sessionById = (id) => S.data.sessions.find((s) => s.id === id);
const playerById = (id) => S.data.players.find((p) => p.id === id);
const pname = (id) => playerById(id)?.name ?? '?';
const openSessions = () => S.data.sessions.filter((s) => !s.closed_at);

function currentSession() {
  if (S.viewId != null) {
    const s = sessionById(S.viewId);
    if (s) return s;
    S.viewId = null;
  }
  return openSessions()[0] || null;
}

/** Số liệu của một buổi. net = dư cuối − giá VIP × số VIP − phần lệch được chia khi ép chốt. */
function calc(s) {
  let pos = 0, neg = 0, vip = 0, returned = 0, entered = 0;
  const rows = s.entries.map((e) => {
    const has = e.balance != null;
    const net = has ? e.balance - s.unit * e.vip - (e.adjust || 0) : null;
    vip += e.vip;
    if (has) {
      entered++;
      returned += e.balance;
      if (net > 0) pos += net;
      else neg += net;
    }
    return { ...e, net, name: pname(e.player_id) };
  });
  const n = rows.length;
  return { rows, pos, neg, diff: pos + neg, vip, cost: vip * s.unit, returned, entered, n, complete: n > 0 && entered === n };
}

/** Chia độ lệch cho người dương theo tỉ lệ số thắng, mọi phần là bội của 5 (giống split_diff trong server.py).
 *  Bị trừ: không ai quá số mình thắng, người thắng ít nhất (khi còn người thắng nhiều hơn) tối đa 1/5 số thắng;
 *  phần vượt trần chia tiếp theo tỉ lệ cho người còn lại, không hết thì để nguyên là lệch.
 *  Trả về [{ name, amt }], amt > 0 là bị trừ, amt < 0 là được cộng. */
function splitDiff(rows, diff) {
  const winners = rows.filter((r) => r.net > 0).sort((a, b) => b.net - a.net);
  if (!winners.length || !diff) return [];
  const sign = Math.sign(diff);
  const units = Math.floor((Math.abs(diff) + 2) / 5);
  if (!units) return [];
  const k = winners.length, lo = winners[k - 1].net, hi = winners[0].net;
  const caps = winners.map((r) => (sign < 0 ? units : r.net === lo && lo < hi ? Math.floor(r.net / 25) : Math.floor(r.net / 5)));
  const alloc = Array(k).fill(0), rems = Array(k).fill(0), active = new Set(winners.keys());
  let left = units;
  while (active.size && left) {
    const total = [...active].reduce((t, i) => t + winners[i].net, 0);
    const over = [...active].filter((i) => left * winners[i].net > caps[i] * total);
    if (over.length) {
      for (const i of over) { alloc[i] = caps[i]; left -= caps[i]; active.delete(i); }
      continue;
    }
    for (const i of active) { alloc[i] = Math.floor((left * winners[i].net) / total); rems[i] = (left * winners[i].net) % total; }
    left -= [...active].reduce((t, i) => t + alloc[i], 0);
    break;
  }
  const order = [...winners.keys()].sort((i, j) => rems[j] - rems[i] || i - j);
  while (left) {
    let given = false;
    for (const i of order) {
      if (left && alloc[i] < caps[i]) { alloc[i]++; left--; given = true; }
    }
    if (!given) break;
  }
  return winners.map((r, i) => ({ player_id: r.player_id, name: r.name, amt: sign * alloc[i] * 5 })).filter((x) => x.amt);
}

/** Ghi chú phần lệch của một người: "trừ lệch 5" / "cộng lệch 5". */
const adjustText = (adj) => (adj > 0 ? `trừ lệch ${fmt(adj)}` : `cộng lệch ${fmt(-adj)}`);

/** "Trưa DD/MM" nếu tạo trong 11:00–13:59, "Chiều DD/MM" nếu từ 18:00, còn lại "Buổi DD/MM". */
function defaultSessionName(d = new Date()) {
  const h = d.getHours();
  const base = `${h >= 11 && h < 14 ? 'Trưa' : h >= 18 ? 'Chiều' : 'Buổi'} ${dm(d)}`;
  const today = ymd(d);
  const taken = new Set(S.data.sessions.filter((s) => ymd(new Date(s.created_at)) === today).map((s) => s.name));
  if (!taken.has(base)) return base;
  for (let i = 2; ; i++) if (!taken.has(`${base} (${i})`)) return `${base} (${i})`;
}

function weekStart(d) {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); // tuần bắt đầu thứ hai
  return x;
}

/** Nhóm buổi theo tuần (thứ hai → chủ nhật), tuần mới nhất trước. */
function groupWeeks(sessions) {
  const map = new Map();
  for (const s of sessions) {
    const start = weekStart(new Date(s.created_at));
    const key = ymd(start);
    if (!map.has(key)) map.set(key, { key, start, sessions: [] });
    map.get(key).sessions.push(s);
  }
  return [...map.values()].sort((a, b) => b.start - a.start);
}

/** Chỉ xem lại được tối đa 2 tháng: thứ hai của tuần chứa ngày cách đây 2 tháng. */
function minWeekStart() {
  const d = new Date();
  d.setMonth(d.getMonth() - 2);
  return weekStart(d);
}

function weekLabel(w) {
  const end = new Date(w.start);
  end.setDate(end.getDate() + 6);
  const range = `${dm(w.start)} – ${dm(end)}`;
  const thisWeek = weekStart(new Date());
  const lastWeek = new Date(thisWeek);
  lastWeek.setDate(lastWeek.getDate() - 7);
  if (w.key === ymd(thisWeek)) return { title: 'Tuần này', sub: range };
  if (w.key === ymd(lastWeek)) return { title: 'Tuần trước', sub: range };
  const year = w.start.getFullYear() !== thisWeek.getFullYear() ? String(w.start.getFullYear()) : '';
  return { title: `Tuần ${range}`, sub: year };
}

/** Các lần chuyển số dư của một tuần (key = ymd thứ hai). */
const weekTransfers = (key) => (S.data.transfers || []).filter((t) => t.week === key);
/** Phần quỹ của một người dương: rate% số thắng, làm tròn LÊN tới bội của 5, không quá số thắng
 *  (giống fund_fee trong server.py). */
const fundFee = (net, rate) => (net > 0 && rate > 0 ? Math.min(net, Math.floor((net * rate + 499) / 500) * 5) : 0);
/** Trạng thái chốt của một tuần: { week, closed_at, rate, reopened } hoặc null nếu chưa từng chốt. */
const weekState = (key) => (S.data.weeks || []).find((x) => x.week === key) || null;
const weekIsClosed = (key) => !!weekState(key)?.closed_at;
/** Quỹ đã thu của một tuần đã chốt: Map player_id → số đóng. */
const weekFund = (key) => new Map((S.data.fund || []).filter((f) => f.kind === 'in' && f.week === key).map((f) => [f.player_id, f.amount]));
const fundTotals = () => {
  let inn = 0, out = 0;
  for (const f of S.data.fund || []) if (f.kind === 'in') inn += f.amount; else out += f.amount;
  return { inn, out, balance: inn - out };
};
const FUND_CATS = { reward: 'Phần thưởng', supply: 'Vật dụng', other: 'Khác' };
/** Chủ nhật cuối tuần (key = ymd thứ hai). */
const weekEnd = (key) => { const d = new Date(`${key}T00:00:00`); d.setDate(d.getDate() + 6); return d; };

/** Những người đã thanh toán xong trong tuần: Map player_id → paid_at. */
const weekPaid = (key) => new Map((S.data.paid || []).filter((x) => x.week === key).map((x) => [x.player_id, x.paid_at]));

/** Tổng của các buổi ĐÃ CHỐT trong tuần, và tổng theo từng người.
 *  Mỗi người: base = tổng các buổi, moved = nhận − chuyển đi, net = base + moved. */
function weekTotals(sessions, transfers = []) {
  let pos = 0, neg = 0, count = 0;
  const per = new Map();
  for (const s of sessions) {
    if (!s.closed_at) continue;
    count++;
    const c = calc(s);
    pos += c.pos;
    neg += c.neg;
    for (const r of c.rows) {
      if (r.net == null) continue;
      const p = per.get(r.player_id) || { id: r.player_id, name: r.name, base: 0, moved: 0, count: 0 };
      p.base += r.net;
      p.count++;
      per.set(r.player_id, p);
    }
  }
  for (const t of transfers) {
    for (const [pid, d] of [[t.from, -t.amount], [t.to, t.amount]]) {
      const p = per.get(pid) || { id: pid, name: pname(pid), base: 0, moved: 0, count: 0 };
      p.moved += d;
      per.set(pid, p);
    }
  }
  const players = [...per.values()].map((p) => ({ ...p, net: p.base + p.moved })).sort((a, b) => b.net - a.net);
  return { pos, neg, diff: pos + neg, count, players };
}

function playCounts() {
  const m = new Map();
  for (const s of S.data.sessions) for (const e of s.entries) m.set(e.player_id, (m.get(e.player_id) || 0) + 1);
  return m;
}

/* ================================================================ API + autosave */

class ApiError extends Error {
  constructor(message, status, body) {
    super(message);
    this.status = status;
    this.body = body || {};
  }
}

/* Phiên sửa: nhập PIN -> server cấp token -> các API sửa gửi kèm "Authorization: Bearer".
 * Mọi kiểm tra quyền nằm ở server; ở đây chỉ giữ token (không giữ PIN) để biết khi nào cần hỏi PIN.
 * sessionStorage: đóng hẳn app là phải nhập lại. */
const TOKEN_KEY = 'calc.token';
const auth = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (v) => sessionStorage.setItem(TOKEN_KEY, v),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

// Mỗi tab một id: server không báo lại cho chính tab vừa sửa.
const CLIENT_ID = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, '0')).join('');

async function api(method, path, body, { keepalive = method !== 'GET' } = {}) {
  const headers = body !== undefined ? { 'Content-Type': 'application/json' } : {};
  headers['X-Client-Id'] = CLIENT_ID;
  const token = auth.get();
  if (token) headers.Authorization = `Bearer ${token}`;
  let res;
  try {
    res = await fetch('/api' + path, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      cache: 'no-store',
      // keepalive: request lưu vẫn đi tiếp khi người dùng vuốt thoát app ngay sau khi nhập.
      // Trình duyệt chặn request keepalive có body > 64 KB, nên gửi ảnh thì phải tắt.
      keepalive,
    });
  } catch {
    throw new ApiError('Mất kết nối tới máy chủ', 0);
  }
  let json = {};
  try { json = await res.json(); } catch { /* body rỗng */ }
  if (!res.ok) {
    if (res.status === 401 && json.code === 'auth') auth.clear(); // token hết hạn/bị thu hồi
    throw new ApiError(json.error || `Lỗi máy chủ (${res.status})`, res.status, json);
  }
  return json;
}

/** Chưa có token thì hỏi PIN và đổi lấy token. Trả về true khi đã có token. */
async function ensureAuth(sub = 'Cần mã PIN để chỉnh sửa. Đóng hẳn app thì phải nhập lại.') {
  if (auth.get()) return true;
  const v = await promptSheet({ title: 'Nhập mã PIN', sub, label: 'Mã PIN', numeric: true, secret: true, ok: 'Mở khoá' });
  const pin = v == null ? '' : digits(v);
  if (!pin) return false;
  try {
    const r = await api('POST', '/auth/pin', { pin });
    auth.set(r.token);
    return true;
  } catch (err) {
    toast(err.message, 'err');
    return false;
  }
}

async function unlock() {
  const sub = S.tab === 'players' ? 'Nhập mã PIN để xem và chỉnh sửa người chơi.' : 'Nhập mã PIN để sửa buổi này.';
  if (await ensureAuth(sub)) {
    render();
    toast('Đã mở khoá', 'ok');
    if (save.dirty.size) flushSave().catch(() => {});
  }
}

async function lockAuth() {
  try { await flushSave(); } catch { /* lỗi lưu đã báo ở thanh trạng thái */ }
  try { await api('POST', '/auth/logout', {}); } catch { /* token đã hết hạn thì thôi */ }
  auth.clear();
  render();
  toast('Đã khoá lại', 'ok');
}

/** Token lưu trong máy có thể đã hết hạn: hỏi server, sai thì khoá lại giao diện. */
async function checkAuth() {
  if (!auth.get()) return;
  try { await api('GET', '/auth'); } catch (err) { if (err.status === 401) render(); }
}

/* Lưu tự động: mỗi lần sửa đánh dấu (buổi, người, trường); flush gửi PATCH riêng từng người, chỉ
 * các trường đã sửa, để hai máy sửa hai người khác nhau cùng lúc không đè nhau.
 * dirty: chưa gửi; inflight: đang gửi. Cả hai được giữ nguyên khi nhận state mới từ server. */
const save = { timer: 0, dirty: new Map(), inflight: new Map(), chain: Promise.resolve(), busy: 0, status: 'saved' };
const dirtyKey = (sid, pid) => `${sid}:${pid}`;

function markDirty(map, sid, pid, fields) {
  const k = dirtyKey(sid, pid);
  const d = map.get(k) || { sid, pid, fields: new Set() };
  fields.forEach((f) => d.fields.add(f));
  map.set(k, d);
}

function syncHtml() {
  if (save.status === 'error') return 'Chưa lưu được, chạm để thử lại';
  if (save.status === 'saving' || save.status === 'pending') return '<i></i>Đang lưu';
  return 'Đã lưu';
}
function setSync(status) {
  save.status = status;
  const el = $('#sync');
  if (el) {
    el.className = `sync ${status}`;
    el.innerHTML = syncHtml();
  }
}

function queueSave(sid, pid, field) {
  markDirty(save.dirty, sid, pid, [field]);
  setSync('pending');
  clearTimeout(save.timer);
  save.timer = setTimeout(() => flushSave().catch(() => {}), 600);
}

/** Đẩy mọi thay đổi đang chờ lên server. Các lần gọi xếp hàng nối tiếp, không chạy song song. */
function flushSave() {
  clearTimeout(save.timer);
  const run = save.chain.then(async () => {
    if (!save.dirty.size) return;
    const items = [...save.dirty.values()];
    save.inflight = save.dirty;
    save.dirty = new Map();
    save.busy++;
    setSync('saving');
    const putBack = () => items.forEach((d) => markDirty(save.dirty, d.sid, d.pid, d.fields));
    try {
      for (const d of items) {
        const s = sessionById(d.sid);
        const e = s?.entries.find((x) => x.player_id === d.pid);
        if (!e || s.closed_at) continue;
        const body = {};
        d.fields.forEach((f) => { body[f] = e[f]; });
        await api('PATCH', `/sessions/${d.sid}/entries/${d.pid}`, body);
      }
      if (!save.dirty.size) setSync('saved');
    } catch (err) {
      if (err.status === 401) {
        // Phiên PIN hết hạn khi đang sửa buổi mở lại: giữ thay đổi, chờ nhập lại PIN rồi lưu.
        putBack();
        setSync('error');
        toast(err.message, 'err');
        render();
      } else if (err.status === 409 || err.status === 404) {
        // Máy khác đã chốt/xoá buổi hoặc bỏ người này khỏi buổi: bỏ thay đổi cục bộ, lấy lại dữ liệu thật.
        setSync('saved');
        toast(err.message, 'err');
        save.inflight = new Map();
        reload();
      } else {
        putBack();
        setSync('error');
        save.timer = setTimeout(() => flushSave().catch(() => {}), 5000);
      }
      throw err;
    } finally {
      save.inflight = new Map();
      save.busy--;
    }
  });
  save.chain = run.catch(() => {});
  return run;
}

/** Nhận state mới từ server, giữ lại những trường mình đã sửa mà server chưa có (chưa gửi/đang gửi). */
function applyState(state) {
  if (S.data) {
    for (const map of [save.dirty, save.inflight]) {
      for (const [k, d] of map) {
        const local = sessionById(d.sid)?.entries.find((x) => x.player_id === d.pid);
        const ns = state.sessions.find((x) => x.id === d.sid);
        const e = ns?.entries.find((x) => x.player_id === d.pid);
        if (!local || !e || ns.closed_at) { if (map === save.dirty) map.delete(k); continue; }
        d.fields.forEach((f) => { e[f] = local[f]; });
      }
    }
  }
  S.data = state;
  S.loadError = null;
}

/** Gọi API làm thay đổi dữ liệu: lưu phần đang gõ trước, rồi nhận state mới từ server. */
async function mutate(method, path, body, okMsg) {
  try {
    await flushSave();
    let r;
    try {
      r = await api(method, path, body);
    } catch (err) {
      // Phiên hết hạn giữa chừng: hỏi lại PIN rồi gửi lại đúng một lần.
      if (err.status !== 401 || !(await ensureAuth('Phiên đã hết hạn, nhập lại mã PIN.'))) throw err;
      r = await api(method, path, body);
    }
    if (r.state) applyState(r.state);
    render();
    if (okMsg) toast(okMsg, 'ok');
    return r;
  } catch (err) {
    toast(err.message, 'err');
    return null;
  }
}

async function reload() {
  try {
    const r = await api('GET', '/state');
    applyState(r.state);
  } catch (err) {
    if (!S.data) S.loadError = err.message;
  }
  render();
}

/* Đồng bộ với máy khác. Ô đang gõ không bao giờ bị render lại (bàn phím sẽ đóng): nếu bố cục buổi
 * không đổi thì chỉ cập nhật số tại chỗ; đổi bố cục (thêm/bớt người, chốt...) thì chờ rời ô rồi vẽ lại. */
const typing = () => !!document.activeElement?.matches('#app input');
const layoutKey = () => {
  if (S.tab !== 'session') return null;
  const s = currentSession();
  return s && JSON.stringify([s.id, s.name, s.unit, s.closed_at, s.reopened, s.entries.map((e) => e.player_id),
    s.evidence.map((e) => e.id), s.entries.map((e) => pname(e.player_id)), openSessions().map((o) => [o.id, o.name])]);
};

function patchSession() {
  const s = currentSession();
  for (const e of s.entries) {
    const input = $(`.pcard[data-pid="${e.player_id}"] [data-balance]`);
    if (!input) continue;
    const focused = input === document.activeElement;
    const want = e.balance == null ? '' : focused ? String(e.balance) : fmt(e.balance);
    if ((focused ? digits(input.value) : input.value) !== (focused ? digits(want) : want)) input.value = want;
  }
  refreshLive(s);
}

const pull = { timer: 0, running: false, again: false, pendingRender: false };

function schedulePull(delay = 150) {
  clearTimeout(pull.timer);
  pull.timer = setTimeout(pullRemote, delay);
}

async function pullRemote() {
  if (!S.data) return reload();
  if (pull.running) { pull.again = true; return; }
  pull.running = true;
  try {
    const before = JSON.stringify(S.data);
    const key = layoutKey();
    const r = await api('GET', '/state');
    applyState(r.state);
    if (JSON.stringify(S.data) === before) return;
    if (key && key === layoutKey()) patchSession();
    else if (typing()) pull.pendingRender = true;
    else render();
  } catch { /* mất mạng: lần sau thử lại */ } finally {
    pull.running = false;
    if (pull.again) { pull.again = false; schedulePull(0); }
  }
}

let events = null;
function connectEvents() {
  if (events || !window.EventSource) return;
  events = new EventSource(`/api/events?client=${CLIENT_ID}`);
  // hello: vừa kết nối (hoặc nối lại sau khi rớt mạng) nên có thể đã lỡ thay đổi: lấy lại một lần.
  events.addEventListener('hello', () => schedulePull(0));
  events.addEventListener('change', () => schedulePull());
}
function disconnectEvents() {
  events?.close();
  events = null;
}

/* ================================================================ render */

function render() {
  const app = $('#app');
  if (!S.data) {
    app.innerHTML = S.loadError
      ? `<div class="screen anim"><div class="empty"><div class="empty-art">${I.coins}</div>
           <h2>Không kết nối được</h2><p>${esc(S.loadError)}</p>
           <button class="btn brass" data-action="retry">Thử lại</button></div></div>`
      : `<div class="boot"><div class="boot-logo">${I.coins}</div></div>`;
    return;
  }
  const views = { session: viewSession, history: viewHistory, weeks: viewWeeks, players: viewPlayers, fund: viewFund };
  app.innerHTML = views[S.tab]() + tabbar();
  S.animate = false;
}

const screen = (html, cls = '') => `<main class="screen ${S.animate ? 'anim' : ''} ${cls}">${html}</main>`;

function tabbar() {
  const tabs = [
    ['session', 'Buổi', I.tabSession],
    ['history', 'Lịch sử', I.tabHistory],
    ['weeks', 'Theo tuần', I.tabWeek],
    ['players', 'Người chơi', I.tabPlayers],
  ];
  const live = openSessions().length > 0;
  return `<nav class="tabbar"><div class="tabbar-inner">${tabs
    .map(([k, label, icon]) => `<button class="tab ${S.tab === k || (k === 'weeks' && S.tab === 'fund') ? 'on' : ''}" data-action="tab" data-tab="${k}">
        ${icon}<span>${label}</span>${k === 'session' && live && S.tab !== 'session' ? '<i class="dot"></i>' : ''}</button>`)
    .join('')}</div></nav>`;
}

/* ---------------------------------------------------------------- tab: Buổi */

/** Cán cân: âm bên trái, dương bên phải, độ lệch ở giữa; thanh cân nghiêng theo từng số nhập. */
function heroHtml(c) {
  return `<section class="scale">
    <div class="scale-row">
      <div class="side"><span>Tổng âm</span><b class="num neg" id="h-neg">${signed(c.neg)}</b></div>
      <div class="center"><span>Độ lệch</span><b class="num diff-val ${diffState(c)}" id="h-diff">${c.n ? signed(c.diff) : '—'}</b></div>
      <div class="side right"><span>Tổng dương</span><b class="num pos" id="h-pos">${signed(c.pos)}</b></div>
    </div>
    <div class="beam" id="h-beam">${beamHtml(c)}</div>
    <div class="verdict ${diffState(c)}" id="h-verdict">${verdictHtml(c)}</div>
    <p class="scale-foot num" id="h-foot">${footHtml(c)}</p>
  </section>`;
}

const diffState = (c) => (!c.complete ? 'wait' : c.diff === 0 ? 'ok' : 'bad');

function beamHtml(c) {
  const max = Math.max(c.pos, -c.neg, 1);
  return `<i class="l" style="width:${(-c.neg / max) * 50}%"></i><i class="r" style="width:${(c.pos / max) * 50}%"></i><em></em>`;
}

function verdictHtml(c) {
  if (!c.n) return 'Thêm người chơi để bắt đầu';
  if (!c.complete) return `Còn ${c.n - c.entered} người chưa nhập dư cuối`;
  if (c.diff === 0) return `${I.check}Âm và dương khớp nhau`;
  return `Lệch ${signed(c.diff)}, kiểm tra lại số dư`;
}

function footHtml(c) {
  return `${c.vip} VIP, vốn ${fmt(c.cost)}, dư cuối ${fmt(c.returned)}`;
}

function closeHint(c) {
  if (!c.n) return 'Chưa có người chơi';
  if (!c.complete) return `Nhập đủ ${c.n} người để chốt`;
  if (c.diff !== 0) return 'Đang lệch, chốt sẽ chia phần lệch cho người dương';
  return 'Đã khớp, sẵn sàng chốt';
}

const costText = (vip, unit) => `${vip} VIP, vốn ${fmt(vip * unit)}`;

function playerCard(r, s) {
  const has = r.balance != null;
  return `<article class="pcard" data-pid="${r.player_id}">
    <div class="pcard-top">
      ${evAvatar(s, r.player_id, r.name)}
      <div class="pname"><b>${esc(r.name)}</b><small class="num" data-cost>${costText(r.vip, s.unit)}</small></div>
      <div class="net num ${has ? tone(r.net) : ''}" data-net>${has ? signed(r.net) : '—'}</div>
    </div>
    <div class="pcard-bottom">
      <div class="stepper">
        <button data-action="vip-dec" aria-label="Bớt 1 VIP" ${r.vip <= 1 ? 'disabled' : ''}>−</button>
        <div class="val"><b class="num" data-vip>${r.vip}</b><small>VIP</small></div>
        <button data-action="vip-inc" aria-label="Thêm 1 VIP">+</button>
      </div>
      <label class="money ${has ? '' : 'blank'}"><span>Dư cuối</span>
        <input class="num" data-balance inputmode="numeric" pattern="[0-9]*" enterkeyhint="next" autocomplete="off"
          placeholder="Nhập" value="${has ? fmt(r.balance) : ''}" aria-label="Số dư cuối buổi của ${esc(r.name)}"></label>
      <button class="icon-btn ghost" data-action="remove-player" aria-label="Bỏ ${esc(r.name)} khỏi buổi">${I.x}</button>
    </div>
  </article>`;
}

function viewSession() {
  const s = currentSession();
  if (!s) return viewEmpty();
  const c = calc(s);
  const closed = !!s.closed_at;
  const opens = openSessions();

  const switcher = !closed && opens.length > 1
    ? `<nav class="switcher">${opens.map((o) =>
        `<button class="${o.id === s.id ? 'on' : ''}" data-action="view-session" data-id="${o.id}">${esc(o.name)}</button>`).join('')}</nav>`
    : '';

  const head = `<header class="top">
    <div class="top-row">
      <div class="top-left">
        ${closed
          ? `<button class="back" data-action="back">${I.back}Lịch sử</button><span class="status closed">${I.lock}Đã chốt</span>`
          : `<span class="status ${s.reopened ? 'closed' : ''}">${s.reopened ? `${I.lock}Đang sửa` : '<i></i>Đang chơi'}</span><span id="sync" class="sync ${save.status}" data-action="retry-save">${syncHtml()}</span>`}
      </div>
      <div class="top-actions">
        <button class="icon-btn" data-action="session-menu" aria-label="Tuỳ chọn buổi">${I.more}</button>
        <button class="icon-btn brass" data-action="new-session" aria-label="Tạo buổi mới">${I.plus}</button>
      </div>
    </div>
    <button class="title" data-action="rename-session" aria-label="Đổi tên buổi">${esc(s.name)}</button>
    <div class="meta"><span>${dateLong(s.created_at)}</span>
      <button class="unit-pill" data-action="edit-session-unit" ${closed ? 'disabled' : ''} aria-label="Đổi giá 1 VIP">1 VIP = ${fmt(s.unit)}</button></div>
  </header>`;

  // Buổi mở lại để sửa: chỉ sửa được khi có phiên PIN (server cũng chặn), chưa có thì chỉ xem.
  if (!closed && s.reopened && !auth.get()) {
    return screen(`${switcher}${head}${heroHtml(c)}
      <div class="lock-note">${I.lock}<span>Buổi đã chốt và được mở lại để sửa. Nhập mã PIN để sửa số hoặc chốt lại.</span></div>
      <h2 class="group-title">Người chơi <small>${c.n} người</small></h2>
      <div class="rows">${c.rows.map((r) => `<div class="row">
        ${evAvatar(s, r.player_id, r.name, 'sm')}
        <div class="pname"><b>${esc(r.name)}</b><small class="num">${r.vip} VIP, dư cuối ${r.balance != null ? fmt(r.balance) : '—'}</small></div>
        <span class="amount num ${r.net != null ? tone(r.net) : ''}">${r.net != null ? signed(r.net) : '—'}</span></div>`).join('')}</div>
      <div class="btn-row"><button class="btn brass" data-action="unlock">${I.lock}Nhập mã PIN để sửa</button></div>`);
  }

  if (closed) {
    const rows = [...c.rows].sort((a, b) => b.net - a.net);
    return screen(`${head}${heroHtml(c)}
      <h2 class="group-title">Kết quả <small>${c.n} người</small></h2>
      <div class="rows">${rows.map((r, i) => `<div class="row">
        <span class="rank">${i + 1}</span>${evAvatar(s, r.player_id, r.name, 'sm')}
        <div class="pname"><b>${esc(r.name)}</b><small class="num">${r.vip} VIP, dư cuối ${fmt(r.balance)}${r.adjust ? `, ${adjustText(r.adjust)}` : ''}</small></div>
        <span class="amount num ${tone(r.net)}">${signed(r.net)}</span></div>`).join('')}</div>
      <div class="btn-row">
        <button class="btn" data-action="share">${I.share}Chia sẻ</button>
        <button class="btn" data-action="reopen">Mở lại để sửa</button>
      </div>`);
  }

  return screen(`${switcher}${head}${heroHtml(c)}
    <h2 class="group-title">Người chơi <small>${c.n ? `${c.n} người` : ''}</small></h2>
    ${c.n ? `<div class="ledger">${c.rows.map((r) => playerCard(r, s)).join('')}</div>` : ''}
    <button class="add-btn" data-action="add-players">${I.userPlus}Thêm người chơi</button>
    <div class="dock"><div class="dock-inner">
      <button class="btn brass block ${c.complete ? '' : 'waiting'}" id="close-btn" data-action="close-session" ${c.n ? '' : 'disabled'}>${I.lock}Chốt buổi</button>
      <div class="hint" id="close-hint">${closeHint(c)}</div>
    </div></div>`, 'has-dock');
}

function viewEmpty() {
  const recent = S.data.sessions.filter((s) => s.closed_at).slice(0, 3);
  return screen(`<div class="empty">
      <div class="empty-art">${I.coins}</div>
      <h2>Chưa có buổi nào đang mở</h2>
      <p>Buổi mới sẽ tên là “${esc(defaultSessionName())}”, đổi được khi tạo.</p>
      <button class="btn brass" data-action="new-session">${I.plus}Tạo buổi mới</button>
    </div>
    ${recent.length ? `<h2 class="group-title">Gần đây</h2><div class="rows">${recent.map(sessionRow).join('')}</div>` : ''}`);
}

/* ---------------------------------------------------------------- tab: Lịch sử */

function sessionRow(s) {
  const c = calc(s);
  const d = new Date(s.created_at);
  return `<button class="row" data-action="view-session" data-id="${s.id}">
    <div class="pname"><b>${esc(s.name)}</b><small>${WEEKDAYS[d.getDay()]} ${dm(d)} lúc ${hm(d)}, ${c.n} người</small></div>
    ${s.closed_at
      ? `<span class="amount num pos">${signed(c.pos)}</span>`
      : '<span class="live"><i></i>Đang mở</span>'}
    <span class="chev">${I.chev}</span></button>`;
}

function viewHistory() {
  const head = '<header class="top"><h1 class="title">Lịch sử</h1><div class="meta">Số bên phải là tổng dương của buổi</div></header>';
  const weeks = groupWeeks(S.data.sessions);
  if (!weeks.length) {
    return screen(`${head}<div class="empty"><div class="empty-art">${I.tabHistory}</div><h2>Chưa có buổi nào</h2>
      <p>Các buổi bạn tạo sẽ hiện ở đây, nhóm theo tuần.</p><button class="btn brass" data-action="new-session">${I.plus}Tạo buổi mới</button></div>`);
  }
  return screen(head + weeks.map((w) => {
    const t = weekTotals(w.sessions);
    return `<div class="week-head"><b>${esc(weekLabel(w).title)}</b>
        ${t.count ? `<span class="num"><span class="pos">${signed(t.pos)}</span> / <span class="neg">${signed(t.neg)}</span></span>` : ''}</div>
      <div class="rows">${w.sessions.map(sessionRow).join('')}</div>`;
  }).join(''));
}

/* ---------------------------------------------------------------- tab: Theo tuần */

function viewWeeks() {
  const head = '<header class="top"><h1 class="title">Theo tuần</h1><div class="meta">Thứ hai đến chủ nhật, chỉ tính buổi đã chốt</div></header>';
  if (!S.data.sessions.some((x) => x.closed_at)) {
    return screen(`${head}<div class="empty"><div class="empty-art">${I.tabWeek}</div><h2>Chưa có buổi nào được chốt</h2>
      <p>Chốt một buổi để thấy tổng dương và tổng âm của tuần đó.</p></div>`);
  }
  const thisWeek = weekStart(new Date());
  const ago = (n) => { const d = new Date(thisWeek); d.setDate(d.getDate() - 7 * n); return ymd(d); };
  const min = minWeekStart();
  // Tuần đang xem: mặc định tuần này, không cũ hơn giới hạn 2 tháng.
  const key = S.weekKey && S.weekKey >= ymd(min) && S.weekKey <= ymd(thisWeek) ? S.weekKey : ymd(thisWeek);
  S.weekKey = key;
  const start = new Date(`${key}T00:00:00`);
  const w = { key, start, sessions: S.data.sessions.filter((x) => ymd(weekStart(new Date(x.created_at))) === key) };

  const quick = [[ago(0), 'Tuần này'], [ago(1), 'Tuần trước'], [ago(2), '2 tuần trước']];
  const isQuick = quick.some(([k]) => k === key);
  const end = new Date(start); end.setDate(end.getDate() + 6);
  const picker = `<nav class="switcher week-picker">${quick.map(([k, name]) =>
      `<button class="${k === key ? 'on' : ''}" data-action="pick-week" data-key="${k}">${name}</button>`).join('')}
    <label class="pick-date ${isQuick ? '' : 'on'}">${I.tabWeek}<span>${isQuick ? 'Chọn tuần' : `${dm(start)} – ${dm(end)}`}</span>
      <input type="date" data-week-date min="${ymd(min)}" max="${ymd(new Date())}" value="${key}" aria-label="Chọn một ngày trong tuần cần xem"></label>
  </nav>`;

  const transfers = weekTransfers(key);
  const t = weekTotals(w.sessions, transfers);
  const ws = weekState(key), wkClosed = !!ws?.closed_at;
  // Quỹ: tuần đã chốt lấy đúng số đã thu; chưa chốt thì tính trước theo % hiện tại để xem.
  const taken = wkClosed ? weekFund(key) : null;
  const rate = wkClosed ? ws.rate : S.data.settings.fund_rate ?? 10;
  for (const p of t.players) {
    p.fee = taken ? taken.get(p.id) || 0 : fundFee(p.net, rate);
    p.take = p.net - p.fee;
  }
  const fundSum = t.players.reduce((a, p) => a + p.fee, 0);
  const canMove = !wkClosed && t.players.some((p) => p.net > 0) && t.players.some((p) => p.net < 0);
  const paid = weekPaid(key);
  // Người chưa thanh toán lên đầu, theo trạng thái lúc mở trang (F5): bấm tick thì hàng không nhảy chỗ.
  if (!S.paidOrder.has(key)) S.paidOrder.set(key, new Set(paid.keys()));
  const before = S.paidOrder.get(key);
  const ranked = t.players.map((p, i) => ({ ...p, rank: i + 1 }))
    .sort((a, b) => before.has(a.id) - before.has(b.id) || a.rank - b.rank);
  const open = w.sessions.length - t.count;
  const label = weekLabel(w);
  const closed = w.sessions.filter((x) => x.closed_at);
  return screen(`${head}${picker}<section class="wcard">
      <div class="wcard-head"><h3>${esc(label.title)}</h3><small>${esc(label.sub)}</small></div>
      <p class="sub">${t.count} buổi đã chốt${open ? `, ${open} buổi đang mở chưa tính` : ''}</p>
      <div class="wstats">
        <div class="wstat"><span>Tổng dương</span><b class="num pos">${signed(t.pos)}</b></div>
        <div class="wstat"><span>Tổng âm</span><b class="num neg">${signed(t.neg)}</b></div>
        <div class="wstat"><span>Độ lệch</span><b class="num ${t.diff ? 'neg' : ''}">${signed(t.diff)}</b></div>
      </div>
    </section>
    ${t.players.length ? weekFundCard({ key, ws, rate, fundSum, payers: t.players.filter((p) => p.fee).length, open }) : ''}
    ${t.players.length ? `<h2 class="group-title">Theo người chơi <small>${t.players.length} người</small></h2>
      ${wkClosed ? settleBox(t.players, paid, fundSum) : ''}
      <div class="rows">${ranked.map((p) => playerWeekRow(p, paid, wkClosed)).join('')}</div>` : ''}
    ${t.players.length ? `<h2 class="group-title">Chuyển số dư <small>${transfers.length ? `${transfers.length} lần` : 'thắng → thua'}</small></h2>
      ${transfers.length ? `<div class="rows">${transfers.map((x) => `<div class="row">
        ${avatar(pname(x.from), 'sm')}
        <div class="pname"><b>${esc(pname(x.from))} → ${esc(pname(x.to))}</b><small>${dm(new Date(x.created_at))}</small></div>
        <span class="amount num">${fmt(x.amount)}</span>
        ${wkClosed ? '' : `<button class="icon-btn ghost" data-action="transfer-del" data-id="${x.id}" aria-label="Xoá lần chuyển này">${I.x}</button>`}</div>`).join('')}</div>` : ''}
      ${canMove ? `<button class="add-btn" data-action="transfer-new">${I.plus}Chuyển số dư người thắng cho người thua</button>`
        : wkClosed ? (transfers.length ? '' : '<p class="note">Tuần đã chốt, không chuyển thêm được.</p>')
        : transfers.length ? '' : '<p class="note">Cần có cả người thắng và người thua trong tuần.</p>'}` : ''}
    ${closed.length ? `<h2 class="group-title">Các buổi đã chốt <small>${closed.length} buổi</small></h2>
      <div class="rows">${closed.map(sessionRow).join('')}</div>` : ''}
    ${wkClosed ? `<div class="btn-row week-reopen"><button class="btn" data-action="week-reopen">${I.lock}Mở lại tuần để sửa</button></div>` : ''}`);
}

/** Khung chốt tuần / quỹ ngay dưới tổng tuần. Chưa chốt: xem trước quỹ sẽ thu và nút Chốt tuần.
 *  Đã chốt: quỹ thu tuần này + tổng quỹ, bấm để sang trang Quỹ. */
function weekFundCard({ key, ws, rate, fundSum, payers, open }) {
  const { balance } = fundTotals();
  const link = `<button class="fund-link" data-action="fund"><span>Tổng quỹ hiện có</span><b class="num">${fmt(balance)}</b>${I.chev}</button>`;
  if (ws?.closed_at) {
    return `<section class="wfund closed">
      <div class="wfund-head"><span class="status closed">${I.lock}Đã chốt tuần ${dm(new Date(ws.closed_at))}</span><small>thu ${ws.rate}%</small></div>
      <div class="wfund-main"><span>Quỹ thu tuần này</span><b class="num brass">+${fmt(fundSum)}</b><small>${payers ? `từ ${payers} người thắng` : 'không ai phải đóng'}</small></div>
      ${link}</section>`;
  }
  const notEnded = new Date() <= weekEnd(key);
  return `<section class="wfund">
    <div class="wfund-head"><b>Chốt tuần</b>${ws?.reopened ? `<span class="status closed">${I.lock}Đang mở lại để sửa</span>` : `<small>thu quỹ ${rate}%</small>`}</div>
    <div class="wfund-main"><span>Quỹ sẽ thu</span><b class="num brass">+${fmt(fundSum)}</b><small>${payers ? `từ ${payers} người thắng, ${rate}% số thắng làm tròn lên bội của 5` : 'không ai phải đóng'}</small></div>
    ${open ? `<p class="wfund-warn err">Còn ${open} buổi đang mở trong tuần. Chốt các buổi đó trước.</p>`
      : notEnded ? `<p class="wfund-warn">Tuần chưa kết thúc (đến CN ${dm(weekEnd(key))}). Chốt sớm thì buổi chơi thêm trong tuần phải mở lại tuần mới chốt được.</p>` : ''}
    <button class="btn brass block" data-action="week-close" ${open ? 'disabled' : ''}>Chốt tuần</button>
    ${link}</section>`;
}

/* ---------------------------------------------------------------- trang Quỹ (mở từ tab Theo tuần) */

function viewFund() {
  const { inn, out, balance } = fundTotals();
  const rows = [];
  const byWeek = new Map();
  for (const f of S.data.fund || []) {
    if (f.kind === 'out') { rows.push({ at: f.created_at, out: f }); continue; }
    if (!byWeek.has(f.week)) byWeek.set(f.week, { week: f.week, at: f.created_at, items: [] });
    byWeek.get(f.week).items.push(f);
  }
  for (const w of byWeek.values()) rows.push({ at: w.at, wk: w });
  rows.sort((a, b) => (a.at < b.at ? 1 : a.at > b.at ? -1 : 0));
  const weekRow = (w) => {
    const sum = w.items.reduce((t, f) => t + f.amount, 0);
    const start = new Date(`${w.week}T00:00:00`);
    return `<details class="fund-week"><summary class="row">
        <span class="fund-ico in">${I.plus}</span>
        <div class="pname"><b>Tuần ${dm(start)} – ${dm(weekEnd(w.week))}</b><small>${w.items.length} người đóng · chốt ${dm(new Date(w.at))}</small></div>
        <span class="amount num pos">+${fmt(sum)}</span><span class="chev">${I.down}</span></summary>
      <div class="fund-detail">${w.items.sort((a, b) => b.amount - a.amount).map((f) => `<div><span>${esc(pname(f.player_id))}
        <small class="num">thắng ${signed(f.base)}</small></span><b class="num">+${fmt(f.amount)}</b></div>`).join('')}</div></details>`;
  };
  const outRow = (f) => `<div class="row">
      <span class="fund-ico out">${I.coins}</span>
      <div class="pname"><b>${esc(f.note)}</b><small>${FUND_CATS[f.category] || 'Khác'} · ${dm(new Date(f.created_at))}</small></div>
      <span class="amount num neg">${MINUS}${fmt(f.amount)}</span>
      <button class="icon-btn ghost" data-action="fund-del" data-id="${f.id}" aria-label="Xoá lần rút này">${I.x}</button></div>`;
  return screen(`<header class="top"><div class="top-row"><div class="top-left">
      <button class="back" data-action="tab" data-tab="weeks">${I.back}Theo tuần</button></div></div>
      <h1 class="title">Quỹ</h1><div class="meta">Thu ${S.data.settings.fund_rate ?? 10}% số thắng mỗi tuần khi chốt tuần</div></header>
    <section class="fund-hero">
      <span>Tổng quỹ hiện có</span><b class="num">${fmt(balance)}</b>
      <div class="fund-split"><div><span>Đã thu</span><b class="num pos">+${fmt(inn)}</b></div>
        <div><span>Đã chi</span><b class="num neg">${out ? MINUS : ''}${fmt(out)}</b></div></div>
      <button class="btn brass block" data-action="fund-withdraw" ${balance > 0 ? '' : 'disabled'}>Rút quỹ</button>
    </section>
    <h2 class="group-title">Lịch sử <small>${rows.length ? `${rows.length} khoản` : ''}</small></h2>
    ${rows.length ? `<div class="rows">${rows.map((r) => (r.out ? outRow(r.out) : weekRow(r.wk))).join('')}</div>`
      : '<p class="note">Chưa có khoản nào. Quỹ được thu khi chốt tuần ở tab Theo tuần.</p>'}`);
}

async function closeWeek(key) {
  if (!key) return;
  const ws = weekState(key);
  if (ws?.reopened && !(await ensureAuth('Tuần đã mở lại, cần mã PIN để chốt lại.'))) return;
  const sessions = S.data.sessions.filter((x) => ymd(weekStart(new Date(x.created_at))) === key);
  const open = sessions.filter((x) => !x.closed_at).length;
  if (open) return toast(`Còn ${open} buổi đang mở trong tuần`, 'err');
  const t = weekTotals(sessions, weekTransfers(key));
  if (!t.players.length) return toast('Tuần chưa có buổi nào đã chốt', 'err');
  const rate = S.data.settings.fund_rate ?? 10;
  const payers = t.players.map((p) => ({ ...p, fee: fundFee(p.net, rate) })).filter((p) => p.fee);
  const total = payers.reduce((a, p) => a + p.fee, 0);
  const notEnded = new Date() <= weekEnd(key);
  const ok = await confirmSheet({
    title: `Chốt ${weekLabel({ key, start: new Date(`${key}T00:00:00`) }).title.toLowerCase()}?`,
    message: `${payers.length ? `Thu quỹ ${rate}% số thắng, làm tròn lên bội của 5:
      <div class="summary-box num fee-box">${payers.map((p) => `<div><span>${esc(p.name)}</span>
        <em>${signed(p.net)} − ${fmt(p.fee)} =</em><b class="pos">${signed(p.net - p.fee)}</b></div>`).join('')}
        <div class="fee-total"><span>Vào quỹ</span><b class="brass">+${fmt(total)}</b></div></div>` : 'Không có người thắng nào phải đóng quỹ.'}
      <p class="fee-after">Sau khi chốt: khoá chuyển số dư và các buổi của tuần, bắt đầu đánh dấu thanh toán.${notEnded
        ? ` <b>Tuần chưa kết thúc</b> (đến CN ${dm(weekEnd(key))}), buổi chơi thêm trong tuần phải mở lại tuần mới chốt được.` : ''}</p>`,
    ok: 'Chốt tuần',
  });
  if (!ok) return;
  if (await mutate('POST', `/weeks/${key}/close`, { expect: total }, total ? `Đã chốt tuần, quỹ +${fmt(total)}` : 'Đã chốt tuần')) chipRain();
}

async function reopenWeek(key) {
  if (!key || !(await ensureAuth())) return;
  const sum = [...weekFund(key).values()].reduce((a, b) => a + b, 0);
  const ok = await confirmSheet({
    title: 'Mở lại tuần để sửa?',
    message: `${sum ? `Khoản quỹ <b class="num">${fmt(sum)}</b> đã thu của tuần sẽ được gỡ khỏi quỹ, chốt lại thì tính lại. ` : ''}Đánh dấu thanh toán được giữ nguyên và hiện lại khi chốt lại tuần.`,
    ok: 'Mở lại tuần',
  });
  if (ok) await mutate('POST', `/weeks/${key}/reopen`, {}, 'Đã mở lại tuần');
}

/** Rút quỹ: số tiền (không quá quỹ hiện có), loại chi và lý do bắt buộc. */
async function withdrawSheet() {
  if (!(await ensureAuth('Cần mã PIN để rút quỹ.'))) return;
  const { balance } = fundTotals();
  if (balance <= 0) return toast('Quỹ đang trống', 'err');
  let cat = 'reward';
  const { el, close } = openSheet(
    `<h3>Rút quỹ</h3><p class="sheet-sub">Quỹ hiện có <b class="num">${fmt(balance)}</b>.</p>
     <form><label class="field"><span>Số tiền</span>
         <input class="input num" data-amount inputmode="numeric" pattern="[0-9]*" autocomplete="off" placeholder="0"><small data-hint></small></label>
       <div class="field"><span>Dùng để</span><div class="chips" data-cats>${Object.entries(FUND_CATS).map(([k, v]) =>
         `<button type="button" class="chip-btn cat ${k === cat ? 'on' : ''}" data-cat="${k}">${v}</button>`).join('')}</div></div>
       <label class="field"><span>Lý do (bắt buộc)</span>
         <textarea class="input note-input" data-note rows="2" maxlength="200" placeholder="Ví dụ: thưởng người thắng nhiều nhất tháng 12"></textarea></label>
       <div class="btn-row"><button type="button" class="btn" data-cancel>Huỷ</button><button class="btn brass" data-ok disabled>Rút</button></div>
     </form>`);
  const amount = el.querySelector('[data-amount]'), note = el.querySelector('[data-note]'), okBtn = el.querySelector('[data-ok]');
  const check = () => {
    const v = +digits(amount.value) || 0;
    el.querySelector('[data-hint]').innerHTML = v > balance ? `<b class="neg">Quỹ chỉ còn ${fmt(balance)}</b>` : v ? `Quỹ còn lại ${fmt(balance - v)}` : '';
    okBtn.disabled = !v || v > balance || note.value.trim().length < 3;
  };
  amount.addEventListener('input', () => { const d = digits(amount.value); amount.value = d ? fmt(+d) : ''; check(); });
  note.addEventListener('input', check);
  el.querySelector('[data-cats]').addEventListener('click', (e) => {
    const b = e.target.closest('[data-cat]');
    if (!b) return;
    cat = b.dataset.cat;
    el.querySelectorAll('[data-cat]').forEach((x) => x.classList.toggle('on', x === b));
  });
  el.querySelector('[data-cancel]').onclick = close;
  el.querySelector('form').onsubmit = (e) => {
    e.preventDefault();
    const v = +digits(amount.value) || 0;
    if (okBtn.disabled) return;
    close();
    mutate('POST', '/fund/withdraw', { amount: v, category: cat, note: note.value.trim() }, `Đã rút ${fmt(v)} khỏi quỹ`);
  };
  amount.focus();
}

async function deleteWithdraw(id) {
  const f = (S.data.fund || []).find((x) => x.id === id && x.kind === 'out');
  if (!f || !(await ensureAuth())) return;
  const ok = await confirmSheet({
    title: 'Xoá lần rút này?',
    message: `${esc(f.note)}: <b class="num">${fmt(f.amount)}</b> sẽ quay lại quỹ.`, ok: 'Xoá', danger: true,
  });
  if (ok) await mutate('DELETE', `/fund/${id}`, undefined, 'Đã xoá lần rút');
}

async function editFundRate() {
  if (!(await ensureAuth())) return;
  const v = await promptSheet({
    title: 'Thu quỹ mỗi tuần', sub: 'Phần trăm số thắng của người dương thu vào quỹ khi chốt tuần, làm tròn lên bội của 5. Tuần đã chốt giữ nguyên.',
    label: 'Phần trăm (0–50)', value: String(S.data.settings.fund_rate ?? 10), numeric: true,
  });
  if (v == null) return;
  const rate = Number(digits(v));
  if (!digits(v) || rate > 50) return toast('Phần trăm phải từ 0 đến 50', 'err');
  await mutate('PUT', '/settings', { fund_rate: rate }, `Thu quỹ ${rate}% mỗi tuần`);
}

/** Tiến độ thanh toán của tuần: bao nhiêu người đã xong, còn phải thu từ người thua và trả cho người thắng. */
function settleBox(players, paid, fundSum) {
  const due = players.filter((p) => p.net);
  if (!due.length) return '';
  const done = due.filter((p) => paid.has(p.id)).length;
  const left = due.filter((p) => !paid.has(p.id));
  const owe = left.filter((p) => p.net < 0), get = left.filter((p) => p.net > 0);
  const sum = (xs) => xs.reduce((t, p) => t + Math.abs(p.take), 0);
  const pct = Math.round((done / due.length) * 100);
  return `<div class="settle ${done === due.length ? 'all' : ''}">
    <div class="settle-head"><b>${done === due.length ? `${I.check}Đã thanh toán xong cả tuần` : 'Thanh toán'}</b>
      <span class="num">${done}/${due.length} người</span></div>
    <div class="settle-bar" role="progressbar" aria-valuemin="0" aria-valuemax="${due.length}" aria-valuenow="${done}"><i style="width:${pct}%"></i></div>
    ${left.length ? `<div class="settle-left">
      ${owe.length ? `<div><span>Còn thu từ ${owe.length} người thua</span><b class="num neg">${fmt(sum(owe))}</b></div>` : ''}
      ${get.length ? `<div><span>Còn trả cho ${get.length} người thắng</span><b class="num pos">${fmt(sum(get))}</b></div>` : ''}
    </div>` : ''}
    ${fundSum ? `<div class="settle-left settle-fund"><div><span>Giữ lại cho quỹ</span><b class="num brass">${fmt(fundSum)}</b></div></div>` : ''}
  </div>`;
}

/** Một người trong tổng tuần: số cuối tuần, và nút trạng thái thanh toán ngay bên dưới số.
 *  Người thua thì "trả", người thắng thì "nhận"; hoà thì không cần thanh toán. */
function playerWeekRow(p, paid, wkClosed) {
  const on = wkClosed && paid.has(p.id);
  const verb = p.net < 0 ? 'trả' : 'nhận';
  const pop = S.justPaid === p.id;
  const sub = [`${p.count} buổi`];
  if (p.moved) sub.push(`gốc ${signed(p.base)}, ${p.moved < 0 ? 'chuyển đi' : 'nhận'} ${fmt(p.moved)}`);
  // Người thắng có đóng quỹ: hiện tổng dương, phần quỹ, số thực nhận (số lớn bên phải là thực nhận).
  const fee = p.fee ? `<span class="fee-line num"><span>Dương <b class="pos">${signed(p.net)}</b></span>
      <span>Quỹ <b class="brass">${MINUS}${fmt(p.fee)}</b></span>${wkClosed ? '' : '<span class="fee-tag">dự kiến</span>'}</span>` : '';
  // Ô tick thanh toán chỉ có sau khi chốt tuần; người hoà không cần thanh toán.
  const tick = !wkClosed || !p.net ? ''
    : `<button class="pay ${on ? 'on' : p.net < 0 ? 'out' : 'in'} ${pop ? 'pop' : ''}" data-action="toggle-paid" data-id="${p.id}" aria-pressed="${on}"
        aria-label="${esc(p.name)} ${on ? `đã ${verb}, bấm để bỏ đánh dấu` : `chưa ${verb}, bấm để đánh dấu đã ${verb}`}">${I.check}</button>`;
  return `<div class="row wrow ${on ? 'paid' : ''}">
    <span class="rank">${p.rank}</span>
    <span class="av">${avatar(p.name, 'sm')}${on ? `<i class="av-ok">${I.check}</i>` : ''}</span>
    <div class="pname"><b>${esc(p.name)}</b><small class="num">${sub.join(' · ')}</small>${fee}</div>
    <div class="wright"><div class="wamt"><span class="amount num ${tone(p.take)}">${signed(p.take)}</span>${!wkClosed && p.fee
      ? '<small>thực nhận</small>' : ''}</div>${tick}</div></div>`;
}

/* ---------------------------------------------------------------- tab: Người chơi */

function viewPlayers() {
  if (!auth.get()) {
    return screen(`<header class="top"><h1 class="title">Người chơi</h1></header>
      <div class="empty"><div class="empty-art">${I.lock}</div><h2>Cần mã PIN</h2>
      <p>Nhập mã PIN để xem và chỉnh sửa người chơi.</p>
      <button class="btn brass" data-action="unlock">${I.lock}Nhập mã PIN</button></div>`);
  }
  const stats = new Map();
  for (const s of S.data.sessions) {
    if (!s.closed_at) continue;
    for (const r of calc(s).rows) {
      const st = stats.get(r.player_id) || { count: 0, net: 0 };
      st.count++;
      st.net += r.net ?? 0;
      stats.set(r.player_id, st);
    }
  }
  const item = (p) => {
    const st = stats.get(p.id) || { count: 0, net: 0 };
    return `<button class="row" data-action="player-menu" data-id="${p.id}">
      ${avatar(p.name, 'sm')}
      <div class="pname"><b>${esc(p.name)}</b><small>${st.count ? `${st.count} buổi đã chốt` : 'Chưa có buổi đã chốt'}</small></div>
      ${st.count ? `<span class="amount num ${tone(st.net)}">${signed(st.net)}</span>` : ''}
      <span class="chev">${I.chev}</span></button>`;
  };
  const shown = S.data.players.filter((p) => !p.hidden);
  const hidden = S.data.players.filter((p) => p.hidden);
  return screen(`<header class="top"><h1 class="title">Người chơi</h1></header>
    <div class="rows">
      <button class="row" data-action="edit-unit">
        <div class="pname"><b>Giá 1 VIP mặc định</b><small>Dùng cho các buổi tạo mới</small></div>
        <span class="val">${fmt(S.data.settings.unit)}</span><span class="chev">${I.chev}</span></button>
      <button class="row" data-action="edit-fund-rate">
        <div class="pname"><b>Thu quỹ mỗi tuần</b><small>% số thắng, thu khi chốt tuần</small></div>
        <span class="val">${S.data.settings.fund_rate ?? 10}%</span><span class="chev">${I.chev}</span></button>
    </div>
    <div class="rows" style="margin-top:12px">
      <button class="row" data-action="upload-samples">
        <div class="pname"><b>Gửi ảnh chip mẫu</b><small>Chọn nhiều ảnh, lưu trên server để làm model đếm chip</small></div>
        <span class="chev">${I.camera}</span></button>
    </div>
    <p class="note">Mỗi buổi giữ giá VIP của riêng nó, nên đổi giá mặc định không làm sai các buổi cũ. Muốn đổi giá của buổi đang chơi, chạm vào “1 VIP = …” dưới tên buổi.</p>
    <h2 class="group-title">Đã lưu <small>${shown.length} người</small></h2>
    ${shown.length ? `<div class="rows">${shown.map(item).join('')}</div>`
      : '<p class="note">Người chơi được lưu tự động khi bạn thêm họ vào một buổi.</p>'}
    ${hidden.length ? `<details class="more"><summary>Đã ẩn (${hidden.length})${I.down}</summary>
      <div class="rows">${hidden.map(item).join('')}</div></details>` : ''}
    <button class="btn block lock-btn" data-action="lock">${I.lock}Khoá lại</button>`);
}

/* ================================================================ live update (không render lại khi đang gõ) */

function refreshLive(s) {
  const c = calc(s);
  for (const r of c.rows) {
    const card = $(`.pcard[data-pid="${r.player_id}"]`);
    if (!card) continue;
    const net = card.querySelector('[data-net]');
    const txt = r.net == null ? '—' : signed(r.net);
    if (net.textContent !== txt) {
      net.textContent = txt;
      net.className = `net num ${r.net == null ? '' : tone(r.net)} bump`;
      setTimeout(() => net.classList.remove('bump'), 160);
    }
    card.querySelector('[data-vip]').textContent = r.vip;
    card.querySelector('[data-cost]').textContent = costText(r.vip, s.unit);
    card.querySelector('[data-action="vip-dec"]').disabled = r.vip <= 1;
    card.querySelector('.money').classList.toggle('blank', r.balance == null);
  }
  const set = (id, html, cls) => {
    const el = $(id);
    if (!el) return;
    el.innerHTML = html;
    if (cls != null) el.className = cls;
  };
  const state = diffState(c);
  set('#h-pos', signed(c.pos));
  set('#h-neg', signed(c.neg));
  set('#h-diff', c.n ? signed(c.diff) : '—', `num diff-val ${state}`);
  set('#h-verdict', verdictHtml(c), `verdict ${state}`);
  set('#h-foot', footHtml(c));
  set('#close-hint', closeHint(c));
  $('#close-btn')?.classList.toggle('waiting', !c.complete);
  // Cập nhật bề rộng thay vì thay innerHTML để thanh cân trượt mượt (transition).
  const beam = $('#h-beam');
  if (beam) {
    const max = Math.max(c.pos, -c.neg, 1);
    beam.querySelector('.l').style.width = `${(-c.neg / max) * 50}%`;
    beam.querySelector('.r').style.width = `${(c.pos / max) * 50}%`;
  }
}

/* ================================================================ sheets, toast */

function openSheet(html, { onClose } = {}) {
  const wrap = document.createElement('div');
  wrap.className = 'sheet-wrap';
  wrap.innerHTML = `<div class="sheet-backdrop"></div>
    <div class="sheet" role="dialog" aria-modal="true"><div class="sheet-grab"></div><div class="sheet-body">${html}</div></div>`;
  $('#sheets').appendChild(wrap);
  requestAnimationFrame(() => requestAnimationFrame(() => wrap.classList.add('sheet-open')));
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    if (wrap.contains(document.activeElement)) document.activeElement.blur();
    wrap.classList.remove('sheet-open');
    setTimeout(() => wrap.remove(), 380);
    onClose?.();
  };
  wrap.querySelector('.sheet-backdrop').addEventListener('click', close);
  return { el: wrap.querySelector('.sheet-body'), close };
}

function actionSheet(title, items) {
  return new Promise((resolve) => {
    let value = null;
    const { el, close } = openSheet(
      `${title ? `<h3>${esc(title)}</h3>` : ''}<div class="actions">
        ${items.map((it, i) => `<button class="action ${it.cls || ''}" data-i="${i}">${it.label}</button>`).join('')}
        <button class="action cancel" data-i="-1">Huỷ</button></div>`,
      { onClose: () => resolve(value) });
    el.addEventListener('click', (e) => {
      const b = e.target.closest('[data-i]');
      if (!b) return;
      const i = +b.dataset.i;
      value = i >= 0 ? items[i].value : null;
      close();
    });
  });
}

function confirmSheet({ title, message = '', ok = 'Đồng ý', cancel = 'Huỷ', danger = false }) {
  return new Promise((resolve) => {
    let value = false;
    const { el, close } = openSheet(
      `<h3>${esc(title)}</h3>${message ? `<div class="sheet-sub">${message}</div>` : ''}
       <div class="actions"><button class="action ${danger ? 'danger' : 'brass'}" data-ok>${esc(ok)}</button>
       <button class="action cancel" data-no>${esc(cancel)}</button></div>`,
      { onClose: () => resolve(value) });
    el.querySelector('[data-ok]').onclick = () => { value = true; close(); };
    el.querySelector('[data-no]').onclick = close;
  });
}

function promptSheet({ title, sub = '', label, value = '', numeric = false, secret = false, ok = 'Lưu', placeholder = '' }) {
  return new Promise((resolve) => {
    let out = null;
    const attrs = (numeric ? 'inputmode="numeric" pattern="[0-9]*"' : 'autocapitalize="sentences"') + (secret ? ' type="password"' : '');
    const { el, close } = openSheet(
      `<h3>${esc(title)}</h3>${sub ? `<p class="sheet-sub">${sub}</p>` : ''}
       <form><label class="field"><span>${esc(label)}</span>
         <input class="input ${numeric ? 'num' : ''}" value="${esc(value)}" placeholder="${esc(placeholder)}" ${attrs} autocomplete="off" enterkeyhint="done"></label>
         <div class="btn-row"><button type="button" class="btn" data-cancel>Huỷ</button><button class="btn brass">${esc(ok)}</button></div>
       </form>`,
      { onClose: () => resolve(out) });
    const input = el.querySelector('input');
    input.focus(); // gọi đồng bộ trong cú chạm thì iOS mới bật bàn phím
    el.querySelector('[data-cancel]').onclick = close;
    el.querySelector('form').onsubmit = (e) => {
      e.preventDefault();
      out = input.value;
      close();
    };
  });
}

function toast(msg, kind = '') {
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => {
    el.classList.add('out');
    setTimeout(() => el.remove(), 320);
  }, 2600);
}

/** Mưa chip khi chốt buổi: khoảnh khắc chuyển động duy nhất không do thao tác trực tiếp. */
function chipRain() {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const box = document.createElement('div');
  box.className = 'chip-rain';
  for (let i = 0; i < 36; i++) {
    const p = document.createElement('i');
    p.style.left = `${Math.random() * 100}%`;
    p.style.background = CHIP_COLORS[i % CHIP_COLORS.length];
    p.style.animationDuration = `${1.6 + Math.random() * 1.4}s`;
    p.style.animationDelay = `${Math.random() * 0.3}s`;
    p.style.setProperty('--dx', `${(Math.random() - 0.5) * 160}px`);
    p.style.setProperty('--rot', `${Math.random() * 900 - 450}deg`);
    box.appendChild(p);
  }
  document.body.appendChild(box);
  setTimeout(() => box.remove(), 3400);
}

/* ================================================================ actions */

function go(tab, viewId = null) {
  if (tab === 'players') checkAuth();
  S.tab = tab;
  S.viewId = viewId;
  S.animate = true;
  localStorage.setItem('calc.tab', tab);
  history.replaceState(null, '', `#${tab}${viewId ? `-${viewId}` : ''}`);
  render();
  window.scrollTo(0, 0);
}

function entryOf(pid) {
  const s = currentSession();
  return s ? [s, s.entries.find((e) => e.player_id === pid)] : [null, null];
}

function changeVip(pid, delta) {
  const [s, e] = entryOf(pid);
  if (!e || s.closed_at) return;
  e.vip = Math.max(1, Math.min(999, e.vip + delta));
  refreshLive(s);
  queueSave(s.id, pid, 'vip');
}

async function removePlayer(pid) {
  const [s, e] = entryOf(pid);
  if (!e || s.closed_at) return;
  if (e.balance != null) {
    const ok = await confirmSheet({
      title: `Bỏ ${pname(pid)} khỏi buổi?`,
      message: `Số dư cuối đã nhập (<b class="num">${fmt(e.balance)}</b>) sẽ bị xoá. Người chơi vẫn được lưu trong danh sách.`,
      ok: 'Bỏ khỏi buổi', danger: true,
    });
    if (!ok) return;
  }
  s.entries = s.entries.filter((x) => x.player_id !== pid);
  save.dirty.delete(dirtyKey(s.id, pid));
  render();
  await mutate('DELETE', `/sessions/${s.id}/entries/${pid}`);
}

function newSessionSheet() {
  const last = S.data.sessions[0];
  const lastPlayers = last ? last.entries.filter((e) => playerById(e.player_id) && !playerById(e.player_id).hidden) : [];
  let copy = lastPlayers.length > 0;
  const opens = openSessions();
  const { el, close } = openSheet(`<h3>Buổi mới</h3>
    <p class="sheet-sub">${opens.length ? `Buổi “${esc(opens[0].name)}” chưa chốt, vẫn được giữ nguyên.` : 'Giữ tên mặc định hoặc đặt tên khác.'}</p>
    <form>
      <label class="field"><span>Tên buổi</span>
        <input class="input" name="sname" value="${esc(defaultSessionName())}" autocomplete="off" enterkeyhint="done"></label>
      <label class="field"><span>Giá 1 VIP</span>
        <input class="input num" name="unit" inputmode="numeric" pattern="[0-9]*" value="${S.data.settings.unit}" autocomplete="off" enterkeyhint="done">
        <small>Giá mặc định là ${fmt(S.data.settings.unit)}, đổi ở tab Người chơi</small></label>
      ${lastPlayers.length ? `<button type="button" class="toggle ${copy ? 'on' : ''}" data-toggle>
        <div class="t-main"><b>Mời lại ${lastPlayers.length} người buổi trước</b>
        <small>${esc(lastPlayers.map((e) => pname(e.player_id)).join(', '))}</small></div><div class="switch"></div></button>` : ''}
      <div class="btn-row"><button type="button" class="btn" data-cancel>Huỷ</button><button class="btn brass">Tạo buổi</button></div>
    </form>`);
  const toggle = el.querySelector('[data-toggle]');
  if (toggle) toggle.onclick = () => { copy = !copy; toggle.classList.toggle('on', copy); };
  el.querySelector('[data-cancel]').onclick = close;
  el.querySelector('form').onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target;
    const name = f.elements.sname.value.trim() || defaultSessionName();
    const unit = Number(digits(f.elements.unit.value));
    if (!unit) return toast('Giá 1 VIP phải lớn hơn 0', 'err');
    close();
    const r = await mutate('POST', '/sessions', { name, unit, copy_players_from: copy ? last.id : null });
    if (r) go('session', r.session_id);
  };
}

function addPlayersSheet(sid) {
  const counts = playCounts();
  const selected = new Set();
  const { el, close } = openSheet(`<h3>Thêm người chơi</h3>
    <p class="sheet-sub">${auth.get() ? 'Chọn người đã lưu, hoặc gõ tên mới rồi bấm “Tạo”.' : 'Chọn người đã lưu. Tạo tên mới cần mã PIN.'}</p>
    <input class="input" data-q placeholder="Tìm hoặc nhập tên mới" autocomplete="off" autocorrect="off" autocapitalize="words" enterkeyhint="done">
    <div class="chips" data-chips></div>
    <div class="btn-row"><button class="btn brass block" data-add disabled>Chọn người chơi</button></div>`);
  const q = el.querySelector('[data-q]');
  const chips = el.querySelector('[data-chips]');
  const addBtn = el.querySelector('[data-add]');

  const draw = () => {
    const s = sessionById(sid);
    if (!s) return close();
    const inSession = new Set(s.entries.map((e) => e.player_id));
    const raw = q.value.trim().replace(/\s+/g, ' ');
    const term = fold(raw);
    const exact = S.data.players.some((p) => casefold(p.name) === casefold(raw));
    // Luôn hiện đủ người chơi cũ: ai chưa vào buổi thì chọn được (hay chơi nhất lên trước),
    // ai đã có trong buổi thì hiện mờ kèm dấu ✓ ở cuối, để danh sách không bao giờ "biến mất".
    const match = (p) => (term ? fold(p.name).includes(term) : !p.hidden || selected.has(p.id));
    const byFreq = (a, b) => (counts.get(b.id) || 0) - (counts.get(a.id) || 0) || a.name.localeCompare(b.name, 'vi');
    const cands = S.data.players.filter((p) => !inSession.has(p.id) && match(p)).sort(byFreq);
    const already = S.data.players.filter((p) => inSession.has(p.id) && match(p)).sort(byFreq);
    let html = cands.map((p) =>
      `<button class="chip-btn ${selected.has(p.id) ? 'on' : ''}" data-pid="${p.id}">${avatar(p.name)}${esc(p.name)}</button>`).join('');
    if (raw && !exact) {
      html = `<button class="chip-btn new" data-new>${auth.get() ? I.plus : I.lock}Tạo “${esc(raw)}”</button>` + html;
    }
    if (already.length) {
      html += `<div class="chips-sep">Đã có trong buổi (${already.length})</div>` + already.map((p) =>
        `<button class="chip-btn in" disabled aria-label="${esc(p.name)}, đã có trong buổi">${avatar(p.name)}${esc(p.name)}${I.check}</button>`).join('');
    }
    chips.innerHTML = html || `<div class="chips-empty">${raw ? 'Không tìm thấy.' : 'Chưa có ai được lưu. Gõ tên để tạo người chơi đầu tiên.'}</div>`;
    addBtn.disabled = !selected.size;
    addBtn.textContent = selected.size ? `Thêm ${selected.size} người` : 'Chọn người chơi';
    return { raw, exact, cands };
  };

  const create = async (raw) => {
    if (!raw) return;
    // Tạo tên mới cần PIN (server cũng chặn): người không có PIN chỉ chọn tên đã có.
    if (!(await ensureAuth('Nhập mã PIN để tạo tên người chơi mới.'))) return;
    try {
      await flushSave();
      const r = await api('POST', '/players', { name: raw });
      S.data.players = r.state.players; // chỉ nhận danh sách người chơi, không đè buổi đang sửa
      selected.add(r.player_id);
      q.value = '';
      draw();
    } catch (err) {
      toast(err.message, 'err');
    }
  };

  q.addEventListener('input', draw);
  q.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    const { raw, exact, cands } = draw();
    if (raw && !exact) create(raw);
    else if (cands.length === 1) { selected.add(cands[0].id); q.value = ''; draw(); }
  });
  chips.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.hasAttribute('data-new')) return create(q.value.trim().replace(/\s+/g, ' '));
    const pid = +b.dataset.pid;
    if (selected.has(pid)) selected.delete(pid);
    else selected.add(pid);
    draw();
  });
  addBtn.onclick = () => {
    const s = sessionById(sid);
    if (!s || !selected.size) return;
    close();
    mutate('POST', `/sessions/${sid}/entries`, { player_ids: [...selected] });
  };
  draw();
}

/** Chuyển số dư trong tuần: chọn người thắng, người thua, số tiền (mặc định là số nhỏ hơn giữa
 *  phần thắng còn lại và phần thua còn lại). Không cho chuyển quá hai mức đó. */
async function transferSheet(key) {
  if (!key || !(await ensureAuth('Cần mã PIN để chuyển số dư.'))) return;
  const sessions = S.data.sessions.filter((x) => ymd(weekStart(new Date(x.created_at))) === key);
  const t = weekTotals(sessions, weekTransfers(key));
  const winners = t.players.filter((p) => p.net > 0);
  const losers = t.players.filter((p) => p.net < 0).sort((a, b) => a.net - b.net);
  if (!winners.length || !losers.length) return toast('Cần có cả người thắng và người thua', 'err');
  let from = winners[0].id, to = losers[0].id, touched = false;
  const byId = new Map(t.players.map((p) => [p.id, p]));
  const max = () => Math.min(byId.get(from).net, -byId.get(to).net);
  const chip = (p, sel, side) => `<button type="button" class="chip-btn ${p.id === sel ? 'on' : ''}" data-${side}="${p.id}">
    ${avatar(p.name)}${esc(p.name)}<small class="num ${tone(p.net)}">${signed(p.net)}</small></button>`;
  const { el, close } = openSheet(
    `<h3>Chuyển số dư</h3><p class="sheet-sub">Người thắng chuyển một phần số thắng cho người thua, chỉ tính trong tổng tuần này.</p>
     <form><div class="field"><span>Người thắng chuyển</span><div class="chips" data-list="from"></div></div>
       <div class="field"><span>Cho người thua</span><div class="chips" data-list="to"></div></div>
       <label class="field"><span>Số tiền</span>
         <input class="input num" data-amount inputmode="numeric" pattern="[0-9]*" autocomplete="off" enterkeyhint="done"><small data-hint></small></label>
       <div class="btn-row"><button type="button" class="btn" data-cancel>Huỷ</button><button class="btn brass" data-ok>Chuyển</button></div>
     </form>`);
  const amount = el.querySelector('[data-amount]'), okBtn = el.querySelector('[data-ok]');
  const draw = () => {
    el.querySelector('[data-list="from"]').innerHTML = winners.map((p) => chip(p, from, 'from')).join('');
    el.querySelector('[data-list="to"]').innerHTML = losers.map((p) => chip(p, to, 'to')).join('');
    if (!touched) amount.value = fmt(max());
    check();
  };
  const check = () => {
    const v = +digits(amount.value) || 0, m = max();
    el.querySelector('[data-hint]').innerHTML = v > m ? `<b class="neg">Tối đa ${fmt(m)}</b>`
      : `${esc(byId.get(from).name)} còn ${signed(byId.get(from).net - v)}, ${esc(byId.get(to).name)} còn ${signed(byId.get(to).net + v)}`;
    okBtn.disabled = !v || v > m;
  };
  el.addEventListener('click', (e) => {
    const b = e.target.closest('[data-from],[data-to]');
    if (!b) return;
    if (b.dataset.from) from = +b.dataset.from;
    else to = +b.dataset.to;
    draw();
  });
  amount.addEventListener('input', () => {
    touched = true;
    const d = digits(amount.value);
    amount.value = d ? fmt(+d) : '';
    check();
  });
  el.querySelector('[data-cancel]').onclick = close;
  el.querySelector('form').onsubmit = (e) => {
    e.preventDefault();
    const v = +digits(amount.value) || 0;
    if (!v || v > max()) return;
    close();
    mutate('POST', '/transfers', { week: key, from, to, amount: v }, 'Đã chuyển số dư');
  };
  draw();
}

/** Tick đã thanh toán / bỏ tick cho một người trong tuần. Cần PIN. */
async function togglePaid(key, pid) {
  if (!key || !(await ensureAuth('Cần mã PIN để đánh dấu thanh toán.'))) return;
  const paid = !weekPaid(key).has(pid);
  // Đổi ngay trên màn hình rồi mới gửi lên server; lỗi thì tải lại để về đúng trạng thái.
  const rest = (S.data.paid || []).filter((x) => !(x.week === key && x.player_id === pid));
  S.data.paid = paid ? [...rest, { week: key, player_id: pid, paid_at: new Date().toISOString() }] : rest;
  S.justPaid = paid ? pid : null;
  render();
  S.justPaid = null;
  if (!(await mutate('PUT', `/weeks/${key}/paid/${pid}`, { paid }))) reload();
}

async function deleteTransfer(id) {
  const x = (S.data.transfers || []).find((t) => t.id === id);
  if (!x || !(await ensureAuth())) return;
  const ok = await confirmSheet({
    title: 'Xoá lần chuyển này?',
    message: `${esc(pname(x.from))} → ${esc(pname(x.to))}: <b class="num">${fmt(x.amount)}</b>. Tổng tuần của hai người trở lại như trước khi chuyển.`,
    ok: 'Xoá', danger: true,
  });
  if (ok) mutate('DELETE', `/transfers/${id}`, undefined, 'Đã xoá lần chuyển');
}

/** Sheet chia lệch khi ép chốt: gợi ý theo splitDiff, chỉnh được số của từng người.
 *  Ô nhập là độ lớn (luôn dương); chiều trừ/cộng theo dấu của độ lệch. Trả về [{ player_id, amt }] hoặc null nếu huỷ. */
function splitSheet(c) {
  const sign = Math.sign(c.diff), verb = sign > 0 ? 'Trừ' : 'Cộng';
  const suggest = new Map(splitDiff(c.rows, c.diff).map((x) => [x.player_id, Math.abs(x.amt)]));
  const rows = [...c.rows].sort((a, b) => b.net - a.net);
  return new Promise((resolve) => {
    let out = null;
    const { el, close } = openSheet(
      `<h3>Tổng chưa khớp</h3>
       <div class="sheet-sub">Tổng dương <b class="num pos">${signed(c.pos)}</b>, tổng âm <b class="num neg">${signed(c.neg)}</b>, lệch <b class="num">${signed(c.diff)}</b>.
         Gợi ý chia cho người dương theo tỉ lệ thắng, bội của 5${sign > 0 ? ', người thắng ít nhất bị trừ không quá 1/5 số thắng' : ''}. Sửa số của từng người nếu cần.</div>
       <div class="split-list">${rows.map((r) => `
         <label class="split-row"><span class="split-name"><b>${esc(r.name)}</b><small class="num ${tone(r.net)}">${signed(r.net)}</small></span>
           <span class="split-verb">${verb}</span>
           <input class="input num" data-split="${r.player_id}" inputmode="numeric" pattern="[0-9]*" autocomplete="off" enterkeyhint="done"
             placeholder="0" value="${suggest.get(r.player_id) ? fmt(suggest.get(r.player_id)) : ''}" aria-label="${verb} lệch của ${esc(r.name)}"></label>`).join('')}
       </div>
       <div class="split-foot"><span>Đã chia <b class="num" data-done></b></span><span data-left></span></div>
       <div class="actions"><button class="action danger" data-ok>Chốt và chia lệch</button>
         <button class="action" data-reset>Dùng lại gợi ý</button>
         <button class="action cancel" data-no>Kiểm tra lại</button></div>`,
      { onClose: () => resolve(out) });
    const inputs = [...el.querySelectorAll('[data-split]')];
    const okBtn = el.querySelector('[data-ok]');
    const read = () => inputs.map((i) => ({ player_id: +i.dataset.split, amt: sign * (+digits(i.value) || 0) }));
    const draw = () => {
      const done = read().reduce((t, x) => t + x.amt, 0), left = c.diff - done;
      el.querySelector('[data-done]').textContent = fmt(Math.abs(done));
      const over = Math.sign(left) === -sign;
      el.querySelector('[data-left]').innerHTML = !left ? `${I.check}Hết lệch`
        : over ? `<b class="neg">Chia quá ${fmt(Math.abs(left))}</b>` : `Còn lệch <b class="num">${signed(left)}</b>`;
      okBtn.disabled = over;
    };
    el.addEventListener('input', (e) => {
      if (!e.target.matches('[data-split]')) return;
      const d = digits(e.target.value);
      e.target.value = d ? fmt(+d) : '';
      draw();
    });
    el.querySelector('[data-reset]').onclick = () => {
      for (const i of inputs) { const v = suggest.get(+i.dataset.split); i.value = v ? fmt(v) : ''; }
      draw();
    };
    okBtn.onclick = () => { out = read().filter((x) => x.amt); close(); };
    el.querySelector('[data-no]').onclick = close;
    draw();
  });
}

async function closeSession() {
  const s = currentSession();
  if (!s || s.closed_at) return;
  if (s.reopened && !(await ensureAuth())) return;
  const c = calc(s);
  if (!c.n) return toast('Chưa có người chơi nào', 'err');
  if (!c.complete) {
    toast(`Còn ${c.n - c.entered} người chưa nhập dư cuối`, 'err');
    const first = c.rows.find((r) => r.balance == null);
    $(`.pcard[data-pid="${first.player_id}"] [data-balance]`)?.focus();
    return;
  }
  let force = false, shares = null;
  if (c.diff !== 0) {
    shares = await splitSheet(c);
    if (!shares) return;
    force = true;
  }
  const ok = force || await confirmSheet({
    title: `Chốt ${s.name}?`,
    message: `<div class="summary-box num">
      <div><span>Người chơi</span><b>${c.n}</b></div>
      <div><span>Tổng dương</span><b class="pos">${signed(c.pos)}</b></div>
      <div><span>Tổng âm</span><b class="neg">${signed(c.neg)}</b></div>
      <div><span>Độ lệch</span><b>0 ✓</b></div></div>`,
    ok: 'Chốt buổi',
  });
  if (!ok) return;
  try {
    await flushSave();
    const r = await api('POST', `/sessions/${s.id}/close`, force ? { force, shares } : { force });
    applyState(r.state);
    go('session', s.id);
    if (!force) chipRain();
    toast(force ? 'Đã chốt buổi, phần lệch đã chia' : 'Đã chốt buổi', 'ok');
  } catch (err) {
    toast(err.message, 'err');
  }
}

function shareText(s) {
  const c = calc(s);
  const lines = [`${s.name} — ${dateLong(s.created_at)}`, `1 VIP = ${fmt(s.unit)}`, ''];
  for (const r of [...c.rows].sort((a, b) => (b.net ?? 0) - (a.net ?? 0))) {
    lines.push(`${r.name}: ${r.net == null ? 'chưa nhập' : signed(r.net).replace(MINUS, '-')}${r.adjust ? ` (${adjustText(r.adjust)})` : ''}`);
  }
  lines.push('', `Tổng dương: ${signed(c.pos)}`, `Tổng âm: ${signed(c.neg).replace(MINUS, '-')}`,
    `Độ lệch: ${signed(c.diff).replace(MINUS, '-')}`);
  return lines.join('\n');
}

async function share(s) {
  const text = shareText(s);
  if (navigator.share) {
    try { await navigator.share({ title: s.name, text }); } catch { /* người dùng huỷ */ }
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
    toast('Đã chép kết quả', 'ok');
  } catch {
    toast('Không chép được', 'err');
  }
}

async function sessionMenu() {
  const s = currentSession();
  if (!s) return;
  const closed = !!s.closed_at;
  const items = [{ label: 'Đổi tên buổi', value: 'rename' }];
  if (!closed) items.push({ label: `Đổi giá 1 VIP (đang ${fmt(s.unit)})`, value: 'unit' });
  items.push({ label: 'Chia sẻ kết quả', value: 'share' });
  if (closed) items.push({ label: 'Mở lại để sửa', value: 'reopen' });
  items.push({ label: 'Xoá buổi', value: 'delete', cls: 'danger' });
  const v = await actionSheet(s.name, items);
  if (v === 'rename') renameSession(s);
  else if (v === 'unit') editSessionUnit(s);
  else if (v === 'share') share(s);
  else if (v === 'reopen') reopen(s);
  else if (v === 'delete') {
    if (!(await ensureAuth())) return;
    const ok = await confirmSheet({
      title: `Xoá ${s.name}?`,
      message: closed ? 'Buổi đã chốt sẽ biến mất khỏi lịch sử và tổng tuần. Không hoàn tác được.' : 'Mọi số đã nhập của buổi này sẽ mất.',
      ok: 'Xoá buổi', danger: true,
    });
    if (ok && (await mutate('DELETE', `/sessions/${s.id}`, undefined, 'Đã xoá buổi'))) go(closed ? 'history' : 'session');
  }
}

async function renameSession(s) {
  if (!(await ensureAuth())) return;
  const name = await promptSheet({ title: 'Đổi tên buổi', label: 'Tên buổi', value: s.name });
  if (name != null && name.trim() && name.trim() !== s.name) await mutate('PATCH', `/sessions/${s.id}`, { name: name.trim() });
}

async function editSessionUnit(s) {
  if (!(await ensureAuth())) return;
  const v = await promptSheet({
    title: 'Giá 1 VIP của buổi này', sub: `Số âm/dương của mọi người trong “${esc(s.name)}” sẽ tính lại theo giá mới.`,
    label: 'Giá 1 VIP', value: String(s.unit), numeric: true,
  });
  if (v == null) return;
  const unit = Number(digits(v));
  if (!unit) return toast('Giá 1 VIP phải lớn hơn 0', 'err');
  if (unit !== s.unit) await mutate('PATCH', `/sessions/${s.id}`, { unit }, `1 VIP = ${fmt(unit)}`);
}

async function reopen(s) {
  if (!(await ensureAuth())) return;
  const ok = await confirmSheet({
    title: `Mở lại ${s.name}?`,
    message: 'Buổi sẽ tạm không được tính vào tổng tuần cho tới khi chốt lại.',
    ok: 'Mở lại để sửa',
  });
  if (ok && (await mutate('POST', `/sessions/${s.id}/reopen`))) go('session', s.id);
}

async function editDefaultUnit() {
  if (!(await ensureAuth())) return;
  const v = await promptSheet({
    title: 'Giá 1 VIP mặc định', sub: 'Áp dụng cho các buổi tạo sau này. Các buổi đã có giữ nguyên giá của mình.',
    label: 'Giá 1 VIP', value: String(S.data.settings.unit), numeric: true,
  });
  if (v == null) return;
  const unit = Number(digits(v));
  if (!unit) return toast('Giá 1 VIP phải lớn hơn 0', 'err');
  await mutate('PUT', '/settings', { unit }, `Mặc định 1 VIP = ${fmt(unit)}`);
}

async function playerMenu(pid) {
  const p = playerById(pid);
  if (!p || !(await ensureAuth())) return;
  const v = await actionSheet(p.name, [
    { label: 'Đổi tên', value: 'rename' },
    { label: p.hidden ? 'Hiện lại trong gợi ý' : 'Ẩn khỏi gợi ý', value: 'hide' },
  ]);
  if (v === 'rename') {
    const name = await promptSheet({ title: 'Đổi tên người chơi', sub: 'Tên mới hiện ở cả các buổi cũ.', label: 'Tên', value: p.name });
    if (name != null && name.trim() && name.trim() !== p.name) await mutate('PATCH', `/players/${pid}`, { name: name.trim() });
  } else if (v === 'hide') {
    await mutate('PATCH', `/players/${pid}`, { hidden: !p.hidden }, p.hidden ? 'Đã hiện lại' : 'Đã ẩn, lịch sử vẫn giữ nguyên');
  }
}

/* ================================================================ đếm chip từ ảnh */

// Ô chọn ảnh dùng chung. Phải gọi click() ngay trong cú chạm thì iOS mới mở được.
// Thuộc tính capture: thiếu nó thì điện thoại hỏi "Chụp ảnh" hay "Thư viện ảnh", có nó thì iOS
// mở thẳng camera. Ảnh chip mẫu chọn từ thư viện; ảnh evidence (camera: true) phải chụp mới.
let photoInput = null;
function pickPhoto({ multiple = false, camera = false } = {}) {
  if (!photoInput) {
    photoInput = document.createElement('input');
    photoInput.type = 'file';
    photoInput.accept = 'image/*';
    photoInput.hidden = true;
    document.body.appendChild(photoInput);
  }
  const input = photoInput;
  input.value = '';
  input.multiple = multiple;
  // Ảnh evidence phải là ảnh chụp ngay lúc cashout: mở thẳng camera, không cho chọn từ thư viện.
  if (camera) input.setAttribute('capture', 'environment');
  else input.removeAttribute('capture');
  return new Promise((resolve) => {
    const done = (files) => {
      input.onchange = input.oncancel = null;
      resolve(multiple ? files : files[0] || null);
    };
    input.onchange = () => done([...(input.files || [])]);
    input.oncancel = () => done([]);
    input.click();
  });
}

/** Thu nhỏ ảnh (cạnh dài ≤ max px) thành JPEG base64: ảnh iPhone 3-5 MB còn ~300 KB. */
async function shrinkPhoto(file, max = 1600, quality = 0.85) {
  const src = await new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(fr.result);
    fr.onerror = () => reject(fr.error);
    fr.readAsDataURL(file);
  });
  const img = new Image();
  img.src = src;
  await img.decode();
  const k = Math.min(1, max / Math.max(img.naturalWidth, img.naturalHeight));
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(img.naturalWidth * k);
  canvas.height = Math.round(img.naturalHeight * k);
  canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL('image/jpeg', quality);
}

/** Gửi ảnh chip mẫu lên server (lưu ở thư mục dữ liệu) để xem/huấn luyện model đếm chip. */
async function uploadSamples() {
  const files = await pickPhoto({ multiple: true }); // click() đồng bộ trong cú chạm
  if (!files.length) return;
  let ok = 0;
  let failed = 0;
  for (const [i, f] of files.entries()) {
    let url;
    try { url = await shrinkPhoto(f, 2048, 0.9); } catch { failed++; continue; }
    const ans = await sampleCountsSheet(url, i, files.length);
    if (ans.action === 'stop') break;
    if (ans.action === 'skip') continue;
    try {
      await api('POST', '/samples', { image: url.split(',')[1], counts: ans.counts }, { keepalive: false });
      ok++;
    } catch (err) {
      failed++;
      if (err.status === 401) { toast('Phiên PIN hết hạn, nhập lại rồi gửi', 'err'); render(); return; }
    }
  }
  if (ok || failed) toast(failed ? `Đã gửi ${ok} ảnh, lỗi ${failed} ảnh` : `Đã gửi ${ok} ảnh mẫu`, failed ? 'err' : 'ok');
}

/** Hỏi số chip thật từng màu của một ảnh mẫu. Trả {action: send|skip|stop, counts|null}. */
function sampleCountsSheet(url, i, n) {
  const chips = S.data.settings.chips;
  return new Promise((resolve) => {
    let out = { action: 'stop', counts: null };
    const { el, close } = openSheet(`<h3>Ảnh mẫu ${i + 1}/${n}</h3>
      <div class="scan-photo"><img alt="Ảnh chip mẫu" src="${url}"></div>
      <p class="sheet-sub" style="margin-top:12px">Nhập số chip thật từng màu trong ảnh (trống = 0). Số đúng giúp huấn luyện và đo độ chính xác.</p>
      <div class="count-grid">${chips.map((c) => `<label class="count-cell">
        <span class="chip-dot" style="--c:${esc(c.hex)}">${c.value}</span>
        <input class="input num" data-v="${c.value}" inputmode="numeric" pattern="[0-9]*" placeholder="0" autocomplete="off" aria-label="Số chip ${c.value}"></label>`).join('')}</div>
      <div class="scan-total"><span>Tổng</span><b class="num" data-total>0</b></div>
      <div class="actions">
        <button class="action brass" data-a="send">Gửi kèm số chip</button>
        <button class="action" data-a="nocount">Gửi không kèm số</button>
        <button class="action" data-a="skip">Bỏ ảnh này</button>
        <button class="action cancel" data-a="stop">Dừng</button></div>`,
      { onClose: () => resolve(out) });
    const read = () => Object.fromEntries([...el.querySelectorAll('[data-v]')].map((x) => [x.dataset.v, Number(digits(x.value) || 0)]));
    el.addEventListener('input', (e) => {
      if (!e.target.matches('[data-v]')) return;
      const d = digits(e.target.value).slice(0, 3);
      if (e.target.value !== d) e.target.value = d;
      el.querySelector('[data-total]').textContent = fmt(chipTotal(read()));
    });
    el.addEventListener('click', (e) => {
      const a = e.target.closest('[data-a]')?.dataset.a;
      if (!a) return;
      if (a === 'send') {
        const counts = read();
        if (!Object.values(counts).some((x) => x > 0)) { toast('Chưa nhập số chip nào', 'err'); return; }
        out = { action: 'send', counts };
      } else if (a === 'nocount') out = { action: 'send', counts: null };
      else out = { action: a, counts: null };
      close();
    });
  });
}

const chipTotal = (counts) => S.data.settings.chips.reduce((t, c) => t + c.value * (counts[c.value] || 0), 0);

/* ================================================================ ảnh evidence lúc cashout */

/** Mỗi người một ảnh mỗi buổi (chụp lại thì thay); server xoá ảnh quá 2 tháng. */
const evidenceOf = (s, pid) => (s?.evidence || []).filter((e) => e.player_id === pid).at(-1) || null;
/** Buổi đang mở, và nếu là buổi mở lại để sửa thì phải có phiên PIN (server cũng kiểm). */
const canEditSession = (s) => !!s && !s.closed_at && (!s.reopened || !!auth.get());

function evidenceTap(pid) {
  const s = currentSession();
  if (!s || pid == null) return;
  const ev = evidenceOf(s, pid);
  if (!ev) { if (canEditSession(s)) shootEvidence(s.id, pid); return; } // click() ngay trong cú chạm
  const name = pname(pid);
  const when = new Date(ev.created_at);
  const { el, close } = openSheet(`<h3>Ảnh cashout: ${esc(name)}</h3>
    <p class="sheet-sub">Chụp lúc ${hm(when)}, ${dm(when)}/${when.getFullYear()}. Ảnh tự xoá sau 2 tháng.</p>
    <a class="evidence-photo" href="${evidenceUrl(ev)}" target="_blank" rel="noopener"><img alt="Ảnh cashout của ${esc(name)}" src="${evidenceUrl(ev)}"></a>
    <div class="actions">
      ${canEditSession(s) ? `<button class="action brass" data-a="retake">${I.camera}Chụp lại</button>` : ''}
      <button class="action cancel" data-a="close">Đóng</button></div>`);
  el.addEventListener('click', (e) => {
    const a = e.target.closest('[data-a]')?.dataset.a;
    if (!a) return;
    close();
    if (a === 'retake') shootEvidence(s.id, pid);
  });
}

async function shootEvidence(sid, pid) {
  const file = await pickPhoto({ camera: true }); // gọi click() đồng bộ, trước await đầu tiên
  if (!file) return;
  let image;
  try { image = (await shrinkPhoto(file, 1600, 0.85)).split(',')[1]; } catch { toast('Không đọc được ảnh', 'err'); return; }
  toast('Đang lưu ảnh…');
  const send = () => api('POST', `/sessions/${sid}/players/${pid}/evidence`, { image }, { keepalive: false });
  try {
    await flushSave(); // người chơi vừa thêm phải có trên server trước khi gắn ảnh
    let r;
    try {
      r = await send();
    } catch (err) {
      if (err.status !== 401 || !(await ensureAuth('Phiên đã hết hạn, nhập lại mã PIN.'))) throw err;
      r = await send();
    }
    applyState(r.state);
    render();
    toast(`Đã lưu ảnh của ${pname(pid)}`, 'ok');
  } catch (err) {
    toast(err.message || 'Chưa lưu được ảnh', 'err');
  }
}

/* ================================================================ events */

const ACTIONS = {
  tab: (b) => go(b.dataset.tab),
  retry: () => { S.loadError = null; render(); reload(); },
  'retry-save': async () => {
    if (save.status !== 'error') return;
    const needAuth = [...save.dirty.values()].some((d) => sessionById(d.sid)?.reopened);
    if (needAuth && !(await ensureAuth('Nhập mã PIN để lưu thay đổi.'))) return;
    render();
    flushSave().catch(() => {});
  },
  back: () => go('history'),
  'view-session': (b) => go('session', +b.dataset.id),
  'pick-week': (b) => { S.weekKey = b.dataset.key; render(); },
  'transfer-new': () => transferSheet(S.weekKey),
  'transfer-del': (b) => deleteTransfer(+b.dataset.id),
  'toggle-paid': (b) => togglePaid(S.weekKey, +b.dataset.id),
  'week-close': () => closeWeek(S.weekKey),
  'week-reopen': () => reopenWeek(S.weekKey),
  fund: () => go('fund'),
  'fund-withdraw': () => withdrawSheet(),
  'fund-del': (b) => deleteWithdraw(+b.dataset.id),
  'edit-fund-rate': () => editFundRate(),
  'new-session': () => newSessionSheet(),
  'session-menu': () => sessionMenu(),
  'rename-session': () => { const s = currentSession(); if (s) renameSession(s); },
  'add-players': () => { const s = currentSession(); if (s) addPlayersSheet(s.id); },
  'vip-inc': (b, pid) => changeVip(pid, +1),
  'vip-dec': (b, pid) => changeVip(pid, -1),
  'remove-player': (b, pid) => removePlayer(pid),
  evidence: (b) => evidenceTap(+b.dataset.pid),
  'close-session': () => closeSession(),
  share: () => { const s = currentSession(); if (s) share(s); },
  reopen: () => { const s = currentSession(); if (s) reopen(s); },
  'edit-unit': () => editDefaultUnit(),
  'upload-samples': () => uploadSamples(),
  'edit-session-unit': () => { const s = currentSession(); if (s && !s.closed_at) editSessionUnit(s); },
  'player-menu': (b) => playerMenu(+b.dataset.id),
  unlock: () => unlock(),
  lock: () => lockAuth(),
};

document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-action]');
  if (!b || !$('#app').contains(b) || b.disabled) return;
  const card = b.closest('.pcard');
  ACTIONS[b.dataset.action]?.(b, card ? +card.dataset.pid : null);
});

// Nhập số dư: cập nhật âm/dương ngay khi gõ, không render lại để bàn phím không bị đóng.
document.addEventListener('input', (e) => {
  const input = e.target;
  if (!input.matches('[data-balance]')) return;
  const [s, entry] = entryOf(+input.closest('.pcard').dataset.pid);
  if (!entry || s.closed_at) return;
  const d = digits(input.value).slice(0, 13);
  if (input.value !== d) input.value = d;
  entry.balance = d === '' ? null : Number(d);
  refreshLive(s);
  queueSave(s.id, entry.player_id, 'balance');
});

// Chọn tuần bằng lịch: chọn một ngày bất kỳ thì xem tuần chứa ngày đó.
document.addEventListener('change', (e) => {
  if (!e.target.matches('[data-week-date]') || !e.target.value) return;
  const k = ymd(weekStart(new Date(`${e.target.value}T00:00:00`)));
  if (k < ymd(minWeekStart())) toast('Chỉ xem lại được tối đa 2 tháng', 'err');
  else if (k > ymd(weekStart(new Date()))) toast('Chưa tới tuần này', 'err');
  else { S.weekKey = k; render(); }
});
// Máy tính: bấm vào ô thì mở lịch luôn (iPhone tự mở).
document.addEventListener('click', (e) => {
  if (e.target.matches('[data-week-date]')) try { e.target.showPicker?.(); } catch {}
});

// Khi đang sửa thì hiện số thô (1030), rời ô thì hiện có dấu chấm (1.030).
document.addEventListener('focusin', (e) => {
  if (e.target.matches('[data-balance]')) e.target.value = digits(e.target.value);
});
document.addEventListener('focusout', (e) => {
  const input = e.target;
  if (!input.matches('[data-balance]')) return;
  const d = digits(input.value);
  input.value = d === '' ? '' : fmt(Number(d));
  // Máy khác đã đổi bố cục buổi trong lúc đang gõ: vẽ lại khi không còn ô nào được chọn
  // (Enter "Tiếp" chuyển sang ô kế tiếp thì vẫn chờ).
  if (pull.pendingRender) setTimeout(() => {
    if (pull.pendingRender && !typing()) { pull.pendingRender = false; render(); }
  }, 0);
});

// Enter trên bàn phím số ("Tiếp") nhảy sang ô của người kế tiếp.
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Enter' || !e.target.matches('[data-balance]')) return;
  e.preventDefault();
  const all = [...document.querySelectorAll('[data-balance]')];
  const next = all[all.indexOf(e.target) + 1];
  if (next) next.focus();
  else e.target.blur();
});

// Bàn phím iOS không thu nhỏ layout viewport: tự đo để đẩy bottom sheet lên trên bàn phím.
if (window.visualViewport) {
  const vv = window.visualViewport;
  const update = () => {
    const kb = Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop));
    document.documentElement.style.setProperty('--kb', `${kb}px`);
    document.documentElement.classList.toggle('kb-open', kb > 80);
  };
  vv.addEventListener('resize', update);
  vv.addEventListener('scroll', update);
}

// Ẩn app thì đóng luồng SSE (iOS cũng tự cắt), mở lại thì nối lại và lấy dữ liệu mới.
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden') {
    flushSave().catch(() => {});
    disconnectEvents();
  } else {
    connectEvents();
    schedulePull(0);
  }
});
// Dự phòng khi proxy/mạng chặn SSE.
setInterval(() => { if (document.visibilityState === 'visible') schedulePull(0); }, 60000);

window.addEventListener('beforeunload', (e) => {
  if (save.dirty.size || save.busy) {
    flushSave().catch(() => {});
    e.preventDefault();
  }
});

render();
reload();
checkAuth();
if (document.visibilityState === 'visible') connectEvents();
