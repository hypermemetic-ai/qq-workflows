"""On-demand, read-only view of Workflows Pi. No prompt disclosure or mailbox reads."""
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
from statistics import median
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import change_record as records
from change_record import require

# Same single registration as host.mjs. No caller-selected project, DB, path or Git ref.
PROJECT = 'f222c9ae-9138-4e9e-aed8-ac655b6ee144'
ROOT = Path.home() / 'projects/qq-workflows'
PI = Path.home() / '.local/share/qq-workflows/pi'
UUID = r'[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}'
LIMIT = 64


def authorize(db):
    env = os.environ
    require(env.get('QQ_PI_PROJECT_ID') == PROJECT and env.get('QQ_PI_WORKSPACE') == '1'
            and env.get('T3_PI_RUNTIME_MODE') == 'full-access' and not env.get('QQ_PI_REQUEST'),
            'Not a Workflows architect')
    rows = db.execute('''WITH active AS MATERIALIZED (
          SELECT * FROM orchestration_v2_projection_runs WHERE thread_id=? AND status='running' LIMIT 2)
        SELECT 1 FROM orchestration_v2_projection_threads t
        JOIN projection_projects q ON q.project_id=t.project_id
        JOIN orchestration_v2_projection_provider_threads p ON p.thread_id=t.thread_id
          AND p.provider_thread_id=json_extract(t.payload_json,'$.activeProviderThreadId')
        JOIN active r ON r.thread_id=t.thread_id AND r.provider_thread_id=p.provider_thread_id
        JOIN orchestration_v2_projection_run_attempts a ON a.run_id=r.run_id AND a.thread_id=t.thread_id
          AND a.attempt_id=json_extract(r.payload_json,'$.activeAttemptId') AND a.provider_thread_id=p.provider_thread_id
          AND a.status=r.status AND a.provider_instance_id=t.provider_instance_id
          AND json_extract(a.payload_json,'$.nativeThreadId')=json_extract(p.payload_json,'$.nativeThreadRef.nativeId')
        WHERE t.project_id=? AND q.workspace_root=? AND q.deleted_at IS NULL
          AND coalesce(json_extract(t.payload_json,'$.worktreePath'),q.workspace_root)=?
          AND t.runtime_mode='full-access' AND t.deleted_at IS NULL AND t.archived_at IS NULL AND q.archived_at IS NULL
          AND t.provider_instance_id='piWorkflows' AND p.provider_instance_id=t.provider_instance_id
          AND r.provider_instance_id=t.provider_instance_id AND r.status='running'
          AND p.driver='pi' AND p.owner_node_id IS NULL
          AND json_extract(p.payload_json,'$.nativeThreadRef.strength')='strong'
          AND json_extract(p.payload_json,'$.nativeThreadRef.nativeId')=?
          AND json_extract(t.payload_json,'$.lineage.relationshipToParent') IS NULL
          AND json_extract(t.payload_json,'$.delegatedFrom') IS NULL
          AND json_extract(t.payload_json,'$.forkedFrom') IS NULL
          AND NOT EXISTS (SELECT 1 FROM orchestration_v2_projection_subagents WHERE child_thread_id=t.thread_id)
        LIMIT 2''', (env.get('T3CODE_THREAD_ID'), PROJECT, str(ROOT), str(Path.cwd()),
                     env.get('QQ_PI_SESSION_FILE'))).fetchall()
    require(len(rows) == 1, 'No unique active Workflows primary')


def signed(folder, name):
    # Handoff.save: verify only the small grant/receipt. Never open the inherited snapshot.
    def private(path):
        st = path.lstat()
        require(path.resolve() == path and path.is_file() and st.st_uid == os.getuid()
                and not st.st_mode & 0o077 and st.st_size <= 65536, 'Invalid handoff')
        return path.read_bytes()
    tag, body = private(folder / name).split(b'\n', 1)
    data = f'{folder.name}:{name}:'.encode() + body
    require(hmac.compare_digest(tag, hmac.new(private(folder/'key'), data, sha256).hexdigest().encode()),
            'Invalid signature')
    return json.loads(body)


def origin(db, grant):
    # The dispatch's last owner is evidence of context, NOT necessarily its cause.
    # Only the app run actually opened by this exact human message is direct.
    rows = db.execute('''WITH recent AS MATERIALIZED (
          SELECT thread_id, run_id, ordinal, provider_thread_id, provider_instance_id,
            json_extract(payload_json,'$.activeAttemptId') AS attempt,
            json_extract(payload_json,'$.userMessageId') AS opener
          FROM orchestration_v2_projection_runs WHERE thread_id=? ORDER BY ordinal DESC LIMIT 256)
        SELECT r.run_id, r.ordinal, m.message_id, m.created_at FROM recent r
        -- Seek by attempt, not the whole thread once per candidate run.
        CROSS JOIN orchestration_v2_projection_provider_turns v ON r.attempt=v.run_attempt_id
          AND r.thread_id=+v.thread_id AND r.provider_thread_id=v.provider_thread_id
        CROSS JOIN orchestration_v2_projection_messages m ON m.message_id=r.opener
          AND m.run_id=r.run_id AND m.thread_id=r.thread_id
        WHERE r.provider_instance_id='piWorkflows'
          AND json_extract(v.payload_json,'$.nativeThreadRef.nativeId')=?
          AND json_extract(v.payload_json,'$.nativeThreadRef.strength')='strong'
          AND json_extract(v.payload_json,'$.nativeTurnRef.nativeId')=?
          AND json_extract(v.payload_json,'$.nativeTurnRef.strength')='strong'
          AND NOT coalesce(json_extract(v.payload_json,'$.promptDropped'),0)
          AND m.role='user' AND json_extract(m.payload_json,'$.createdBy')='user'
          AND json_extract(m.payload_json,'$.creationSource') IN ('mobile','desktop','web')
          AND json_extract(m.payload_json,'$.senderThreadId') IS NULL
          AND NOT EXISTS (SELECT 1 FROM orchestration_v2_projection_messages x
            WHERE x.thread_id=m.thread_id AND x.run_id=m.run_id AND x.role='user' AND x.message_id<>m.message_id)
        LIMIT 2''', (grant['thread'], grant['parentFile'], grant['owner'])).fetchall()
    if len(rows) != 1:
        return None
    run, ordinal, message, stamp = rows[0]
    key = sha256(f"{PROJECT}\0{grant['thread']}\0{message}".encode()).hexdigest()
    return dict(key=key, run=run, ordinal=ordinal, message=message, time=stamp, entry=grant['owner'])


def label(text, limit):
    # Only for matched display fields. Never shorten a brief or guess from history.
    if (isinstance(text, str) and 1 <= len(text) <= limit and text == text.strip()
            and text.isprintable() and re.fullmatch(r"[\w][\w .,+#&()'’-]*", text)
            and not re.match(r'(?i)^(?:private\b|confidential\b|report\b|check outcome$)', text)
            and not records.SENSITIVE.search(text)):
        return text
    return ''


def returned(folder, grant):
    # Never adopt an earlier result after a correction. Bound work even on
    # a damaged directory; only keep the receipt, not the worker's answer.
    for revision in range(LIMIT):
        try:
            (folder/f'steer-{revision+1}').lstat()
        except FileNotFoundError:
            break
        require(signed(folder, f'steer-{revision+1}')['revision'] == revision+1, 'Wrong revision')
    else:
        raise ValueError('Revision limit')
    receipt = signed(folder, f'result-{revision}')['receipt']
    require(receipt['status'] == 'returned' and receipt['revision'] == revision
            and receipt.get('continues') == grant.get('continues')
            and all(receipt[k] == v for k, v in grant.items() if k != 'status'), 'Wrong receipt')
    return receipt


def attempts(db):
    # Bound candidates *before* filtering/sorting. Seek via project/updated,
    # child_thread_id and the run keys, not every historical task or message.
    rows = db.execute('''WITH recent AS MATERIALIZED (
          SELECT thread_id,project_id,runtime_mode,deleted_at FROM orchestration_v2_projection_threads
          WHERE project_id=? ORDER BY updated_at DESC LIMIT 128)
        SELECT s.thread_id, s.run_id, s.subagent_id, s.child_thread_id,
          s.status, j.status, r.ordinal, json_extract(v.payload_json,'$.nativeThreadRef.nativeId'),
          json_extract(m.payload_json,'$.delegatedCompletion.parentRunId'),
          json_extract(m.payload_json,'$.delegatedCompletion.taskIds[0]'), json_extract(s.payload_json,'$.title'),
          json_extract(a.payload_json,'$.nativeThreadRef.nativeId')
        FROM recent c CROSS JOIN orchestration_v2_projection_subagents s ON c.thread_id=s.child_thread_id
        CROSS JOIN orchestration_v2_projection_threads t ON t.thread_id=s.thread_id AND c.project_id=t.project_id
        CROSS JOIN orchestration_v2_projection_runs r ON r.thread_id=t.thread_id AND r.run_id=s.run_id
        LEFT JOIN orchestration_v2_projection_messages m ON m.message_id=json_extract(r.payload_json,'$.userMessageId')
          AND m.thread_id=t.thread_id AND m.run_id=s.run_id AND m.role='user'
          AND json_extract(m.payload_json,'$.createdBy')='agent' AND json_extract(m.payload_json,'$.creationSource')='server'
          AND json_array_length(m.payload_json,'$.delegatedCompletion.taskIds')=1
        LEFT JOIN orchestration_v2_projection_provider_turns v ON v.thread_id=t.thread_id
          AND v.provider_thread_id=r.provider_thread_id AND v.run_attempt_id=json_extract(r.payload_json,'$.activeAttemptId')
          AND json_extract(v.payload_json,'$.nativeThreadRef.strength')='strong'
          AND NOT coalesce(json_extract(v.payload_json,'$.promptDropped'),0)
        LEFT JOIN orchestration_v2_projection_runs j ON j.thread_id=c.thread_id AND j.ordinal=1
        LEFT JOIN orchestration_v2_projection_provider_threads a ON a.thread_id=j.thread_id
          AND a.provider_thread_id=j.provider_thread_id AND a.provider_instance_id=s.provider_instance_id
          AND a.driver='pi' AND json_extract(a.payload_json,'$.nativeThreadRef.strength')='strong'
        WHERE t.runtime_mode='full-access' AND t.deleted_at IS NULL AND t.archived_at IS NULL
          AND c.deleted_at IS NULL AND c.runtime_mode=t.runtime_mode
          AND json_extract(t.payload_json,'$.lineage.relationshipToParent') IS NULL
          AND json_extract(t.payload_json,'$.delegatedFrom') IS NULL
          AND json_extract(t.payload_json,'$.forkedFrom') IS NULL
          AND s.origin='app_owned' AND s.driver='pi' AND s.provider_instance_id='piWorkflows'
          AND r.provider_instance_id=s.provider_instance_id AND s.parent_node_id=json_extract(r.payload_json,'$.rootNodeId')
          AND json_extract(s.payload_json,'$.createdBy')='agent'
        ORDER BY s.started_at DESC, s.subagent_id LIMIT ?''', (PROJECT, LIMIT+1)).fetchall()
    result, sources = {}, {}
    for thread, run, task, child, status, initial, ordinal, path, wake_run, wake_task, title, journal in rows[:LIMIT]:
        match = re.fullmatch(f'(?:qq-exec-({UUID})-([0-9a-f]{{64}})|({UUID}))', task.partition('%3Adelegate-task%3A')[2])
        if not match:
            continue
        request = match[1] or match[3]
        folder = PI / 'requests' / request
        try:
            g = signed(folder, 'grant')
            if 'inbox' in g:
                continue
            require((g['request'], g['thread'], g['taskId'], g['childThreadId'], g['parentFile'], g['status'])
                    == (request, thread, task, child, path, 'dispatched')
                    and g.get('presentation', {}).get('snapshotHash') == match[2], 'Wrong task')
            anchor = (thread, path, g['owner'])
            if anchor not in sources:
                sources[anchor] = origin(db, g)
            source = sources[anchor]
        except (OSError, ValueError, KeyError, TypeError):
            g, source = None, None
        state = 'unknown'
        if 'interrupted' in (status, initial):
            state = 'interrupted'
        elif 'failed' in (status, initial) or 'cancelled' in (status, initial):
            state = 'failed/cancelled'
        elif status in ('queued','running') and initial in (None,'queued','running'):
            state = 'pending'
        receipt = None
        if g and (folder/'revoked').exists():
            state = 'revoked' + ('+interrupted' if state == 'interrupted' else '')
        elif g and status == initial == 'completed':
            try:
                receipt = returned(folder, g)
                state = 'returned'
            except FileNotFoundError:
                state = 'no receipt'
            except (OSError, ValueError, KeyError, TypeError):
                pass
        if request in result:  # Conflicting projections are not a second attempt or a reliable anchor.
            result[request].update(state='unknown', complete=False, source=None, grant=None, receipt=None, direct=False, title='')
            continue
        # As in handoff.ts, the projected title must equal the signed presentation.
        public = g and match[2] and g['presentation'].get('title') == title
        result[request] = dict(thread=thread, run=ordinal, source=source, grant=g, state=state, receipt=receipt, journal=journal,
                               title=label(title, 64) if public else '',
                               task=(run, task), wake=(wake_run, wake_task),
                               complete=status == initial == 'completed', direct=bool(source and source['run'] == run))
    return result, len(rows) > LIMIT


def cache_sample(path, session, *, parent=False):
    # Native journals, NOT execution/ traces (which copy prior assistants).
    # Never search directories or take a filename from a tool argument.
    primary = Path(os.environ['QQ_PI_SESSION_FILE'])
    require(path.parent == primary.parent and path.parent.parent == PI/'agent/sessions'
            and path.name.endswith('_'+session+'.jsonl') and (path == primary) == parent, 'Wrong journal')
    st = path.lstat()
    require(path.resolve() == path and path.is_file() and st.st_uid == os.getuid()
            and not st.st_mode & 0o077, 'Invalid journal')
    limit = 2 << 20
    with path.open('rb') as stream:
        header = json.loads(stream.readline(16384))
        require(header['type'] == 'session' and header['id'] == session and not header.get('parentSession')
                and header['cwd'] == str(Path.cwd()), 'Wrong session')
        if parent and st.st_size > limit:
            stream.seek(st.st_size-limit-1)
            stream.readline(limit+1)  # begin on a record boundary
        # Freeze the extent even when the current session is still appending.
        data = stream.read(min(limit, max(0, st.st_size-stream.tell())))
    samples = []
    first, retry, cut = True, False, False
    for line in data.split(b'\n')[:-1]:
        event = json.loads(line)
        if event['type'] == 'compaction':
            cut = True
        if event['type'] != 'message' or event['message']['role'] != 'assistant':
            continue
        message = event['message']
        cohort = 'parent' if parent else 'first' if first else 'after cut' if cut else 'later'
        # Never promote the second call after a missing/failed first one.
        failed = message.get('stopReason') not in ('stop','toolUse','length')
        exclude, retry, first, cut = failed or retry, failed, False, False
        if exclude:
            samples.append('failed/retry')
            continue
        usage = message.get('usage') or {}
        values = [usage.get(k) for k in ('input','cacheRead','cacheWrite')]
        if (message.get('provider'), message.get('api'), message.get('model')) != (
                'openai-codex','openai-codex-responses','gpt-6.3-astra') or not all(
                type(v) is int and 0 <= v < 2**31 for v in values) or sum(values) == 0:
            samples.append('invalid')
            continue
        samples.append((cohort, values[1], sum(values)))
    return samples


def affinity_sample(folder, session, samples, first_forks=None):
    # Only a completed fork transport corroborated by the first native
    # response. Never promote a retry or infer a hit from the prefix alone.
    if not samples or not isinstance(samples[0], tuple):
        return
    _, read, _ = samples[0]
    record = signed(folder, 'affinity')
    if not isinstance(record, dict):
        return
    cached = record.get('cached')
    if not ((cached is None and read == 0) or (type(cached) is int and cached == read)):
        return
    if record.get('v') == 2:
        match, opening, items = record.get('match'), record.get('opening'), record.get('items')
        fixed, prior, total = (record.get(k) for k in ('fixed','prior','total'))
        if (record != dict(v=2, session=session, cached=cached, match=match, opening=opening,
                           items=items, fixed=fixed, prior=prior, total=total)
                or type(items) is not int or not 3 <= items < 2**31
                or not ((type(opening) is int and 0 < opening < 2**31) or opening is None)
                or not (type(match) is bool or match is None)
                or not all(type(v) is int for v in (fixed, prior, total)) or not 0 < fixed <= prior < total < 2**31):
            return
        if first_forks is not None:
            state = 'match' if match else 'unavailable' if match is None else 'mismatch'
            count = 'unreported' if cached is None else str(cached)
            baseline = str(opening) if opening else 'zero/unavailable'
            first_forks[folder.name[:12]] = (
                f'First fork candidate · {items} items · parent opening read {baseline} · '
                f'final prefix/settings and routing {state} · read {count} tokens · '
                f'estimates: static {fixed}, through prior dispatch {prior}, shared {total}.')
    elif record != {'v':1, 'session':session, 'cached':cached}:
        return
    return 'unknown' if cached is None else 'positive' if read else 'zero'


def cache_report(items):
    primary = os.environ.get('QQ_PI_SESSION_FILE')
    grants = [item for item in items if (g := item['grant']) and g['parentFile'] == primary
              and g['thread'] == os.environ.get('T3CODE_THREAD_ID')][:16]
    if not grants:
        return []
    groups, skipped, seen = defaultdict(list), Counter(), set()
    shared, affinity, first_forks = 0, Counter(), {}
    for item in [None, *grants]:
        try:
            if item is None:
                samples = cache_sample(Path(primary), grants[0]['grant']['parent'], parent=True)
            else:
                g = item['grant']
                claim = signed(PI/'requests'/g['request'], 'claim')
                session = claim['session']
                require(claim['thread'] == g['childThreadId'] and session not in seen
                        and re.fullmatch(UUID, session), 'Wrong claim')
                samples = cache_sample(Path(item['journal']), session)
                seen.add(session)
                try:
                    folder = PI/'requests'/g['request']
                    if signed(folder, 'prefix') == {'v':1, 'session':session}:
                        shared += 1
                        if result := affinity_sample(folder, session, samples, first_forks):
                            affinity[result] += 1
                except (OSError, ValueError, TypeError):
                    pass
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            skipped['unavailable'] += 1
            continue
        if not samples:
            skipped['unavailable'] += 1
        for sample in samples:
            if isinstance(sample, str):
                skipped[sample] += 1
            else:
                name, read, prompt = sample
                groups[name].append((read, prompt))
    lines = [f'Cache · this Pi session, Astra, workers: {len(grants)} (first 2 MiB each), parent tail 2 MiB. '
             'Positive/valid replies; zero may be unreported. No source attribution.']
    if shared:
        lines.append(f'Shared prefix prepared: {shared}. Not proof of cache reuse.')
    if affinity:
        lines.append(f'Fork affinity sent · first cached tokens: {affinity["positive"]} positive, '
                     f'{affinity["zero"]} explicit zero, {affinity["unknown"]} unreported.')
        if len(grants) == 1:
            lines.extend(first_forks.values() or ['No isolated first-fork measurement.'])
        elif first_forks:
            lines.append('First fork candidates (open for depth estimates): ' + ', '.join(first_forks))
    for name in ('first','later','after cut','parent'):
        if group := groups[name]:
            reads, prompts = zip(*group)
            lines.append(f'{name}: {sum(r>0 for r in reads)}/{len(group)} · median read {median(reads):g} · '
                         f'{sum(reads)}/{sum(prompts)} prompt tokens read ({100*sum(reads)/sum(prompts):.2f}%)'
                         f' · remainder {sum(prompts)-sum(reads)}')
    if skipped:
        lines.append('Excluded: ' + ', '.join(f'{k} {n}' for k,n in skipped.items()))
    return lines


def git(*args):
    return subprocess.check_output(['git', '--no-optional-locks', '--no-replace-objects', '-C', ROOT, *args],
                                   text=True, stderr=subprocess.DEVNULL, timeout=5).strip('\n')


def pin(job, item, design):
    g = item['grant']
    receipt = item['receipt']
    if not g or not receipt or job.get('continues') != g.get('continues'):
        return False
    if not (design['path'] == g['parentFile'] and design['thread'] == g['parent']
            and job['finished'] is True and job['review'] and job['inherited'] == [g['owner']]
            and job['call'] == g['callEntry'] and job['taskId'] == g['taskId']
            and job['childThreadId'] == g['childThreadId']):
        return False
    return (receipt['digest'] == job['digest'] and receipt['worker'] == job['thread']
            and receipt['last'] == job['last'] and receipt['revision'] == job['revision'])


def changes(items):
    # Match the recorded child commit, not a PR title, date range or nearby dispatch.
    merges = {}
    for line in git('log','--first-parent','-64','--format=%H%x09%P%x09%s','origin/main').splitlines():
        merge, parents, title = line.split('\t', 2)
        if len(parents.split()) == 2:
            pr = re.match(r'Merge pull request (#\d+) ', title)
            merges[parents.split()[1]] = (merge, pr[1] if pr else 'merge')
            if len(merges) == 16:
                break
    if not merges:
        return []
    fmt = '--format=%H%x09%T%x09%s%x09%(trailers:key=Workflow-Record,valueonly,separator=%x2C)'
    found = []
    for line in git('log','--no-walk=unsorted',fmt,*merges).splitlines():
        commit, tree, title, digest = line.split('\t', 3)
        if not re.fullmatch('[a-f0-9]{64}', digest):
            continue
        try:
            if (records.STORE / (digest+'.json')).lstat().st_size > 1024 * 1024:
                continue
            rec = records.read(digest)
            if not (rec.get('harness') == 'pi' and rec['version'] == 2 and rec['partial'] is False
                    and (rec['tree'], rec['description']) == (tree, title)):
                continue
            jobs = {j['request']: j for j in rec['work'] if j.get('request') in items}
            pinned = {key for key, job in jobs.items() if pin(job, items[key], rec['design'])}
            if not pinned:
                continue
            merge, pr = merges[commit]
            times = {e['item']: e['time'] for e in rec['design']['events'] if e['role'] == 'user'}
            for key in pinned:
                item = items[key]
                item.update(state='merged (verified record)', review=jobs[key]['review'])
                if item['source'] and item['source']['entry'] in times:
                    item['source']['piTime'] = times[item['source']['entry']]
            found.append(dict(pr=pr, merge=merge, commit=commit, jobs=pinned, subject=label(title, 96)))
        except (OSError, KeyError, ValueError, TypeError):
            continue  # No record, wrong shape or damaged evidence is not a positive match.
    return found


def review_edges(items):
    # A server wake identifies the result delivered, not the purpose of the
    # next dispatch. Require its exact Pi review as the dispatch's parent too.
    by_task = {item['task']: key for key, item in items.items()}
    for key, item in items.items():
        parent = by_task.get(item['wake'])
        if not parent or not (grant := item['grant']) or not grant.get('checkpoint'):
            continue
        prior = items[parent]
        if not prior['complete'] or prior['state'].startswith('revoked') or not (old := prior['grant']):
            continue
        if any(grant[field] != old[field] for field in ('thread', 'parent', 'parentFile')):
            continue
        # Older grants have only the signed checkpoint. They require the
        # archived review ID too. Never infer an edge from turn order.
        if 'review' in prior and prior['review'] != grant['checkpoint']:
            continue
        if 'afterReview' in grant:
            if grant['afterReview'] != parent:
                continue
        elif 'review' not in prior:
            continue
        yield key, parent


def continuations(items):
    # Only signed, same-branch links within this window. Never walk arbitrary
    # file names, join by owner or expand a review/commit into an undertaking.
    links = {}
    for key, item in items.items():
        g = item['grant']
        prior = g and g.get('continues')
        if not isinstance(prior, str) or prior not in items or key == prior:
            continue
        old = items[prior]['grant']
        if (old and items[prior]['run'] <= item['run']
                and all(g[k] == old[k] for k in ('thread','parent','parentFile'))):
            links[key] = prior
    for key in list(links):
        seen = set()
        while key in links:
            if key in seen:
                for node in seen:
                    del links[node]
                break
            seen.add(key)
            key = links[key]
    return links


def report(db, ref=''):
    items, more = attempts(db)
    landed = changes(items)
    reviews = list(review_edges(items))
    for key, prior in reviews:
        if items[prior]['state'] == 'returned':
            items[prior].update(state='reviewed', review=items[key]['grant']['checkpoint'])
    groups = defaultdict(list)
    for key, item in items.items():
        groups[item['source']['key'] if item['source'] else ''].append(key)
    lines = ['Workflows Pi · recent dispatches / up to 16 cached main merges. Fulfillment unknown; replies are not completion.']
    if more:
        lines.append(f'Partial: newest {LIMIT} task rows only.')
    if ref:
        matches = [k for k in [*items, *groups] if k.startswith(ref)]
        if len(matches) != 1:
            return 'No unique reference in this view.'
        focus = matches[0]
        links = continuations(items)
        if focus in items:
            def root(key):
                while key in links:
                    key = links[key]
                return key
            start = root(focus)
            selected = [focus, *(key for key in items if key != focus and root(key) == start)]
        else:
            selected = groups[focus]
        info = items[focus if focus in items else selected[0]]
        lines.append(f"T3 {info['thread']}")
        if src := info['source']:
            lines.append(f"Owner source {src['key']} · run {src['ordinal']} · message {src['message']} · Pi {src['entry']}")
        if focus in items and (g := info['grant']):
            lines.append(f"Pi {g['parent']} · dispatch {g['callEntry']} · T3 child {g['childThreadId']}")
            lines.extend(cache_report([info]))
        for key in selected:
            item = items[key]
            mark = 'direct' if item['direct'] else 'unassigned'
            evidence = ','.join(c['pr'] for c in landed if key in c['jobs'])
            source = item['source']['key'][:16] if item['source'] else '—'
            revision = f" · rev {item['receipt']['revision']}" if item['receipt'] else ''
            link = f' · continues {links[key][:12]}' if key in links else ''
            title = f" · {item['title']}" if item['title'] else ''
            lines.append(f"{key} · r{item['run']} · {mark} {source} · {item['state']}{revision}"
                         f" · review {item.get('review','—')} {evidence}{link}{title}")
        landed = [c for c in landed if c['jobs'].intersection(selected)]
    else:
        counts = Counter(i['state'] for i in items.values())
        lines.append(f"{len(items)} unique attempts: " + ', '.join(f'{n} {k}' for k, n in counts.items()))
        lines.extend(cache_report(items.values()))
        title_start = len(lines)
        lines.append('Owner sources (ref → work_history). Context only = unassigned, NOT work on that request.')
        for key, jobs in groups.items():
            src = items[jobs[0]]['source']
            if not src:
                lines.append(f'{len(jobs)} unassigned (missing anchor): ' + ' '.join(j[:12] for j in jobs))
                continue
            direct = [items[j] for j in jobs if items[j]['direct']]
            heading = direct[0]['state'] if len(direct) == 1 else ''
            stamp = next((items[j]['source']['piTime'] for j in jobs if 'piTime' in items[j]['source']), None)
            when = 'Pi '+stamp[:19] if stamp else 'T3 '+src['time'][:19]
            lines.append(f"{key[:16]} r{src['ordinal']} {src['entry']} {when}Z · {len(direct)} direct, "
                         f"{len(jobs)-len(direct)} context only {heading[:84]}".rstrip(' ·'))
    for key, parent in reviews:
        if not ref or parent in selected or key in selected:
            lines.append(f"{key[:12]} r{items[key]['run']} · after review of {parent[:12]} r{items[parent]['run']} · unassigned")
    lines.append('Merged evidence (shared record membership, not attribution):' if landed else 'No verified merge in this view.')
    for i, c in enumerate(landed):
        shared = len(c['jobs'] & landed[i+1]['jobs']) if i+1 < len(landed) else 0
        overlap = f", {shared} shared with {landed[i+1]['pr']}" if shared else ''
        subject = f" · {c['subject']}" if c['subject'] else ''
        lines.append(f"{c['pr']} {c['commit'][:12]} → {c['merge'][:12]} · {len(c['jobs'])} verified{overlap}{subject}")
    installed = git('rev-parse','HEAD')
    clean = not git('diff','--no-ext-diff','--name-only','HEAD','--','tools/pi')
    lines.append(f"Installed checkout {installed[:12]} · tracked Pi files {'match' if clean else 'differ'}; runtime activation unknown.")
    if not ref:
        # Keep attempt titles separate from owner groups, especially for context-only links.
        # Reserve space for all references under the controls.ts 16K output guard.
        room = 16384 - len('\n'.join(lines).encode('utf-16-le')) // 2 - 128
        titles = []
        for key, item in items.items():
            if item['title']:
                row = f"{key[:12]} · {item['title']}"
                room -= len(row.encode('utf-16-le')) // 2 + 1
                if room < 0:
                    titles.append('Older titles omitted.')
                    break
                titles.append(row)
        if titles:
            lines[title_start:title_start] = ['Task titles (attempt ref → work_history):', *titles]
    # Many linked attempts can share many merge records. Prefer the exact
    # requested attempt over losing the whole answer to the control's cap.
    room = 16384 - 96
    for index, line in enumerate(lines):
        room -= len(line.encode('utf-16-le')) // 2 + 1
        if room < 0:
            lines[index:] = ['Partial view: additional evidence omitted.']
            break
    return '\n'.join(lines)


def main():
    path = Path.home()/'.t3/userdata/statev2.sqlite'
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=2)) as db:
        db.execute('BEGIN')
        authorize(db)
        print(report(db, *sys.argv[1:]))


if __name__ == '__main__':
    main()
