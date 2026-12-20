#!/usr/bin/env node
import { spawn, spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { homedir } from 'node:os';
import { fileURLToPath } from 'node:url';

const INSTANCE = 'claudeAgent';
const args = process.argv.slice(2);
const homeIndex = args.indexOf('--t3-home');
const t3Home = homeIndex < 0 ? process.env.T3CODE_HOME || resolve(homedir(), '.t3') : args[homeIndex + 1];
if (homeIndex >= 0) args.splice(homeIndex, 2);
if (!t3Home || args.includes('--help')) {
  console.log('Usage: node scripts/verify-t3-openspec.mjs [--t3-home PATH] [WORKSPACE ...]');
  process.exit(t3Home ? 0 : 1);
}
const workspaces = args.map(p => resolve(p));

function checkSettings() {
  const installer = fileURLToPath(new URL('./install-t3-openspec.py', import.meta.url));
  const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
  const check = spawnSync(python, ['-IB', installer, '--settings-only', '--check', '--t3-home', t3Home],
    { stdio: 'inherit' });
  if (check.error) throw check.error;
  if (check.status !== 0) throw new Error('Check the legacy Claude launch arguments.');
}

// The initialize control request reports account, models and discovered skills.
// Standard input then closes without a user message, so no model turn starts.
function initialize(binary, workspace) {
  const child = spawn(binary, [
    '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
  ], { cwd: workspace, stdio: ['pipe', 'pipe', 'pipe'] });
  return new Promise((resolveResponse, reject) => {
    let buffer = '', diagnostic = '', settled = false;
    const finish = (error, result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      child.stdin.end();
      child.kill('SIGTERM');
      setTimeout(() => child.kill('SIGKILL'), 1500).unref();
      if (error) reject(error); else resolveResponse(result);
    };
    const timer = setTimeout(() => finish(new Error(`${workspace}: initialize timed out`)), 60000);
    child.stderr.on('data', chunk => { diagnostic = (diagnostic + chunk).slice(-2000); });
    child.on('error', error => finish(error));
    child.on('exit', code => finish(new Error(`claude exited (${code}) before initializing`
      + (diagnostic.includes('Error') ? '; it reported a startup error' : ''))));
    child.stdout.on('data', chunk => {
      buffer += chunk;
      for (let end; (end = buffer.indexOf('\n')) >= 0;) {
        const line = buffer.slice(0, end); buffer = buffer.slice(end + 1);
        let message;
        try { message = JSON.parse(line); } catch { continue; }
        if (message.type !== 'control_response' || message.response?.request_id !== 'verify-init') continue;
        if (message.response.subtype !== 'success') finish(new Error(`initialize: ${message.response.error ?? 'failed'}`));
        else finish(null, message.response.response);
      }
    });
    child.stdin.write(JSON.stringify({
      type: 'control_request', request_id: 'verify-init', request: { subtype: 'initialize' },
    }) + '\n');
  });
}

try {
  checkSettings();
  for (const workspace of workspaces) {
    const data = readFileSync(resolve(t3Home, 'userdata/settings.json'), 'utf8').replace(/^\uFEFF/, '');
    const claude = JSON.parse(data).providerInstances?.[INSTANCE];
    if (claude?.enabled === false) throw new Error('Claude is disabled');
    const response = await initialize(claude?.config?.binaryPath || 'claude', workspace);
    if (!response.account) throw new Error('Claude Code has no authenticated account');
    console.log(`Claude initialized in ${workspace}`);
  }
  console.log('No model turn was started.');
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
