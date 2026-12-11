/* No content scripts, analytics, cookies API, account identifiers or raw response forwarding. */
const HOST = 'local.cursor_usage_meter';
const URL = 'https://cursor.com/api/usage-summary';

function validTime(value) {
  if (typeof value !== 'string' || value.length > 40 || !/(Z|[+-]\d\d:\d\d)$/.test(value)) throw Error('invalid cycle');
  const time = Date.parse(value);
  if (!Number.isFinite(time)) throw Error('invalid cycle');
  return time;
}

function sanitize(body) {
  if (!body || typeof body !== 'object' || body.isUnlimited !== false ||
      typeof body.membershipType !== 'string') throw Error('unsupported plan');
  const plan = body.membershipType;
  if (!/^[A-Za-z0-9_ -]{1,40}$/.test(plan)) throw Error('invalid plan');
  const usage = body.individualUsage?.plan;
  if (!usage || usage.enabled !== true ||
      typeof usage.used !== 'number' || typeof usage.limit !== 'number' ||
      !Number.isFinite(usage.used) || !Number.isFinite(usage.limit) ||
      usage.used < 0 || usage.limit <= 0 || usage.used > 1e12 || usage.limit > 1e12) throw Error('invalid meter');
  let reset = null;
  const start = validTime(body.billingCycleStart);
  const end = validTime(body.billingCycleEnd);
  const time = Date.now();
  if (start <= time && time < end && end - time < 401 * 86400000) reset = new Date(end).toISOString();
  return {used: usage.used, limit: usage.limit, reset, plan, collectedAt: new Date(time).toISOString()};
}

async function native(message) {
  return chrome.runtime.sendNativeMessage(HOST, message);
}

async function refresh() {
  const {pairing} = await chrome.storage.local.get('pairing');
  if (!pairing || !['Profile 2', 'Profile 3', 'Profile 4'].includes(pairing.label)) return 'not paired';
  try {
    const pending = await native({op: 'pending', label: pairing.label, session: pairing.session});
    if (!pending?.ok) {
      if (pending?.error === 'pairing revoked') await chrome.storage.local.remove('pairing');
      return 'bridge unavailable';
    }
    const generation = pending.generation;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 20000);
    let chunks = [], bytes = 0;
    try {
      const response = await fetch(URL, {method: 'GET', credentials: 'include', redirect: 'error',
        cache: 'no-store', signal: controller.signal, headers: {'Accept': 'application/json'}});
      if (!response.ok || response.type === 'opaqueredirect') throw Error('Cursor unavailable');
      const size = Number(response.headers.get('content-length') || 0);
      if (size > 65536) throw Error('response too large');
      const reader = response.body.getReader();
      for (;;) {
        const {done, value} = await reader.read();
        if (done) break;
        bytes += value.byteLength;
        if (bytes > 65536) { await reader.cancel(); throw Error('response too large'); }
        chunks.push(value);
      }
    } finally { clearTimeout(timeout); }
    const raw = new Uint8Array(bytes);
    let offset = 0;
    for (const chunk of chunks) { raw.set(chunk, offset); offset += chunk.byteLength; }
    const message = {op: 'meter', label: pairing.label, session: pairing.session,
      meter: sanitize(JSON.parse(new TextDecoder('utf-8', {fatal: true}).decode(raw)))};
    if (generation !== null) message.generation = generation;
    const result = await native(message);
    if (!result?.ok) {
      if (result?.error === 'pairing revoked') await chrome.storage.local.remove('pairing');
      throw Error('bridge rejected meter');
    }
    return 'collected';
  } catch (_) {
    // Never log URL, response, headers, cookies, account, native error or JSON.
    return 'unavailable';
  }
}

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.id !== chrome.runtime.id || sender.url !== chrome.runtime.getURL('popup.html')) return;
  if (message?.op === 'pair' && ['Profile 2', 'Profile 3', 'Profile 4'].includes(message.label) &&
      typeof message.code === 'string' && message.code.length <= 128) {
    (async () => {
      try {
        const result = await native({op: 'pair', label: message.label, code: message.code});
        if (!result?.ok || typeof result.session !== 'string') return 'pairing rejected';
        await chrome.storage.local.set({pairing: {label: message.label, session: result.session}});
        return await refresh();
      } catch (_) { return 'bridge unavailable'; }
    })().then(reply);
    return true;
  }
  if (message?.op === 'refresh') { refresh().then(reply); return true; }
  if (message?.op === 'unpair') {
    chrome.storage.local.remove('pairing').then(() => reply('Local pairing removed; revoke on host too.'));
    return true;
  }
});

chrome.runtime.onInstalled.addListener(() => chrome.alarms.create('meter', {periodInMinutes: 0.5}));
chrome.runtime.onStartup.addListener(() => chrome.alarms.create('meter', {periodInMinutes: 0.5}));
chrome.alarms.onAlarm.addListener(alarm => { if (alarm.name === 'meter') refresh(); });
chrome.alarms.get('meter').then(alarm => { if (!alarm) chrome.alarms.create('meter', {periodInMinutes: 0.5}); });
