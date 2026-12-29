import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_utils.agterm import keys

BASE = 'http://localhost:5000'


def page(id, parent, url):
    return {'id': id, 'parent': parent, 'content': 'page', 'htmlOverlays': [{'page': url}]}


class FakeAgterm:
    def __init__(self, *nodes, **top):
        self.tree, self.calls = {'workspaces': [{'sessions': list(nodes)}], **top}, []

    def call(self, *args, json_result=False):
        if args[0] == 'tree':
            return {'tree': self.tree}
        self.calls.append(' '.join(args))
        return 'NEW'


def thread(id, session='c1', at='1', resolved=False):
    return {'thread_id': id, 'last_at': at, 'resolved': resolved, 'sessions': [{'host': 'x', 'session': session}]}


class Isolated(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.d = Path(tmp.name)
        clean = {k: v for k, v in os.environ.items() if not k.startswith(('AGTERM', 'AGT_'))}
        p = patch.dict(os.environ, {**clean, 'XDG_STATE_HOME': str(self.d), 'XDG_CONFIG_HOME': str(self.d/'c')}, clear=True)
        p.start(); self.addCleanup(p.stop)


class InboxKeyTests(Isolated):
    me = {'id': 'S1', 'foreground': ['claude', '--session-id', 'c1']}

    def press(self, ag, found, session='S1'):
        return keys.inbox_key(ag, session, 'W', base=BASE, found=found)

    def test_opens_the_newest_thread(self):
        ag = FakeAgterm(self.me)
        self.assertEqual(self.press(ag, [thread('msg_a'), thread('msg_b', at='2'), thread('msg_c', at='4', resolved=True),
                                         thread('msg_d', 'other', at='3')]), 'msg_b')
        self.assertEqual(ag.calls, ['session overlay open --url %s/#thread=msg_b --companion --js --navigation --follow --target S1 --window W' % BASE])

    def test_goes_to_an_open_page_and_back(self):
        ag = FakeAgterm(self.me, page('P1', 'S1', BASE + '/#thread=msg_a'))
        self.press(ag, [thread('msg_a')])
        self.assertEqual(self.press(ag, [], 'P1'), 'back')
        self.assertEqual(ag.calls, ['session select --target P1 --window W', 'session select --target S1 --window W'])

    def test_repairs_a_page_with_an_old_port(self):
        for old in ('http://localhost', 'http://localhost:4000'):
            for pressed_in in ('S1', 'P1'):
                ag = FakeAgterm(self.me, page('P1', 'S1', old + '/#thread=msg_a'))
                self.assertEqual(self.press(ag, [], pressed_in), 'msg_a')
                self.assertIn(BASE + '/#thread=msg_a', ag.calls[0])
                self.assertEqual(ag.calls[1:], ['session close --target P1 --window W'])

    def test_repairs_the_other_pages_quietly(self):
        ag = FakeAgterm(self.me, page('P1', 'S1', 'http://localhost/#thread=msg_a'), page('P2', 'S1', BASE + '/#thread=msg_b'))
        self.press(ag, [thread('msg_b', at='2'), thread('msg_a')])
        self.assertEqual(ag.calls[0], 'session select --target P2 --window W')
        self.assertNotIn('--follow', ag.calls[1]); self.assertIn('msg_a', ag.calls[1])
        self.assertEqual(ag.calls[2], 'session close --target P1 --window W')

    def test_home_page_without_a_thread(self):
        ag = FakeAgterm({'id': 'S1'}, page('X', 'S1', 'http://localhost:3000/'))
        self.assertEqual(self.press(ag, [thread('msg_a')]), 'home')
        self.assertIn('--url %s/ --companion' % BASE, ag.calls[0])
        ag = FakeAgterm({'id': 'S1'}, page('H', 'S1', BASE + '/'))
        self.press(ag, [])
        self.assertEqual(ag.calls, ['session select --target H --window W'])

    def test_conversation_saved_by_the_hook(self):
        with keys.rows.row('S1') as data:
            data['conversation'] = 'codex-1'
        self.assertEqual(self.press(FakeAgterm({'id': 'S1'}), [thread('msg_a', 'codex-1')]), 'msg_a')


class RecentTests(Isolated):
    def test_ids(self):
        tree = FakeAgterm({'id': 'a', 'status': 'blocked'}, {'id': 'b', 'statusSince': 9000}, {'id': 'c', 'statusSince': 10}, {'id': 'd'}).tree
        self.assertEqual(keys.recent_ids(tree, now=10000), ['a', 'b'])

    def test_toggle(self):
        ag, started = FakeAgterm({'id': 'a', 'status': 'active'}), []
        keys.recent_key(ag, 'W', spawn=lambda argv, **kw: started.append(argv))
        self.assertEqual(ag.calls, ['sidebar projection set recent a --window W', 'sidebar projection show recent --window W'])
        self.assertEqual(started[0][-4:], ['recent', '--keep', '--window', 'W'])
        ag = FakeAgterm(activeProjection='recent')
        self.assertEqual(keys.recent_key(ag, 'W', spawn=self.fail), 'all')
        self.assertEqual(ag.calls, ['sidebar mode tree --window W'])

    def test_updates_until_the_view_is_left(self):
        ag = FakeAgterm({'id': 'a', 'status': 'active'}, activeProjection='recent')
        turns = []

        def sleep(_):
            turns.append(1)
            if len(turns) == 3:
                ag.tree.pop('activeProjection')
        keys.keep_recent(ag, 'W', sleep)
        self.assertEqual(ag.calls, ['sidebar projection set recent a --window W'])


class CompanionTests(Isolated):
    def open(self, *args, nodes=(), **kw):
        ag = FakeAgterm({'id': 'S1'}, *nodes)
        return keys.open_companion(*args, target='S1', ag=ag, **kw), ag.calls

    def test_kinds(self):
        log, plan = self.d/'a b.log', self.d/'plan.md'
        log.touch(); plan.touch()
        call = self.open('log', str(log))[1][0]
        self.assertIn("--parent S1 --name log: a b.log", call); self.assertIn("-F '%s'" % log.resolve(), call); self.assertIn('--no-select', call)
        self.assertIn('--markdown %s --navigation --companion --target S1' % plan.resolve(), self.open('plan', str(plan))[1][0])
        self.assertIn('--url http://localhost:3000 --js --navigation --companion --target S1 --follow',
                      self.open('url', 'http://localhost:3000', show=True)[1][0])

    def test_refuses(self):
        for args in (('url', 'file:///etc/passwd'), ('plan', str(self.d/'none.md')), ('plan', __file__)):
            with self.assertRaises(ValueError):
                self.open(*args)

    def test_does_not_open_twice(self):
        log = self.d/'x.log'; log.touch()
        self.assertEqual(self.open('log', str(log), nodes=[{'id': 'L', 'parent': 'S1', 'name': 'log: x.log'}]), ('L', []))
        self.assertEqual(self.open('url', 'http://localhost:1/', nodes=[page('U', 'S1', 'http://localhost:1/')], show=True),
                         ('U', ['session select --target U']))


if __name__ == '__main__':
    unittest.main()
