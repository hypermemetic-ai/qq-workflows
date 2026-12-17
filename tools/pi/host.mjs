// One opt-in Pi instance on infer1. Never replace the provider map, switch
// an existing conversation, issue a prompt or read another client's login.
import { execFileSync } from 'node:child_process';
import { readFileSync, realpathSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { homedir, networkInterfaces } from 'node:os';
import { isIP } from 'node:net';
import { isDeepStrictEqual } from 'node:util';

const home = resolve(process.env.T3CODE_HOME || join(homedir(), '.t3'));
const path = join(homedir(), 'projects/qq-workflows/tools/pi/pi-architect');
const instanceId = 'piWorkflows';
const instance = {
  driver: 'pi', displayName: 'Pi Workflows', enabled: true,
  config: { binaryPath: path, launchArgs: '' },
  environment: ['QQ_PI_EFFORT=xhigh', 'QQ_PI_WORKSPACE=1',
    'QQ_PI_PROJECT_ID=f222c9ae-9138-4e9e-aed8-ac655b6ee144'].map(entry => {
    const [name, value] = entry.split('=');
    return { name, value, sensitive: false };
  }),
};
// Existing instances keep the original registration until drained. Changing
// a provider instance in place would stop its active processes. The launcher
// discards this obsolete variable. Still compare every other field exactly.
const legacyInstance = { ...instance, environment: [
  { name: 'QQ_PI_PRIORITY', value: '1', sensitive: false }, ...instance.environment,
] };
const add = { operation: 'create', instanceId, instance };
const remove = { operation: 'remove', instanceId };
const mode = process.argv[2] ?? 'plan';
const fail = message => { throw new Error(message); };

async function request(socket, tag, payload) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => finish(new Error('RPC timeout. Check the instance before retrying.')), 45000);
    const closed = () => finish(new Error('T3 disconnected. Check the instance before retrying.'));
    function finish(error, value) {
      clearTimeout(timer);
      socket.removeEventListener('message', handler);
      socket.removeEventListener('close', closed);
      error ? reject(error) : resolve(value);
    }
    function handler(event) {
      try {
        for (const row of [JSON.parse(event.data)].flat()) {
          if (row._tag === 'Ping') socket.send('{"_tag":"Pong"}');
          if (row._tag !== 'Exit' || row.requestId !== id) continue;
          if (row.exit._tag === 'Success') finish(null, row.exit.value);
          else finish(new Error(tag + ' refused. Check scope and instance ID.'));
        }
      } catch { finish(new Error('Unexpected T3 reply')); }
    }
    const id = String(++serial);
    socket.addEventListener('message', handler);
    socket.addEventListener('close', closed);
    socket.send(JSON.stringify({ _tag: 'Request', id, tag, headers: [], payload }));
  });
}
let serial = 0;

async function run() {
  if (mode === 'plan') return console.log(JSON.stringify(add, null, 2));
  if (!['install','verify','remove-drained'].includes(mode) || process.argv.length !== 3)
    fail('Usage: node host.mjs [plan | install | verify | remove-drained]');
  const { pid, port, host, origin } = JSON.parse(readFileSync(join(home, 'userdata/server-runtime.json'), 'utf8'));
  const cli = realpathSync(join(homedir(), '.local/bin/t3'));
  if (!Number.isSafeInteger(pid) || !Number.isSafeInteger(port) || port < 1 || port > 65535 ||
      realpathSync('/proc/' + pid + '/exe') !== cli || statSync('/proc/' + pid).uid !== process.getuid())
    fail('Expected this user’s running T3 installation.');
  // A tailnet-only listener does not bind loopback. Never resolve a name or
  // send the setup bearer to a remote, wildcard or redirected endpoint.
  if (typeof host !== 'string' || !isIP(host) || host === '0.0.0.0' || host === '::' ||
      !Object.values(networkInterfaces()).flat().some(entry => entry?.address === host))
    fail('T3 must bind a specific local interface address.');
  const authority = (isIP(host) === 6 ? '[' + host + ']' : host) + ':' + port;
  if (origin !== 'http://' + authority) fail('Unexpected T3 runtime origin.');
  if (mode === 'install') {
    if (realpathSync(path) !== path || import.meta.dirname !== join(homedir(), 'projects/qq-workflows/tools/pi'))
      fail('Install from the main Workflows checkout.');
    try {
      execFileSync(path, ['auth','check','--provider','openai-codex','--json','--no-refresh'],
        { stdio: 'ignore', timeout: 10000 });
    } catch { fail('Codex route or Pi launcher unavailable. No settings changed.'); }
  }
  const auth = (...args) => execFileSync(cli, ['auth','session',...args,'--base-dir',home],
    { encoding:'utf8', stdio:['ignore','pipe','pipe'], timeout:10000 });
  const scopes = ['--scope','orchestration:read'];
  if (mode !== 'verify') scopes.push('--scope','providers:manage');
  const issued = JSON.parse(auth('issue',...scopes,'--ttl','2m','--label','Pi Workflows setup','--json'));
  let socket;
  try {
    // Node's built-in WebSocket rejects HTTP redirects during the handshake.
    socket = new WebSocket('ws://' + authority + '/ws?orchestrationProtocol=2',
      { headers: { authorization: 'Bearer ' + issued.token } });
    await new Promise((ok, reject) => {
      const timer = setTimeout(() => reject(new Error('T3 handshake timeout')), 5000);
      socket.onopen = () => { clearTimeout(timer); ok(); };
      socket.onerror = () => { clearTimeout(timer); reject(new Error('T3 handshake failed')); };
    });
    const change = mutation => request(socket, 'server.updateSettings', { patch: {}, providerInstanceMutation: mutation });
    // Compare only our entry. Never remove an instance somebody repurposed.
    const settings = mode === 'install' ? await change(add) : await request(socket, 'server.getSettings', {});
    const registered = settings.providerInstances[instanceId];
    if (!isDeepStrictEqual(registered, instance) &&
        (mode === 'install' || !isDeepStrictEqual(registered, legacyInstance)))
      fail('Named Pi settings missing or different. Inspect the instance before proceeding.');
    if (mode === 'install') {
      console.log('Created ' + instanceId + '. Checking discovery.');
    }
    if (mode === 'remove-drained') {
      const after = await change(remove);
      if (Object.hasOwn(after.providerInstances, instanceId)) fail('Removal unconfirmed.');
      return console.log('Removed ' + instanceId);
    }
    const result = await request(socket, 'server.refreshProviders', { instanceId, fresh: true });
    const pi = result.providers.find(p => p.instanceId === instanceId);
    if (pi?.driver !== 'pi' || pi.displayName !== instance.displayName)
      fail('Named Pi instance missing or different.');
    const model = pi.models.find(m => m.slug === 'openai-codex/gpt-6.3-astra');
    const levels = model?.capabilities.optionDescriptors.find(d => d.id === 'thinking')?.options ?? [];
    if (!pi.enabled || !pi.installed || pi.status !== 'ready' || pi.auth?.status !== 'authenticated' ||
        !levels.some(o => o.id === 'xhigh' && o.isDefault))
      fail('Named instance exists but Astra xhigh discovery failed. No thread was switched.');
    console.log('Discovered ' + instanceId + ' ' + model.slug + ' xhigh. No inference tested.');
  } finally {
    socket?.close();
    try { auth('revoke',issued.sessionId); }
    catch { fail('Setup session revocation unconfirmed. Its expiry is two minutes.'); }
  }
}

run().catch(error => {
  console.error(error.code ? 'Local T3 setup failed.' : error.message);
  process.exitCode = 1;
});
