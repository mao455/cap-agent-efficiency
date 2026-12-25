"""Behavioral checks for causal ordering, audit boundaries and unmatched versions."""
import json
from pathlib import Path
from unittest import TestCase, mock
from analysis import astra_decisions as a


def receipt(n):
    u = dict(input_tokens=10, cached_input_tokens=6, output_tokens=2, total_tokens=12)
    return dict(thread_id='thread', response_id=str(n), model=a.MODEL, usage=u,
                thread_token_usage={k: n*v for k, v in u.items()})


def transcript(success, words='run', source="await f('rehearse',{bundle:id})"):
    run = 'rehearsal-'+'c'*32
    events = [
        ('message', words),
        ('call', dict(name='exec', input=source, call_id='a')),
        ('usage', receipt(1)),
        ('usage', receipt(1)),
        ('output', dict(call_id='a', output='Script running with cell ID 34\n')),
        ('call', dict(name='wait', arguments='{"cell_id":"34"}', call_id='b')),
        ('usage', receipt(2)),
        ('output', dict(call_id='b', output=[
            dict(type='input_image'),
            dict(type='input_text', text=json.dumps(dict(result=success, step=7, logs='path/'+run)))])),
        ('message', 'end'),
        ('usage', receipt(3)),
    ]
    return [(i, f'2026-12-25T10:00:{i:02d}Z', k, v) for i, (k, v) in enumerate(events, 1)]


class TestDecisions(TestCase):
    def test_one_episode_can_have_several_feedback_steps(self):
        eid = 'tongs_exploration_0_abcd'
        def evaluation(step, won):
            return json.dumps(dict(evaluation_kind='binary_task_completion',
                                   task_complete=won, episode_id=eid, step_id=step))
        events = transcript(True)
        events[4][3]['output'] = evaluation(626, False)
        events[7][3]['output'] = [dict(type='text', text=evaluation(s, v))
                                    for s, v in ((626, False), (719, True))]
        state, act, evidence, results, costs = a.replay('A-test', events)
        self.assertEqual([r['line'] for r in results], [5, 8])
        self.assertEqual([r['interactive_evaluations'] for r in state], [0, 1, 2])
        self.assertIs(state[1]['last_evaluation']['success'], False)
        self.assertIs(state[2]['last_evaluation']['success'], True)
        self.assertEqual([x['next_success'] for x in a.future(state, act, results, costs)],
                         [False, True, None])
        frozen = dict(exploration_started=1, bundles={}, results=[
            dict(mode='interactive', episode_id=eid, end_step_id=719, task_complete=True)])
        episodes, _ = a.audit('A-test', frozen, 'no_delivery', results, evidence)
        self.assertEqual(len(episodes), 1)
        self.assertEqual(episodes[0]['query_lines'], '5|8')
        self.assertEqual(episodes[0]['receipt_line'], 8)
        partial, _ = a.audit('A-test', frozen, 'no_delivery', results[:1], evidence)
        self.assertIsNone(partial[0]['receipt_line'])
        self.assertIsNone(partial[0]['request_event'])
        for step, won in [(720, True), (719, False)]:
            with self.assertRaisesRegex(ValueError, 'inconsistent receipt'):
                a.audit('A-test', frozen, 'no_delivery',
                        [dict(results[-1], steps=step, success=won)], evidence)
        events[7][3]['output'] = evaluation(626, True)
        with self.assertRaisesRegex(ValueError, 'contradictory feedback'):
            a.replay('A-test', events)

    def test_projected_rehearsals_and_truncated_artifacts(self):
        eid = 'tongs_exploration_3_0123'
        bid, ref = 'b'*32, 'rehearsal-'+'c'*32
        short = json.dumps([bid, eid, 523, True, 0, 'episode_ended', None, None, []])
        timed = json.dumps([True, 523, 0, 'episode_ended', 36.1, 'runs/'+ref])
        sliced = json.dumps(dict(mode='rehearsal', reason='episode_ended', returncode=0,
            task_complete=True, episode_id=eid, start_step_id=0, end_step_id=523,
            artifacts=dict(directory='runs/'+ref, final_images=['unfinished'])), separators=(',', ':'))[:-6]
        self.assertEqual(list(a.facts([sliced.split(ref)[0]])), [])
        self.assertEqual([x['ref'] for x in a.facts([short, timed, sliced])], [eid, ref, ref])
        self.assertEqual(list(a.facts(['[4,true]', short.replace('true', '1')])), [])
        frozen = dict(exploration_started=1, bundles={}, results=[
            dict(mode='rehearsal', run_id=ref, episode_id=eid, bundle=bid, task_complete=True, end_step_id=523)])
        for first, other in [(short,sliced), (sliced,short), (timed,sliced)]:
            events = transcript(True)
            events[4][3]['output'] = first
            events[7][3]['output'] = other
            state, _, evidence, results, _ = a.replay('A-test',events)
            self.assertEqual([x['rehearsals'] for x in state], [0,1,1])
            episodes, _ = a.audit('A-test',frozen,'no_delivery',results,evidence)
            self.assertEqual(episodes[0]['receipt_line'], 5)

    def test_short_status_must_be_bound_to_visible_registration(self):
        m = a.StatusProjection()
        invoke = 'await eval(load("review"))(1)'
        helper = 'store("m",\x60async(n,a={},key=n)=>{let x=await tools["mcp__auto_research__"+n](a);store(key,x)}\x60)'
        wrapper = ('store("review",\x60async i=>{let s=await ($'+'{load("m")})("status");'
                   'text([s.exploration_remaining,s.bundles[load("register").bundle]?.rehearsal_qualified])}\x60)')
        m.call(helper)
        self.assertEqual(m.call(wrapper+invoke), (False, None))
        m.registered = 'observed'
        self.assertEqual(m.call(invoke), (False, 'observed'))
        self.assertEqual(m.call('text([4,true])'), (False, None))
        self.assertEqual(m.call('store("review",\x60async i=>text([4,true])\x60)'+invoke), (False, None))
        self.assertEqual(m.call('await eval(load("m"))("register",{})'), (True, None))
        self.assertIsNone(m.registered)

    def test_same_response_and_future_do_not_leak(self):
        state, act, _, outcomes, costs = a.replay('A-test', transcript(False))
        changed = a.replay('A-test', transcript(True, 'another', 'await f("submit")'))[0]
        self.assertEqual(state[:2], changed[:2])
        self.assertNotEqual(state[2], changed[2])
        self.assertEqual((state[0]['messages'], state[0]['calls'], state[0]['receipts']), (0, 0, 0))
        self.assertEqual((state[1]['rehearsals'], state[1]['pending_cells'], state[1]['receipts']), (0, 1, 1))
        self.assertEqual((state[2]['rehearsals'], state[2]['images'], state[2]['pending_cells']), (1, 1, 0))
        future = list(a.future(state, act, outcomes, costs))
        self.assertEqual(future[1]['next_origin'], state[0]['event_id'])
        self.assertIs(future[0]['next_success'], False)
        self.assertEqual(future[0]['next_output_tokens'], 4)
        self.assertEqual(future[0]['next_uncached'], 8)
        self.assertIsNone(future[2]['next_success'])

    def test_ignored_payload_is_never_decoded(self):
        ignored = b'{"timestamp":"x","ordinal":1,"type":"response_item","payload":{"type":"reasoning",invalid\n'
        allowed = (b'{"timestamp":"x","ordinal":2,"type":"response_item","payload":{"type":"message",'
                   b'"role":"assistant","content":[{"type":"output_text","text":"ok"}]}}\n')
        self.assertEqual(list(a.records([ignored, allowed])), [(2, 'x', 'message', 'ok')])

    def test_usage_mismatch_fails(self):
        events = transcript(False)
        events[-1][-1]['thread_token_usage']['output_tokens'] += 1
        with self.assertRaisesRegex(ValueError, 'usage discrepancy'):
            a.replay('A-test', events)

    def test_no_archive_no_session_reads(self):
        with mock.patch.object(Path, 'is_file', return_value=False), mock.patch.object(a, 'read') as reader:
            with self.assertRaisesRegex(ValueError, 'not archived'):
                a.collect(Path('A-not-real'))
            reader.assert_not_called()

    def test_missing_delivery_has_no_formal_rate(self):
        state = dict(exploration_started=1, results=[
            dict(mode='interactive', episode_id='x', evaluation={'task_complete': False}, end_step_id=3)],
            bundles={'b': dict(workspace_path='code', sha256='hash')})
        episodes, versions = a.audit('A-test', state, 'no_delivery', [], [])
        self.assertIsNone(episodes[0]['receipt_line'])
        self.assertIsNone(versions[0]['formal_wins'])
        self.assertIsNone(versions[0]['formal_n'])
        self.assertFalse(versions[0]['submitted'])

    def test_partial_then_full_rehearsal_and_qualification(self):
        ref = "rehearsal-"+"a"*32
        episode = "example_exploration_1_0123abcd"
        part = json.dumps(dict(mode="rehearsal", reason="episode_ended", returncode=0,
                          task_complete=True, episode_id=episode, start_step_id=0, end_step_id=19,
                          artifacts=dict(directory="runs/"+ref), more=[1,2,3]), separators=(",",":"))[:-3]
        projected = json.dumps([episode,19,True,0,"episode_ended",None,31.7,"runs/"+ref])
        status = json.dumps([4,{"example":{"rehearsal_qualified":True}},None])
        self.assertEqual(list(a.facts([part[:80]])), [])
        self.assertEqual(list(a.facts([part]))[0]["ref"],ref)
        events = transcript(True)
        events[4][3]["output"] = part
        events[7][3]["output"] = [dict(type="text",text=t) for t in (projected,status)]
        state, _, _, results, _ = a.replay("A-test",events)
        self.assertEqual([r["line"] for r in results],[5])
        self.assertEqual([s["rehearsals"] for s in state],[0,1,1])
        self.assertEqual([s["qualified"] for s in state],[0,0,1])
        self.assertEqual(state[-1]["last_reported_remaining"],4)
