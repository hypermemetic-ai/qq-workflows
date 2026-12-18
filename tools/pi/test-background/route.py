"""Installed T3 + Pi + router, isolated homes, inert identities and loopback IO only."""
import base64
import fcntl
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import subprocess
import threading
import time
import uuid


def test(h, project=None):
    home, data, base = h.home, h.data, h.base
    assert home.is_relative_to(Path(os.environ['QQ_JOB_TMP'])) and h.env['HOME'] == str(home)
    config = data/'settings.json'
    settings = json.loads(config.read_text())
    # Exercise the same selector functions and actual account/read RPC shape,
    # relocating absolute deployment paths, never invoking main() or usage().
    root = Path.home()
    router = (root/'.local/bin/codex-route').read_text()
    assert str(root) in router and 'if __name__ == "__main__"' in router
    router = router.replace(str(root), str(home)).replace('/home/linuxbrew/.linuxbrew/bin/codex', '/nonexistent')
    assert str(root) not in router
    private = home/'.local/share/codex-route'
    private.mkdir(parents=True)
    shutil.copyfile(root/'.local/share/codex-route/safe_switch.py', private/'safe_switch.py')
    (home/'.local/bin/codex-route').write_text(router)
    (home/'.local/state/codex-route').mkdir(parents=True)
    exclude = home/'.config/codex-route/exclude'
    exclude.parent.mkdir(parents=True)
    homes = {name: home/path for name, path in [('pro','.codex'), ('company','.codex-comp1'), ('astra','.codex-astra')]}
    for folder in homes.values():
        folder.mkdir()
    codex = h.script(home/'bin/codex', '''
[ "$1" = app-server ] || exit 1
exec python3 -IB -c '
import json, os, sys
from pathlib import Path
p = Path(os.environ["CODEX_HOME"])
assert p.parent == Path.home() and Path.cwd() == p
assert not any(k.startswith(("T3_", "OPENAI_", "PI_")) for k in os.environ)
for line in sys.stdin:
    q = json.loads(line)
    if q.get("method") == "account/read" and q["params"] == {"refreshToken":True}:
        with (Path.home()/"refreshes").open("a") as f: print(p.name,file=f)
        if (p/"next").exists(): (p/"next").replace(p/"auth.json")
        print(json.dumps({"id":q["id"],"result":{}}),flush=True)
        break
'
''')
    if project:
        # The route fixture above is only a refresh endpoint. Actual T3 turns
        # need a scripted app-server, including during discovery before restart.
        codex = h.script(home/'bin/scripted-codex',
            f'exec python3 -IB "{h.src}/codex-peer.py" {h.effort} "$@" 2>>"$HOME/codex.log"')
    cfg = {'binaryPath':codex}
    settings['providerInstances']['codex'] = dict(driver='codex', enabled=True, config=cfg)

    def select(name):
        cfg.pop('shadowHomePath', None)
        if name != 'pro':
            cfg['shadowHomePath'] = str(homes.get(name,home/'unrecognized'))
        tmp = config.with_suffix('.new')
        tmp.write_text(json.dumps(settings))
        tmp.replace(config)

    def label(name, version='initial', lifetime=360000):
        payload = {'https://api.openai.com/auth': {'chatgpt_account_id':'dummy-'+name},
                   'exp':int(time.time())+lifetime, 'label':version}
        return 'test.' + base64.b64encode(json.dumps(payload).encode()).decode() + '.notasignature'

    def store(name, version='initial', lifetime=360000, file='auth.json'):
        path = homes[name]/file
        value = label(name,version,lifetime)
        path.write_text(json.dumps(dict(tokens=dict(access_token=value,account_id='dummy-'+name,
                                                     refresh_token='must-remain-private'))))
        path.chmod(0o600)
        return value

    expected = {k:store(k) for k in homes}
    initial = {k:(p/'auth.json').read_bytes() for k,p in homes.items()}
    # The pre-migration profile must be ignored even if it is still signed in.
    legacy = base/'agent/auth.json'
    legacy.parent.mkdir()
    old = json.dumps({'openai-codex':dict(type='oauth',access=label('independent'),refresh='unused',expires=0)})
    legacy.write_text(old)
    legacy.chmod(0o600)
    select('pro')
    exclude.write_text('')
    seen, errors, fast_wire = [], [], []
    phase = 'start'
    target = 'pro'
    child_ran = threading.Event()
    stopped = threading.Event()

    class Receiver(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args): pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers['Content-Length']))
            if self.headers.get('Content-Encoding') == 'zstd':
                body = subprocess.check_output(['zstd','-qd'], input=body)
            req = json.loads(body)
            worker = 'This is the execution part of the task.' in json.dumps(req)
            seen.append((phase,worker))
            count = seen.count((phase,worker))
            # Match the actual compressed POST, including retries, rather
            # than the provider's reply or a marker read after the request.
            hint = self.headers.get_all('X-Codex-Routing-Hint', [])
            priority = req.get('service_tier') == 'priority'
            if hint != (['model=gpt-6.3-astra;tier=priority'] if priority else []):
                errors.append(('routing hint', phase, worker, count))
            if priority:
                fast_wire.append((worker, self.headers.get('Content-Encoding')))
            tools = req.get('tools',[]) + [t for m in req['input'] for t in m.get('tools',[])]
            names = [t['name'] for t in tools if not t['name'].startswith('mcp__')]
            # The disposable project isn't registered for history or messages.
            expected_tools = ['execute','git','manage_execution','report_issue']
            if phase != 'project' and not worker and sorted(names) != expected_tools:
                errors.append(('architect declarations', names))
            if worker and set(names).intersection(expected_tools):
                errors.append('architect tool in worker')
            routes = [target]
            if phase == 'child-switch':
                # Replace the route during the worker's first inference. Its
                # next request and the parent's delivery must use the new
                # account. The parent's dispatch reply may be in flight.
                if worker and count == 1:
                    select('company')
                elif worker or count >= 3:
                    routes = ['company']
                elif count == 2:
                    routes.append('company')
            if not (self.path == '/codex/responses'
                    and any(k in expected and self.headers.get('ChatGPT-Account-ID') == 'dummy-'+k
                            and self.headers.get('Authorization') == 'Bearer '+expected[k] for k in routes)
                    and req['model'] == 'gpt-6.3-astra' and b'notasignature' not in body
                    and req['reasoning']['effort'] == h.effort
                    and (priority if phase in ('child-pro','401') else 'service_tier' not in req)):
                errors.append(phase)
            if phase.startswith('401') and count == 1:
                if phase == '401':
                    # An in-flight POST keeps the serialized tier on retry.
                    # Only the next inference can follow a changed setting.
                    marker.unlink()
                    expected[target] = store(target,'rotated',file='next')
                elif phase == '401-switch':
                    select('company')
                self.send_error(401)
                return
            if phase == 'cancel':
                child_ran.set()
                stopped.wait(10)
                return
            key = uuid.uuid4().hex
            def call(tool, **args):
                return dict(type='function_call',id='fc_'+key,call_id='call_'+key,name=tool,
                            arguments=json.dumps(args),status='completed')
            if phase == 'project':
                try:
                    item = project.answer(req, tools, worker, count, call)
                except Exception as exc:
                    errors.append((worker, count, repr(exc)))
                    self.send_error(400)
                    return
            elif phase.startswith('child') and count == 1:
                if worker:
                    last = req['input'][-1]
                    if last['role'] != 'user' or last['content'][0]['text'] != '[Architect] Assignment: Read second.':
                        errors.append('worker focus')
                    item = call('read',path='second')
                else:
                    # Codex can carry schemas in developer additional_tools items.
                    schemas = [t['parameters'] for t in tools if t.get('name') in ('execute','execute_outcome')]
                    if len(schemas)!=1 or set(schemas[0]['properties'])!={'task','constraints','continues'} or schemas[0]['required']!=['task']:
                        errors.append('dispatch schema')
                    item = (call('execute',title='Check the source',assignment='Verify the selected fixture.',outcome='Read second.')
                            if phase=='child-astra' else call('execute',task='Read second.'))
            elif phase.startswith('child') and not worker and count == 3:
                request = re.findall(r'Checked execution ([0-9a-f-]{36})',json.dumps(req['input']))[-1]
                item = call('manage_execution',request=request,action='accept',instruction='Checked fixture')
            else:
                item = None
            if not isinstance(item, dict):
                item = dict(type='message',id='msg_'+key,role='assistant',status='completed',
                            content=[dict(type='output_text',text=item or 'done',annotations=[])])
            events = [{'type':'response.created','response':{'id':'resp_'+key}},
                      {'type':'response.output_item.done','item':item,'output_index':0},
                      {'type':'response.completed','response':{'status':'completed','id':'resp_'+key,'output':[item]}}]
            if phase == 'child-pro':
                events[-1]['response']['service_tier'] = 'priority' if worker else 'default'
            out = ''.join('event: '+e['type']+'\ndata: '+json.dumps(e)+'\n\n' for e in events).encode()
            self.send_response(200)
            self.send_header('Content-Type','text/event-stream')
            self.send_header('Content-Length',str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    server = http.server.ThreadingHTTPServer if project else http.server.HTTPServer
    httpd = server(('127.0.0.1',0), Receiver)
    threading.Thread(target=httpd.serve_forever,daemon=True).start()
    # Intercept only synthetic credentials in the disposable Pi binary, not
    # through a configurable endpoint or test-only switch in the extension.
    (home/'restrict.ts').write_text('''
export default function restrict(pi) {
pi.on("session_start", () => {
const send = global.fetch;
global.fetch = (url,o) => {
  if (new URL(url.url || url).hostname === '127.0.0.1') return send(url,o); // T3 MCP
  if (url !== 'https://chatgpt.com/backend-api/codex/responses' || o.redirect !== 'error' ||
      !o.headers.get('authorization').endsWith('.notasignature')) throw Error('unexpected request');
  return send('http://127.0.0.1:%d/codex/responses',o);
};
global.WebSocket = class { constructor(){throw Error('websocket not permitted')} };
});
}
''' % httpd.server_port)
    h.script(base/'runtime/1.10.0/node_modules/.bin/pi',f'''
[ -z "${{QQ_PI_PRIORITY-}}" ] || exit 5
if [ "$1" = --provider ]; then
  if [ -n "${{T3CODE_THREAD_ID-}}" ]; then echo "$$ $T3CODE_THREAD_ID" >> "$HOME/pids"; fi
  set -- "$@" --extension "$HOME/restrict.ts"
fi
exec {h.pi} "$@" 2>>"$HOME/pi.log"
''')
    def session():
        return h.db.execute("select json_extract(payload_json,'$.nativeThreadRef.nativeId') "
                            "from orchestration_v2_projection_provider_threads where thread_id=?",(parent,)).fetchone()[0]

    def send(*args):
        h.run(h.node,h.src/'send.mjs',h.binary,str(h.port),parent,*args)

    def turn(name,account,end='completed',requests=1):
        nonlocal phase,target
        phase,target = name,account
        select(account)
        before = len(h.states(parent))
        send(name)
        n = before + (2 if name.startswith('child') else 1)
        h.wait(lambda: len(h.states(parent)) >= n and h.states(parent)[-1] in ('failed','completed'),18)
        assert h.states(parent)[-1] == end and session() == original, (name,h.states(parent))
        assert sum(p == name for p,w in seen) == requests and not errors, (name,seen,errors)
        print(name,account,end,requests,flush=True)

    h.log = open(os.devnull,'wb')
    try:
        check = [h.wrapper,'auth','check','--provider','openai-codex','--json','--no-refresh']
        assert json.loads(h.run(*check))['status'] == 'ready'
        h.run('git','init','-q')
        h.launch()
        (home/'id').write_text(re.search(r'Added project ([a-f0-9-]+)',h.run(h.binary,'project','add','.'))[1])
        h.db = sqlite3.connect((data/'statev2.sqlite').as_uri()+'?mode=ro')
        parent = json.loads(h.run(h.binary,'thread','start','.','fresh','--provider','piWorkflows',
                                  '--model','openai-codex/gpt-6.3-astra','--json'))['threadId']
        h.wait(lambda: h.states(parent) in (['completed'],['failed']),16)
        assert h.states(parent) == ['completed'] and seen == [('start',False)] and not errors
        original = session()
        assert Path(original).is_relative_to(legacy.parent/'sessions')
        turn('same','company')
        turn('reverse','pro')
        turn('third','astra')
        turn('child-astra','astra',requests=6)
        if project:
            phase = 'project'
            project.test(h, settings, parent, original, errors)
            assert not errors and not (home/'refreshes').exists()
            assert all((p/'auth.json').read_bytes() == initial[k] for k,p in homes.items())
            settings.update(json.loads(config.read_text()))
            cfg = settings['providerInstances']['codex']['config']
            turn('reopened','company')
            print('PASS:',h.effort,'standard;', len(seen), 'serialized requests on both profiles; synthetic Codex route')
            return
        assert not (home/'legacy-tier-seen').exists()
        # Resume through the previous T3 registration. Neither the existing
        # conversation nor any new worker may request Fast on its behalf.
        settings['providerInstances']['piWorkflows']['environment'] = [
            dict(name='QQ_PI_PRIORITY', value='1', sensitive=False)]
        select('astra')
        h.restart()
        turn('reopened','company')
        assert (home/'legacy-tier-seen').exists()
        turn('child-company','company',requests=6)
        directory = home/'.local/state/codex-route/pi-fast'
        directory.mkdir(mode=0o700)
        project_id = (home/'id').read_text().strip()
        def actor(thread):
            return hashlib.sha256(f'{project_id}\0{thread}'.encode()).hexdigest()
        marker = directory/actor(parent)
        marker.touch(mode=0o600)
        turn('child-pro','pro',requests=6)
        marker.unlink()
        assert sorted(fast_wire) == [(False,'zstd')]*4 + [(True,'zstd')]*2, fast_wire
        child, = h.db.execute('SELECT child_thread_id FROM orchestration_v2_projection_subagents '
                              'WHERE thread_id=? ORDER BY rowid DESC LIMIT 1',(parent,)).fetchone()
        saved = {}
        for role,thread,tier in [('architect',parent,'default'),('worker',child,'priority')]:
            path = directory/f'last-{role}.json'
            saved[path] = path.read_bytes()
            record = json.loads(saved[path])
            assert path.stat().st_mode & 0o777 == 0o600 and record.pop('at').endswith('Z')
            assert record == dict(actor=actor(thread), requested='priority', reported=tier)
        turn('child-switch','pro',requests=6)
        assert all(path.read_bytes() == value for path,value in saved.items())
        assert sum(p=='child-switch' and w for p,w in seen)==2
        assert sum(w for _,w in seen)==8 and len(list((base/'requests').glob('*/result-0')))==4
        assert all((p/'auth.json').read_bytes() == initial[k] for k,p in homes.items())
        store('astra','expired',-60)
        with (home/'.local/state/codex-route/lock').open('w') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            turn('refresh-busy','astra','failed',0)
        assert not (home/'refreshes').exists()
        expected['astra'] = store('astra','new',file='next')
        turn('expired','astra')
        marker.touch(mode=0o600)
        turn('401','company',requests=2)
        assert not marker.exists() and fast_wire[6:] == [(False,'zstd')]*2
        turn('401-no-replacement','pro','failed')
        turn('401-throttled','company','failed')  # Router refresh spacing already applies.
        turn('401-switch','astra','failed')
        assert (home/'refreshes').read_text().splitlines() == ['.codex-astra','.codex-comp1','.codex']
        exclude.write_text('company')
        turn('excluded','company','failed',0)
        exclude.write_text('')
        turn('unknown','missing','failed',0)
        cfg['homePath'] = str(home/'other')
        turn('override','pro','failed',0)
        cfg.pop('homePath')
        credential = homes['company']/'auth.json'
        credential.chmod(0o644)
        turn('insecure','company','failed',0)
        credential.chmod(0o600)
        credential.write_bytes(credential.read_bytes().replace(b'dummy-company',b'dummy-wrong'))
        turn('mismatched','company','failed',0)
        credential.unlink()
        turn('absent','company','failed',0)
        (homes['company']/'auth.json').write_text('invalid')
        (homes['company']/'auth.json').chmod(0o600)
        turn('invalid','company','failed',0)
        turn('recover','pro')
        phase = 'cancel'
        send('cancel probe')
        assert child_ran.wait(10)
        send()
        h.wait(lambda:h.states(parent)[-1]=='interrupted')
        stopped.set()
        assert not errors and legacy.read_text()==old
        assert json.loads((base/'routed/auth.json').read_text())=={}
        for folder in [base/'requests',legacy.parent/'sessions',base/'routed']:
            for path in folder.rglob('*'):
                if path.is_file():
                    content = path.read_bytes()
                    assert b'notasignature' not in content and b'must-remain-private' not in content
        print('PASS:', h.effort, 'standard unless selected; Fast payload and hint on parent, child and retry; raw response tiers;', len(seen), 'requests including', sum(w for _,w in seen), 'worker requests')
        print('PASS: installed T3/Pi, three Codex homes and workers, new/resumed, expiry, 401, fail closed, Stop')
    except Exception:
        print('Failed phase:',phase,'synthetic observations:',seen,'mismatches:',errors)
        raise
    finally:
        stopped.set()
        if getattr(h,'server',None) and h.server.poll() is None:
            os.killpg(h.server.pid,signal.SIGTERM)
            h.server.wait(8)
        httpd.shutdown()
        httpd.server_close()
        h.log.close()
