"""run.py --checkpoint MODE. Only disposable data, never a live provider."""
import json
from pathlib import Path


def test(h):
    mode = h.checkpoint
    assert mode in ('race','race-native','close','stagger','native','tiny','early','fail','cancel')
    stagger, race = mode in ('stagger','native'), mode in ('race','race-native')
    names = 'ABCDE' if stagger or race or mode == 'close' else 'AB'
    first = ('PART-ABCDE ' if race else 'PART-A ') + 'a' * (8000 if stagger else 32 if mode == 'tiny' else 12000)
    parent = json.loads(h.run(h.binary, 'thread', 'start', '.', first,
                             '--provider', 'piWorkflows', '--model', 'openai-codex/gpt-6.3-astra', '--json'))['threadId']

    def send(message):
        h.run(h.node, h.src/'send.mjs', h.binary, str(h.port), parent, message)

    def settled():
        return set(h.states(parent)) == {'completed'}

    def entry(folder, key):
        return json.loads((folder/key).read_text().split('\n',1)[1])

    def wire():
        return list(map(json.loads,(h.home/'wire').read_text().splitlines()))

    children, ids, folders = {}, {}, {}
    for i, k in enumerate(names):
        if i and not race:
            send('PART-'+k+' '+k.lower() * (48000 if stagger and i == 1 else 800))
        h.wait(lambda: len(h.records(parent,'delegated')) >= i+1 and settled(),30)
        ids[k] = h.records(parent,'delegated')[i][0].split('qq-exec-')[-1][:36]
        folders[k] = h.base/'requests'/ids[k]
        children[k] = entry(folders[k],'grant')['childThreadId']
        h.wait(lambda: h.records(children[k],'held'),25)
        assert h.records(children[k],'reader') == [[k]]
    group = folders['A']
    assert len(set(h.records(c,'runtime')[0][0] for c in children.values())) == len(names)
    assert all(entry(f,'wave') == ids['A'] for f in folders.values())
    assert len(list(group.glob('prefix-*'))) == len(names)
    assert not (group/'plan').exists()
    if mode.endswith('native'):  # dispense with the optional sidecars, never the signed dispatch
        for prefix in group.glob('prefix-*'):
            prefix.unlink()
    if stagger:
        send('CHANGE')
        h.wait(lambda: (folders['E']/'steer-1').exists() and settled())
    print('Held readers:', names, 'in distinct processes; no early summary', flush=True)

    def go(k, prefix='go-'):
        (h.home/(prefix+children[k])).touch()

    shared = mode in ('race','close','stagger','fail','cancel')
    if race:
        for k in names:
            go(k)
        if shared:
            h.wait(lambda: any(h.records(c,'producing') for c in children.values()),20)
            producer, = [k for k,c in children.items() if h.records(c,'producing')]
    else:
        producer = names[-1]
        go(producer)
        if mode == 'early':
            h.wait(lambda: h.states(children['B']) == ['completed'])
        if shared:
            h.wait(lambda: h.records(children[producer],'producing'),20)
        for k in reversed(names[:-1]):
            go(k)
            if shared:
                h.wait(lambda: h.records(children[k],'boundary'))
    if shared:
        h.wait(lambda: all(h.records(c,'boundary') for c in children.values()))
        plan = entry(group,'plan')
        assert plan['producer'] == ids[producer]
        summary = 'summary-' + (group/'plan').read_text().splitlines()[0]
        writer = folders[producer]
        assert not (writer/summary).exists()
        assert all(h.records(c,'boundary')[0] == [640] for c in children.values())
        assert not any(h.records(children[k],'compact') for k in ('BCDE' if stagger else names))
        print('One producer:',producer,'shared through',plan['end'],'messages;',plan['tokens'],'estimated tokens')
        if mode == 'cancel':
            send('STOP')
            h.wait(lambda: (folders['B']/'revoked').exists())
        else:
            go(producer,'publish-')
    for k,c in children.items():
        if mode == 'cancel' and k == 'B':
            continue
        h.wait(lambda: h.states(c) == ['completed'],30)
        revision = int(stagger and k=='E')
        receipt = entry(folders[k],f'result-{revision}')['receipt']
        journal = list(map(json.loads, Path(receipt['childSessionFile']).read_text().splitlines()))
        cuts = [m for m in journal if m['type']=='compaction']
        if mode == 'early' and k == 'B':
            assert not cuts
            continue
        assert len(cuts)==2 and all(not m.get('fromHook') for m in cuts), (k,[m['summary'] for m in cuts])
        assert 'large' in cuts[1]['summary']
        assert ('Shared checkpoint.' in cuts[0]['summary']) == (mode in ('race','close') or mode=='stagger' and k!='A')
    assert (group/'plan').exists() == shared
    if mode in ('race','close','stagger'):
        assert entry(writer,summary) == 'Shared checkpoint.'
    elif shared:
        assert not (writer/summary).exists() or entry(writer,summary) is None
    else:
        assert not any(list(f.glob('summary-*')) for f in folders.values())
    assert sum(len(h.records(c,'producing')) for c in children.values()) == int(shared)
    capture = wire()
    def prompts(request, index):
        return [items[-1][1] for cut,is_summary,items,r in capture if r==request and is_summary and cut==index]

    def conversation(prompt):
        if prompt.startswith('<conversation>\n'):
            return prompt.split('\n',1)[1].split('\n</conversation>',1)[0]
        assert prompt.startswith('# Conversation\n')
        return prompt.split('\n',1)[1].split('\n\n# Instructions\n',1)[0]

    if shared:
        checkpoint = conversation(prompts(ids[producer],0)[0])
        assert not any(x in checkpoint for x in ('[Architect]', 'LOCAL-FACT', 'Private correction'))
    for k,request in ids.items():
        if k == 'B' and mode in ('early','cancel'):
            continue
        summaries = prompts(request,0)
        print(k, 'first cut serialized inputs:', [(len(s),[i for i in names if 'PART-'+i in s]) for s in summaries],flush=True)
        parts = list(map(conversation,summaries))
        reuse = mode in ('race','close') or mode=='stagger' and k!='A'
        if shared and k == producer:
            assert parts.pop(0) == checkpoint
        assert len(parts) == (1 if reuse else 2)
        if reuse:
            parts.insert(0,checkpoint)
        assert h.records(children[k],'expected') == [['\n\n'.join(parts)]], k
        second, = prompts(request,1)
        assert 'PART-' not in second and '<previous-summary>' in second and 'LOCAL-FACT' in second
        assert ('Shared checkpoint.' in second) == reuse
        turns = [items for cut,is_summary,items,r in capture if r==request and not is_summary and cut]
        for items in turns:
            users = [s for role,s in items if role=='user']
            assert sum('[Architect] Assignment: Inspect '+k in s for s in users)==1
            assert sum('[Architect] Correction 1: Private correction E.' in s for s in users)==int(stagger and k=='E')
            assert not any('PART-' in s for s in users)
            pairs = [role for role,_ in items if role.startswith('function')]
            assert pairs and pairs == ['function_call','function_call_output'] * (len(pairs)//2)
        assert turns
    print('PASS',mode,len(capture),'serialized requests',flush=True)
