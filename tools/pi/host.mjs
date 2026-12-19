// Opt-in Pi instances on infer1. Never replace the provider map, switch
// an existing conversation, issue a prompt or read another client's login.
import { execFileSync } from 'node:child_process';
import { readFileSync, realpathSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { homedir, networkInterfaces } from 'node:os';
import { isIP } from 'node:net';
import { isDeepStrictEqual } from 'node:util';

const home = resolve(process.env.T3CODE_HOME || join(homedir(), '.t3'));
const path = join(homedir(), 'projects/qq-workflows/tools/pi/pi-architect');
const workflows = {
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
const legacyInstance = { ...workflows, environment: [
  { name: 'QQ_PI_PRIORITY', value: '1', sensitive: false }, ...workflows.environment,
] };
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

// T3 0.1.16 replaces the entire project's override entry on a patch. Never
// echo a stale, possibly redacted entry back. Only create against a reserved
// switch. The instance itself is always disabled machine-wide.
function projectPlan([name, projectId, seat, effort, expected], shared = false) {
  if (home !== join(homedir(), '.t3') || realpathSync(path) !== path ||
      import.meta.dirname !== join(homedir(), 'projects/qq-workflows/tools/pi'))
    fail('Use the canonical Workflows checkout and T3 home.');
  const env = { QQ_PI_PROJECT_NAME: name, QQ_PI_PROJECT_ID: projectId,
    QQ_PI_WORKSPACE: '1', QQ_PI_EFFORT: effort };
  let check;
  try {
    check = JSON.parse(execFileSync('/usr/bin/python3', ['-IB', path, shared ? '--shared-plan' : '--project-plan', seat], {
      env: { HOME: homedir(), PATH: '/usr/bin:/bin', ...env }, timeout: 10000,
      stdio: ['ignore','pipe','pipe'], encoding: 'utf8',
    }));
  } catch { fail('Project, seat, checkout or registered guidance unavailable or mismatched.'); }
  if (shared) return {instanceId:'piWorkflows', effort, pin:check.pin, source:check.source, eligible:check.eligible};
  if (mode !== 'plan' && (expected !== check.pin || !check.enrolled))
    fail('Expected the reviewed plan pin and matching status-only Pi seat.');
  env.QQ_PI_PROJECT_PIN = check.pin;
  const instanceId = 'piProject-' + name;
  const instance = {driver:'pi', displayName:'Pi ' + name.toUpperCase(), enabled:false,
    config:{binaryPath:path, launchArgs:''},
    environment:Object.entries(env).map(([name,value]) => ({name,value,sensitive:false}))};
  function inspect(settings) {
    const registered = settings.providerInstances[instanceId];
    if (registered !== undefined && !isDeepStrictEqual(registered, instance))
      fail('Conflicting project provider. No replacement allowed.');
    const switches = Object.entries(settings.projectSettingsOverrides ?? {})
      .filter(([,p]) => Object.hasOwn(p.providerInstances ?? {}, instanceId));
    if (switches.some(([id,p]) => id !== projectId ||
        !isDeepStrictEqual(p.providerInstances[instanceId], {enabled:true})))
      fail('Conflicting project provider override.');
    return { registered: !!registered, scoped: switches.length === 1 };
  }
  return {instance, instanceId, effort, inspect, ...check};
}

async function run() {
  const [flag, ...args] = process.argv.slice(3);
  if (flag === '--shared' && mode === 'plan' && args.length === 4)
    return console.log(JSON.stringify(projectPlan(args,true),null,2));
  if (!['plan','install','verify','remove-drained'].includes(mode) ||
      (flag !== undefined && (flag !== '--project' || args.length !== (mode === 'plan' ? 4 : 5))))
    fail('Usage: node host.mjs plan --shared NAME PROJECT_ID THREAD EFFORT or [plan | install | verify | remove-drained] [--project NAME PROJECT_ID THREAD EFFORT [PIN]]');
  const project = flag ? projectPlan(args) : null;
  const {instanceId, instance, effort} = project ?? {instanceId:'piWorkflows', instance:workflows, effort:'xhigh'};
  const add = { operation:'create', instanceId, instance };
  const remove = { operation:'remove', instanceId };
  let local;
  if (project) {
    let stored;
    try { stored = JSON.parse(readFileSync(join(home,'userdata/settings.json'), 'utf8')); }
    catch { fail('Local T3 settings unreadable.'); }
    local = project.inspect(stored);
    if (!local.registered && project.referenced) fail('Missing provider still referenced by T3. Do not reuse the ID.');
    if (mode === 'plan') return console.log(JSON.stringify({ ...local, enrolled:project.enrolled,
      referenced:project.referenced, instanceId, effort, pin:project.pin, machineEnabled:false }, null, 2));
    if (mode === 'remove-drained') {
      if (project.referenced) fail('Keep the provider: T3 still references it.');
      if (!local.registered) return console.log('Absent: ' + instanceId);
      fail('T3 has no conditional, drained project removal. Keep the registration.');
    }
    if (!local.scoped) fail('Missing exclusive project switch. T3 cannot conditionally patch project overrides.');
  }
  if (mode === 'plan') return console.log(JSON.stringify(add, null, 2));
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
      const env = project ? {HOME:homedir(), PATH:process.env.PATH,
        ...Object.fromEntries(instance.environment.map(v => [v.name, v.value]))} : process.env;
      execFileSync(path, ['auth','check','--provider','openai-codex','--json','--no-refresh'],
        { env, stdio: 'ignore', timeout: 10000 });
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
    let settings;
    if (project) {
      const {environment} = await request(socket, 'server.getConfig', {});
      if (environment?.capabilities?.projectProviderInstanceOverrides !== true ||
          environment.environmentId !== readFileSync(join(home,'userdata/environment-id'), 'utf8').trim())
        fail('Wrong T3 host or missing project override support.');
      settings = await request(socket, 'server.getSettings', {});
      const current = project.inspect(settings);
      if (!isDeepStrictEqual(current, local)) fail('Project registration changed. Reconcile before continuing.');
      if (!current.registered && mode === 'install') {
        if (projectPlan(args).referenced) fail('Project provider ID is in use.');
        settings = await change(add);
        if (!project.inspect(settings).scoped) fail('Scope changed during creation. Check settings.');
      }
    } else settings = mode === 'install' ? await change(add) : await request(socket, 'server.getSettings', {});
    const registered = settings.providerInstances[instanceId];
    if (!isDeepStrictEqual(registered, instance) &&
        (project || mode === 'install' || !isDeepStrictEqual(registered, legacyInstance)))
      fail('Named Pi settings missing or different. Inspect the instance before proceeding.');
    if (mode === 'install') console.log('Registered ' + instanceId + '. Checking discovery.');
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
        !levels.some(o => o.id === effort && o.isDefault))
      fail('Named instance exists but Astra ' + effort + ' discovery failed. No thread was switched.');
    if (project) {
      const after = project.inspect(await request(socket, 'server.getSettings', {}));
      if (!after.registered || !after.scoped) fail('Project registration changed during discovery.');
      projectPlan(args); // Recheck seat, guidance and absence of grants after the RPCs.
    }
    console.log('Discovered ' + instanceId + ' ' + model.slug + ' ' + effort + '. No inference tested.');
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
