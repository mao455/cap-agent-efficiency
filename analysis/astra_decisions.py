"""Replay only returned observations, published messages, calls and usage receipts.

Run from any directory. The author-side fold has no access to supervisor state.
All output consists of indices, categorical annotations, counts and hashes.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
MODEL = 'gpt-6.3-astra'
TOKENS = ('input_tokens', 'cached_input_tokens', 'output_tokens', 'total_tokens')
# Whitelist the record envelope before decoding. No other payload is deserialized.
HEAD = re.compile(
    rb'^\{"timestamp":"[^"]+",(?:\"ordinal\":\d+,)?"type":"(?:token_usage_record"|'
    rb'response_item","payload":\{"type":"(?:custom_tool_call(?:_output)?"|'
    rb'function_call(?:_output)?"|message",(?:\"(?:status|id)\":\"[^"]*\",)*"role":"assistant"))'
)
EPISODE = re.compile(r'\w+_exploration_\d+_[0-9a-f]+')
REHEARSAL = re.compile(r'rehearsal-[0-9a-f]{32}')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(path):
    require(path.is_file() and not path.is_symlink(), f'missing or redirected {path.name}')
    return json.loads(path.read_bytes())


def eligible(index):
    # archive-status is created after exit, checkpoint verification and outcome audit.
    if index.is_symlink() or (index / 'protocol-stop.json').exists():
        return False
    marker = index / 'archive-status.json'
    exit_file = index / 'exit.json'
    if not (marker.is_file() and exit_file.is_file()):
        return False
    status = read(marker)
    return (status.get('stage'), status.get('completed')) in (
        ('complete', 150), ('no_delivery', 0)
    ) and read(exit_file).get('code') == 0


def records(lines):
    for line, raw in enumerate(lines, 1):
        if not HEAD.match(raw):
            continue
        require(raw.endswith(b'\n'), f'incomplete visible row {line}')
        row = json.loads(raw)
        p = row['payload']
        if row['type'] == 'token_usage_record':
            yield line, row['timestamp'], 'usage', p
        elif p['type'] == 'message':
            require(p['role'] == 'assistant', 'non-author message')
            yield line, row['timestamp'], 'message', ''.join(
                x['text'] for x in p['content'] if x['type'] == 'output_text')
        elif p['type'].endswith('_output'):
            yield line, row['timestamp'], 'output', p
        else:
            yield line, row['timestamp'], 'call', p


def blocks(output):
    if isinstance(output, str):
        return [output], 0
    return ([x['text'] for x in output if x['type'] in ('input_text', 'text')],
            sum(x['type'] in ('input_image', 'image') for x in output))


def projected_prefix(s):
    """Decode only fully present fields of the native rehearsal response in wire order."""
    if not s.startswith('{"mode":"rehearsal",'):
        return None
    decoder = json.JSONDecoder()
    out = {}
    pos = 1
    for name in ('mode','reason','returncode','task_complete','episode_id','start_step_id','end_step_id'):
        key, pos = decoder.raw_decode(s, pos)
        if key != name or s[pos:pos+1] != ':':
            return None
        value, pos = decoder.raw_decode(s, pos+1)
        if s[pos:pos+1] != ',':
            return None
        out[key] = value
        pos += 1
    # Authors sometimes slice the result in the middle of the image manifest.
    # Only the complete first field of artifacts is needed to identify the run.
    prefix = '"artifacts":{"directory":'
    if not s.startswith(prefix, pos):
        return None
    directory, pos = decoder.raw_decode(s, pos+len(prefix))
    if (s[pos:pos+1] not in (',', '}') or not isinstance(directory, str)
        or not EPISODE.fullmatch(str(out['episode_id']))
        or type(out['task_complete']) is not bool or type(out['end_step_id']) is not int
        or not REHEARSAL.fullmatch(directory.split('/')[-1])):
        return None
    out['artifacts'] = dict(directory=directory)
    return out


def facts(texts, *, status_bundle=None):
    """Only exact receipt shapes. Never search log text for truth words."""
    for part in texts:
        s = part.strip()
        if EPISODE.fullmatch(s):
            yield dict(kind='open', ref=s)
            continue
        if not s.startswith(('{', '[')):
            continue
        try:
            v = json.loads(s)
        except ValueError:
            try:
                v = projected_prefix(s)
            except ValueError:
                continue
        # Common projections in author-written JS wrappers.
        if isinstance(v, list) and v:
            if len(v) == 11 and isinstance(v[-1], str) and REHEARSAL.fullmatch(v[-1].split('/')[-1]):
                v = dict(mode='rehearsal', task_complete=v[3], end_step_id=v[1],
                         bundle=v[8], episode_id=v[0], artifacts=dict(directory=v[-1]))
            elif (len(v) == 9 and isinstance(v[0], str) and re.fullmatch('[0-9a-f]{32}', v[0])
                  and isinstance(v[1], str) and EPISODE.fullmatch(v[1]) and type(v[2]) is int
                  and type(v[3]) is bool and type(v[4]) is int and isinstance(v[5], str)
                  and (v[6] is None or type(v[6]) is bool)
                  and (v[7] is None or isinstance(v[7], str)) and isinstance(v[8], list)):
                yield dict(kind='rehearsal', ref=v[1], steps=v[2], success=v[3], bundle=v[0])
                continue
            elif (len(v) == 8 and isinstance(v[0], str) and EPISODE.fullmatch(v[0])
                  and type(v[1]) is int and type(v[2]) is bool and type(v[3]) is int
                  and isinstance(v[-1], str) and REHEARSAL.fullmatch(v[-1].split('/')[-1])):
                v = dict(mode='rehearsal', task_complete=v[2], end_step_id=v[1], episode_id=v[0],
                         artifacts=dict(directory=v[-1]))
            elif (len(v) == 6 and type(v[0]) is bool and type(v[1]) is int and type(v[2]) is int
                  and isinstance(v[3], str) and type(v[4]) in (int, float)
                  and isinstance(v[5], str) and REHEARSAL.fullmatch(v[5].split('/')[-1])):
                v = dict(mode='rehearsal', task_complete=v[0], end_step_id=v[1],
                         artifacts=dict(directory=v[5]))
            elif (len(v) == 2 and status_bundle and type(v[0]) is int and v[0] >= 0
                  and type(v[1]) is bool):
                v = dict(remaining=v[0], bundles={status_bundle: dict(rehearsal_qualified=v[1])})
            elif len(v) == 3 and type(v[0]) is int and isinstance(v[1], dict) and v[2] is None:
                v = dict(remaining=v[0], bundles=v[1])
            elif isinstance(v[0], dict) and 'evaluation_kind' in v[0]:
                v = v[0]
            elif len(v) == 2 and isinstance(v[0], str) and EPISODE.fullmatch(v[0]):
                v = dict(episode=v[0])
            elif len(v) == 3 and type(v[0]) is int and v[1] is None and type(v[2]) is bool:
                v = dict(remaining=v[0], bundles={})
            elif len(v) in (2, 3) and type(v[-2]) is int and isinstance(v[-1], dict):
                v = dict(remaining=v[-2], bundles=v[-1])
        if not isinstance(v, dict):
            continue
        if 'exploration_remaining' in v or ('remaining' in v and 'bundles' in v):
            slots = v.get('exploration_remaining', v.get('remaining'))
            if type(slots) is int:
                yield dict(kind='remaining', slots=slots)
            bundles = v.get('bundles')
            if isinstance(bundles, dict):
                for key, item in bundles.items():
                    if isinstance(item, dict) and item.get('rehearsal_qualified') is True:
                        yield dict(kind='qualified', bundle=key)
        if v.get('bundle') and v.get('sha256'):
            if v.get('status') == 'submitted' or 'project_directory' in v:
                yield dict(kind='submitted' if v.get('status') == 'submitted' else 'registered',
                           bundle=v['bundle'], sha256=v['sha256'])
        if (v.get('mode') == 'rehearsal' and isinstance(v.get('artifacts'), dict)
                and isinstance(v['artifacts'].get('directory'), str)
                and REHEARSAL.fullmatch(v['artifacts']['directory'].split('/')[-1])
                and type(v.get('task_complete')) is bool
                and type(v.get('end_step_id')) is int):
            item = dict(kind='rehearsal', ref=v['artifacts']['directory'].split('/')[-1],
                        success=v['task_complete'], steps=v['end_step_id'], bundle=v.get('bundle'))
            if isinstance(v.get('episode_id'), str) and EPISODE.fullmatch(v['episode_id']):
                item['episode_id'] = v['episode_id']
            yield item
        elif isinstance(v.get('logs'), str) and REHEARSAL.fullmatch(v['logs'].split('/')[-1]) and 'result' in v:
            yield dict(kind='rehearsal', ref=v['logs'].split('/')[-1],
                       success=v['result'], steps=v.get('step'))
        else:
            ev = v.get('evaluation') or v
            if (isinstance(ev, dict) and ev.get('evaluation_kind') == 'binary_task_completion'
                    and isinstance(ev.get('episode_id'), str) and EPISODE.fullmatch(ev['episode_id'])
                    and type(ev.get('task_complete')) is bool and type(ev.get('step_id')) is int):
                yield dict(kind='interactive', ref=ev['episode_id'], success=ev.get('task_complete'),
                           steps=ev['step_id'])
            elif v.get('step_id') == 0 or 'episode' in v:
                ref = v.get('episode', v.get('episode_id'))
                if isinstance(ref, str) and EPISODE.fullmatch(ref):
                    yield dict(kind='open', ref=ref)


def classify(name, src, aliases):
    """Non-exclusive lexical labels. Only the current and previous call sources are used."""
    if name == 'wait':
        return ['wait']
    labels = set()
    # Author shorthand for invoking a previously declared rehearsal wrapper.
    for alias, body in re.findall(r'''store\(["'](\w+)["'],\s*\x60(async[^\n]+)''', src):
        if re.search(r'''["']rehearse["']\s*,\s*\{\s*bundle''', body):
            aliases.add(alias)
    invoked = set(re.findall(r'''await\s+eval\(load\(["'](\w+)["']\)\)\(''', src))
    if aliases & invoked or re.search(r'''await\s+[^\n]*?\(["']rehearse["'],\s*\{''', src):
        labels.add('rehearse')
    if (re.search(r'''await [^\n]*?\(["']start_episode["']''', src)
            or ('="start_episode"' in src and 'robot' in invoked)):
        labels.add('start_episode')
    for key in ['register', 'submit', 'evaluate', 'finish', 'status']:
        if re.search(r'''await (?:eval\(load\(["']\w+["']\)\)|\w+)\(["']''' + key + r'''["'](?:,|\))''', src):
            labels.add(key)
    if 'skills' in invoked or re.search(r'cat [^\n]*\.agents/skills/', src):
        labels.add('read_skill')
    if 'runtime/demonstrations/' in src and ('view_image' in src or invoked & {'view', 'v'}):
        labels.add('demo')
    if re.search(r'(?:>{1,2}\s*|sed -i .*? |(?:Path\(|=)["\x27])code/[\w./]+\.py\b', src):
        labels.add('code_edit_hint')
    if re.search(r'>{1,2}\s*memory/', src):
        labels.add('notes')
    if invoked & {'act', 'mov', 'pix', 'pts'} or 'dexjoco_' in src:
        labels.add('robot_hint')
    if re.search(r'\b(?:regression|replay|pytest|check\.py)\b', src, re.I):
        labels.add('test_hint')
    return sorted(labels or ['other'])


class StatusProjection:
    """Recognize one audited JS shorthand. Never evaluate author-supplied code."""
    def __init__(self):
        self.wrappers = set()
        self.registered = None
        self.helper = False

    def call(self, src):
        src = src.replace("'", '"')
        if 'store("m",' in src:
            self.helper = ('async(n,a={},key=n)' in src and 'store(key,x)' in src
                           and 'tools["mcp__auto_research__"+n]' in src)
        registering = self.helper and 'await eval(load("m"))("register",{' in src
        if registering or 'store("register",' in src:
            self.registered = None
        for name in re.findall(r'store\("(\w+)",', src):
            self.wrappers.discard(name)
        for name, body in re.findall(r'store\("(\w+)",\x60(async [^\x60]+)\x60\)', src):
            if ('let s=await ($'+'{load("m")})("status");'
                    'text([s.exploration_remaining,s.bundles[load("register").bundle]?.rehearsal_qualified])') in body:
                self.wrappers.add(name)
        names = re.findall(r'await eval\(load\("(\w+)"\)\)\(\d+\)', src)
        observed = self.helper and len(names) == 1 and names[0] in self.wrappers
        return registering, self.registered if observed else None


def replay(tag, events):
    """Take a snapshot before the first visible part of each response."""
    states, actions, evidence, outcomes = [], [], [], []
    counts, costs = Counter(), Counter()
    registered, qualified, opened, resolved, ids = set(), set(), set(), {}, {}
    aliases, calls, cells = set(), {}, {}
    projection = StatusProjection()
    bindings, run_refs = {}, {}
    last = {}
    current = None
    total = {}
    slots = None
    last_eval = None
    timeline = []

    for line, utc, kind, payload in events:
        if kind in ('message', 'call') and current is None:
            key = f'{tag}/{len(states)+1:04d}'
            states.append(dict(
                tag=tag, event_id=key, before_line=line, last_output=last.get('output'),
                last_message=last.get('message'), last_usage=last.get('usage'),
                receipts=len(ids), uncached=costs['input_tokens']-costs['cached_input_tokens'],
                output_tokens=costs['output_tokens'], images=counts['images'],
                calls=counts['calls'], messages=counts['messages'], pending_cells=len(cells),
                last_reported_remaining=slots, remaining_line=last.get('remaining'),
                open_ids_seen=len(opened), registered=len(registered), qualified=len(qualified),
                interactive_evaluations=counts['interactive'], interactive_success=counts['interactive_success'],
                rehearsals=counts['rehearsal'], rehearsal_success=counts['rehearsal_success'],
                last_evaluation=last_eval, last_evaluation_line=last.get('evaluation'),
                last_image_line=last.get('image'), submitted=bool(counts['submitted'])))
            current = dict(tag=tag, event_id=key, first_line=line, message_lines=[], call_lines=[],
                           labels=[], utc=utc)
            actions.append(current)
        if kind == 'usage':
            identity = (payload['thread_id'], payload['response_id'])
            require(payload['model'] == MODEL, 'wrong model')
            usage = {k: payload['usage'][k] for k in TOKENS}
            if identity in ids:
                require(ids[identity] == usage, 'inconsistent receipt')
                continue
            ids[identity] = usage
            costs.update(usage)
            total = payload['thread_token_usage']
            if current is not None:
                current['labels'] = sorted(set(current['labels'])) or ['message']
                current['receipt_line'] = line
                current = None
            timeline.append((line, costs.copy(), len(ids)))
            last['usage'] = line
            continue
        row = dict(tag=tag, line=line, utc=utc, kind=kind)
        if kind == 'message':
            current['message_lines'].append(line)
            counts['messages'] += 1
            last['message'] = line
            raw = payload
        elif kind == 'call':
            raw = payload.get('input', payload.get('arguments', ''))
            labels = classify(payload['name'], raw, aliases)
            current['call_lines'].append(line)
            current['labels'].extend(labels)
            counts['calls'] += 1
            origin = current['event_id']
            if payload['name'] == 'wait':
                origin = cells.pop(str(json.loads(raw)['cell_id']), origin)
            else:
                bindings[origin] = projection.call(raw)
            calls[payload['call_id']] = (origin, line)
            row.update(labels=labels, origin=origin)
        elif kind == 'output':
            raw = payload['output']
            texts, n = blocks(raw)
            origin, request = calls[payload['call_id']]
            row.update(origin=origin, request_line=request, images=n, facts=[])
            counts['images'] += n
            if n:
                last['image'] = line
            last['output'] = line
            for text in texts:
                if m := re.match(r'^Script running with cell ID (\d+)', text):
                    cells[m[1]] = origin
            registering, status_bundle = bindings.get(origin, (False, None))
            # A naked [integer, boolean] has no semantics without its producing
            # wrapper. Ambiguous outputs and unseen registrations stay missing.
            if sum(bool(re.fullmatch(r'\[\d+,(?:true|false)\]', t.strip())) for t in texts) != 1:
                status_bundle = None
            for fact in facts(texts, status_bundle=status_bundle):
                op = fact['kind']
                if op == 'open':
                    opened.add(fact['ref'])
                if op == 'registered':
                    registered.add(fact['bundle'])
                    if registering:
                        projection.registered = fact['bundle']
                if op == 'qualified':
                    qualified.add(fact['bundle'])
                if op == 'remaining':
                    slots = fact['slots']
                    last['remaining'] = line
                if op == 'submitted':
                    counts['submitted'] += 1
                if op == 'rehearsal':
                    # Collapse aliases only when an author-visible receipt binds
                    # both IDs. The supervisor's ID map is unavailable here.
                    refs = [fact['ref']]
                    if 'episode_id' in fact:
                        refs.append(fact['episode_id'])
                    existing = {run_refs[x] for x in refs if x in run_refs}
                    require(len(existing) <= 1, f'{tag} ambiguous rehearsal identity at {line}')
                    canonical = next(iter(existing), refs[0])
                    for x in refs:
                        run_refs[x] = canonical
                    if canonical != fact['ref']:
                        fact['reported_ref'], fact['ref'] = fact['ref'], canonical
                row['facts'].append(fact)
                if op in ('interactive', 'rehearsal'):
                    identity = (op, fact['ref'], fact['steps'] if op == 'interactive' else None)
                    value = (fact['steps'], fact['success'])
                    if identity in resolved:
                        require(resolved[identity] == value, f'{tag} contradictory feedback at {line}')
                        continue
                    resolved[identity] = value
                    counts[op] += 1
                    counts[op+'_success'] += fact['success'] is True
                    last_eval = dict(fact)
                    last['evaluation'] = line
                    outcomes.append(dict(**fact, origin=origin, line=line, utc=utc))
        row['sha256'] = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()
        evidence.append(row)
    require(current is None and ids and len({i[0] for i in ids}) == 1, 'unknown final receipt')
    require(all(costs[k] == total[k] for k in TOKENS), 'usage discrepancy')
    return states, actions, evidence, outcomes, timeline

def future(states, actions, outcomes, timeline):
    """First subsequent newly reported evaluation and first subsequent rehearsal."""
    for prior, action in zip(states, actions, strict=True):
        result = dict(tag=prior['tag'], event_id=prior['event_id'])
        for field, mode in [('next', None), ('next_rehearsal', 'rehearsal')]:
            later = next((x for x in outcomes if x['line'] > prior['before_line']
                          and mode in (None, x['kind'])), None)
            extra = dict(line=None, origin=None, mode=None, success=None, steps=None,
                         delay_s=None, responses=None, uncached=None, output_tokens=None)
            if later:
                _, cost, count = next(item for item in reversed(timeline) if item[0] < later['line'])
                delta = datetime.fromisoformat(later['utc']) - datetime.fromisoformat(action['utc'])
                extra.update(line=later['line'], origin=later['origin'], mode=later['kind'],
                             success=later['success'], steps=later['steps'],
                             delay_s=round(delta.total_seconds(), 3), responses=count-prior['receipts'],
                             uncached=cost['input_tokens']-cost['cached_input_tokens']-prior['uncached'],
                             output_tokens=cost['output_tokens']-prior['output_tokens'])
            result.update({field+'_'+k: v for k, v in extra.items()})
        yield result


def audit(tag, state, status, outcomes, evidence):
    """Outcome-only join. Never fill the visible prefix from supervisor records."""
    development = [x for x in state['results'] if x['mode'] in ('interactive', 'rehearsal')]
    formal = [x for x in state['results'] if x['mode'] == 'formal']
    sub = state.get('submission') or {}
    batch = state.get('formal_batch') or {}
    require(len(development) == state['exploration_started'], f'{tag} episode discrepancy')
    if status == 'complete':
        require(batch.get('status') == 'completed' and len(formal) == 150 and
                sorted(x['layout_id'] for x in formal) == list(range(150)), 'formal coverage')
        require(batch['bundle'] == sub['bundle'] and batch['sha256'] == sub['sha256']
                == state['bundles'][sub['bundle']]['sha256'], 'formal digest')
        require(all(x['sha256'] == sub['sha256'] and x['bundle'] == sub['bundle']
                    and x['layout_id']+1 == x['formal_episode_index'] for x in formal), 'wrong submission')
        require(sum(x['formal_outcome'] == 'success' for x in formal) == batch['success_count'],
                'formal outcomes')
    else:
        require(not sub and not batch and not formal, 'unexpected formal data')
    known = {}
    for row in evidence:
        for fact in row.get('facts', []):
            if fact['kind'] in ('registered', 'submitted'):
                key = fact['bundle']
                require(state['bundles'][key]['sha256'] == fact['sha256'], 'registration mismatch')
                if fact['kind'] == 'registered':
                    known.setdefault(key, row['line'])
                else:
                    require(key == sub['bundle'], 'submitted bundle mismatch')
    matched = {}
    for item in outcomes:
        matched.setdefault((item['kind'], item['ref']), []).append(item)
    episodes = []
    for number, episode in enumerate(development, 1):
        mode = episode['mode']
        ref = episode['run_id'] if mode == 'rehearsal' else episode['episode_id']
        refs = {ref, episode.get('episode_id')} - {None}
        queries = sorted((q for key in refs for q in matched.pop((mode, key), [])),
                         key=lambda q: q['line'])
        end = episode.get('end_step_id')
        visible = {}
        success = episode.get('task_complete', (episode.get('evaluation') or {}).get('task_complete'))
        for q in queries:
            if q.get('bundle'):
                require(q['bundle'] == episode['bundle'], 'incorrect rehearsal version')
            if q.get('episode_id'):
                require(q['episode_id'] == episode['episode_id'], 'incorrect rehearsal episode')
            if mode == 'interactive' and type(end) is int and 0 <= q['steps'] < end:
                continue
            require(q['steps'] == end and q['success'] == success, f'{tag} inconsistent receipt {number}')
            if not visible:
                visible = q
        episodes.append(dict(tag=tag, episode=number, mode=mode, version=episode.get('sha256'),
                             steps=episode.get('end_step_id'), success=success, ref=ref,
                             episode_id=episode.get('episode_id'), visible_queries=len(queries),
                             query_lines='|'.join(str(q['line']) for q in queries),
                             receipt_line=visible.get('line'), request_event=visible.get('origin')))
    require(not matched, f'{tag} unmatched visible receipt')
    versions = []
    for key, item in state['bundles'].items():
        if item.get('kind') == 'agent_checkpoint' or 'workspace_path' not in item:
            continue
        runs = [r for r in development if r.get('bundle') == key and r['mode'] == 'rehearsal']
        require(all(x['sha256'] == item['sha256'] for x in runs), 'wrong rehearsal version')
        submitted = key == sub.get('bundle')
        versions.append(dict(tag=tag, bundle=key, sha256=item['sha256'], registration_line=known.get(key),
                             rehearsals=len(runs), successes=sum(r.get('task_complete') is True for r in runs),
                             submitted=submitted, formal_n=len(formal) if submitted else None,
                             formal_wins=batch.get('success_count') if submitted else None))
    return episodes, sorted(versions, key=lambda r: r['registration_line'] or float('inf'))


def collect(index):
    require(eligible(index), 'not archived')
    tag = index.name
    meta = read(index/'start.json')
    root = (index/'session').resolve()
    require(root.parent == ROOT/'runtime/rax/auto-research' and root.name == meta['session']
            and meta['tag'] == tag and meta['model'] == MODEL, 'wrong session')
    state = read(root/'state.json')
    checkpoint = state.get('exploration_checkpoint') or {}
    require(state['bundles'].get(checkpoint.get('bundle'), {}).get('kind') == 'agent_checkpoint'
            and not state.get('active'), 'checkpoint required')
    rollout_dir = root/'codex-home/sessions'
    paths = list(rollout_dir.rglob('rollout-*.jsonl'))
    require(len(paths) == 1 and paths[0].resolve() == paths[0], 'expected one author')
    with paths[0].open('rb') as stream:
        states, actions, evidence, outcomes, timeline = replay(tag, records(stream))
    delayed = list(future(states, actions, outcomes, timeline))
    status = read(index/'archive-status.json')['stage']
    episodes, versions = audit(tag, state, status, outcomes, evidence)
    summary = dict(tag=tag, task=meta['task'], effort=meta['effort'], budget=meta['episodes'],
                   events=len(states), receipts=timeline[-1][-1],
                   calls=sum(x['kind'] == 'call' for x in evidence),
                   images=sum(x.get('images', 0) for x in evidence),
                   messages=sum(x['kind'] == 'message' for x in evidence),
                   visible_evaluations=sum(x['receipt_line'] is not None for x in episodes),
                   visible_queries=len(outcomes), charged=len(episodes), registered=len(versions),
                   rehearsals=sum(x['mode'] == 'rehearsal' for x in episodes),
                   rehearsal_wins=sum(x['mode'] == 'rehearsal' and x['success'] is True for x in episodes),
                   formal_n=(state.get('formal_batch') or {}).get('completed_episodes'),
                   formal_wins=(state.get('formal_batch') or {}).get('success_count'))
    return dict(prefix=states, actions=actions, evidence=evidence, delayed=delayed,
                episodes=episodes, versions=versions, summary=[summary])


def serialize(rows, as_csv=False):
    if not as_csv:
        return ''.join(json.dumps(r, sort_keys=True, ensure_ascii=False)+'\n' for r in rows)
    out = io.StringIO()
    if rows:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    return out.getvalue()


def build():
    tables = {}
    for idx in sorted((ROOT/'runs-astra').glob('A-*'))+sorted((ROOT/'runs-efficiency').glob('E-*')):
        if not eligible(idx):
            continue
        for name, rows in collect(idx).items():
            tables.setdefault(name, []).extend(rows)
    require(tables, 'no archived sessions')
    artifacts = {}
    for name, rows in tables.items():
        is_csv = name in ('delayed', 'episodes', 'versions', 'summary')
        path = f'eval/decisions/{name}.csv' if is_csv else f'data/decisions/{name}.jsonl'
        artifacts[path] = serialize(rows, is_csv)
    artifacts['reports/astra_decisions.md'] = report(tables)
    return artifacts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='compare in memory without writing')
    options = parser.parse_args()
    os.umask(0o077)
    for rel, text in build().items():
        path = ROOT/rel
        require(path.resolve() == path, f'redirected output {rel}')
        data = text.encode()
        if options.check:
            require(path.is_file() and path.read_bytes() == data, f'outdated {rel}')
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                tmp.write(data)
            os.replace(tmp.name, path)
        print(rel, len(data), hashlib.sha256(data).hexdigest()[:16])


def report(tables):
    summary = tables['summary']
    rows = [
        '# Astra 作者在看到反馈后做了什么', '',
        f"已核验 {len(summary)} 个归档会话、{sum(r['events'] for r in summary)} 次可见响应。"
        f"共 {sum(r['charged'] for r in summary)} 个开发局，其中 {sum(r['visible_evaluations'] for r in summary)} 个可将作者收到的结构化判定与闭局步数对应。"
        '交互中每个局号和步数只计一次，排练按运行去重。局内多次判定均保留，未见闭局回执则留空。'
        '下表各行是一位独立作者。图片数按工具实际转交的图片块计，允许重复。', '',
        '|会话|任务|预算与档位|响应 / 调用 / 公开消息|图片|判定次数|闭局判定可见 / 用局|登记数|排练通过|提交版正式通过|',
        '|---|---|---|---:|---:|---:|---:|---:|---:|---:|',
    ]
    for r in summary:
        score = f"{r['formal_wins']}/{r['formal_n']}" if r['formal_n'] else '缺失'
        rows.append(f"|{r['tag']}|{r['task']}|{r['budget']} · {r['effort']}|"
                    f"{r['events']} / {r['calls']} / {r['messages']}|{r['images']}|"
                    f"{r['visible_queries']}|{r['visible_evaluations']} / {r['charged']}|{r['registered']}|"
                    f"{r['rehearsal_wins']}/{r['rehearsals']}|{score}|")
    rows += [
        '', '**怎样复核一次选择。** [前缀](../data/decisions/prefix.jsonl)的 before_line 是本响应第一条公开消息或调用的行号，严格排除该行及后文。'
        '同一响应里的解释与调用一起放入[动作](../data/decisions/actions.jsonl)。[证据索引](../data/decisions/evidence.jsonl)记录可见消息、请求和结果的行号、时间、摘要，以及图片数与可识别的回执。'
        '只看同一 tag 且 line 小于 before_line 的证据。输出摘要按排序后的 JSON 计算，不导出代码、图片或对话原文。'
        '动作分类根据调用语法和已知包装器提取，允许多标签。读技能、修改文件和机器人动作的提示只能作为定位线索。', '',
        'last_reported_remaining 保留最近一次明确报告及其行号，后续消耗可能尚未反映。空值代表未见。成本按线程和响应去重且与线程总量核对，'
        '累计值是研究人员在截断点能对齐的用量，不能推断作者知道精确账单。消息与图片计数反映历史转交量，无法保证仍处于上下文。', '',
        '[延迟表](../eval/decisions/delayed.csv)按 event_id 对应随后首次新见判定和首次新见排练，包含是否成功、控制步、响应与词元增量及从首条可见动作算起的秒数。'
        'origin 指向原始请求，等待中已有请求也可能产生下一回执。后续无反馈留空。多行可以指向同一结果，不宜按行独立统计或跨行随机切分。'
        '[开发局](../eval/decisions/episodes.csv)、[版本](../eval/decisions/versions.csv)和[会话](../eval/decisions/summary.csv)只用于事后复核。'
        '未识别的返回格式保留相应开发局并置空回执行号。正式验收核对 150 个唯一布局、提交摘要及成功数，只归到实际提交版。', '',
        '在项目根目录运行 `python3 -B analysis/astra_decisions.py`，自动纳入新增的 A- 归档。'
        '程序先核验归档、正常退出和无隔离标记，再核冻结快照，仅读取匹配的公开记录及用量。'
        '运行 `python3 -B analysis/astra_decisions.py --check` 可在内存重建并逐字节校验全部导出。'

    ]
    return '\n'.join(rows)+'\n'


if __name__ == '__main__':
    main()
