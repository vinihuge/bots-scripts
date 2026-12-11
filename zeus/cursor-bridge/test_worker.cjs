const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
let sent;
let returned;
let pairing = {label: 'Profile 2', session: 'local-session'};
let generation = null;
let alarm;
let calls = [];
const chrome = {
  runtime: {
    id: 'id', getURL: x => 'chrome-extension://id/' + x,
    onMessage: {addListener: fn => { returned = fn; }},
    onInstalled: {addListener: () => {}}, onStartup: {addListener: () => {}},
    sendNativeMessage: async (_host, msg) => {
      sent = msg; calls.push(msg);
      if (msg.op === 'pending') return {ok: true, generation};
      if (msg.op === 'pair') return {ok: true, session: 'new-session'};
      return {ok: true};
    }
  },
  storage: {local: {get: async () => ({pairing}),
    set: async value => { pairing = value.pairing; }, remove: async () => { pairing = undefined; }}},
  alarms: {create: () => {}, get: async () => true, onAlarm: {addListener: fn => {alarm = fn;}}}
};
const context = vm.createContext({chrome, console, Date, TextDecoder, Uint8Array, AbortController, setTimeout, clearTimeout,
  fetch: async () => ({ok: true, headers: {get: () => '0'}, body: {getReader: () => {
    const payload = Buffer.from(JSON.stringify(fixture()));
    let done = false;
    return {read: async () => done ? {done: true} : (done = true, {done: false, value: payload})};
  }}})});
vm.runInContext(fs.readFileSync(path.join(__dirname, 'extension/worker.js'), 'utf8'), context);
function fixture() { return {
  membershipType: 'Pro', isUnlimited: false,
  billingCycleStart: new Date(Date.now() - 86400000).toISOString(),
  billingCycleEnd: new Date(Date.now() + 86400000).toISOString(),
  individualUsage: {plan: {enabled: true, used: 12, limit: 80}},
  email: 'private@example.com', cookie: 'do-not-send', accessToken: 'do-not-send'
}; }
const clean = vm.runInContext('sanitize', context)(fixture());
assert.deepEqual(Object.keys(clean).sort(), ['used','limit','reset','plan','collectedAt'].sort());
assert.equal(clean.used, 12);
assert.equal(clean.limit, 80);
for (const bad of [
  {...fixture(), isUnlimited: true},
  {...fixture(), individualUsage: {plan: {enabled: true, used: NaN, limit: 10}}},
  {...fixture(), individualUsage: {plan: {enabled: true, used: 3, limit: 0}}},
  {...fixture(), membershipType: 'Pro\nprivate@example.com'}
]) assert.throws(() => vm.runInContext('sanitize', context)(bad));
(async () => {
  assert.equal(await vm.runInContext('refresh', context)(), 'collected');
  assert.equal(sent.op, 'meter');
  assert.equal(sent.label, 'Profile 2');
  assert.equal(JSON.stringify(sent).includes('private@example.com'), false);
  assert.equal(JSON.stringify(sent).includes('do-not-send'), false);
  generation = 'requested-generation';
  await vm.runInContext('refresh', context)();
  assert.equal(sent.generation, generation);
  assert.equal(calls.at(-2).op, 'pending');
  assert.equal(calls.at(-1).op, 'meter');
  generation = 'alarm-generation';
  alarm({name: 'meter'});
  await new Promise(resolve => setTimeout(resolve, 30));
  assert.equal(sent.generation, generation);
  assert.equal(pairing.session, 'local-session');
  assert.equal(returned({op: 'pair'}, {id: 'other', url: 'https://cursor.com'}, () => {}), undefined);
  console.log('worker sanitize, fake GET, native envelope: OK');
})().catch(e => {console.error(e); process.exitCode = 1;});
