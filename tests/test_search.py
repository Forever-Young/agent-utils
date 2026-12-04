import unittest
from unittest import mock

from agent_utils.agterm import search
from agent_utils.cli import BACK

W={'name':'w','default_agent':'claude','projects':[]}
A={'id':'a','name':'alpha','roots':['/tmp/sx/alpha'],'enabled':True}
B={'id':'b','name':'beta','roots':['/tmp/sx/beta'],'enabled':True}
W['projects']=[A,B]
DATA={'windows':[W],'providers':{'auto_detect':False,'enabled':['claude','codex']}}


def claude(roots,limit):
    return [{'conversation_id':'c-'+r[-5:],'cwd':r,'title':'fix '+r[-5:]} for r in roots]


def codex(roots,limit):
    return [{'conversation_id':'x1','cwd':roots[0]+'/sub','title':'codex job'}]


class SearchTests(unittest.TestCase):
    def run_search(self,picks):
        seen=[]
        def pick(title,entries,back=False):
            seen.append(entries);return picks.pop(0)(entries)
        with mock.patch('agent_utils.agterm.history.claude_history',claude),\
             mock.patch('agent_utils.agterm.history.codex_history',codex):
            result=search.search_sessions(DATA,W,A,pick=pick)
        return result,seen

    def test_current_project_only_by_default(self):
        _,seen=self.run_search([lambda e:None])
        labels=[l for l,_ in seen[0]]
        self.assertEqual(len(labels),3)  # toggle + claude + codex
        self.assertIn('Codex · codex job',labels)
        self.assertFalse(any('beta' in l for l in labels))

    def test_toggle_adds_all_projects_with_names(self):
        def toggle(e):return search.TOGGLE
        _,seen=self.run_search([toggle,lambda e:None])
        labels=[l for l,_ in seen[1]]
        self.assertTrue(any(l.endswith('· beta') for l in labels))
        self.assertTrue(any(l.endswith('· alpha') for l in labels))

    def test_pick_returns_project_with_session_folder_first(self):
        result,_=self.run_search([lambda e:e[2][1]])
        window,project,agent,ident=result
        self.assertEqual((agent,ident),('codex','x1'))
        self.assertEqual(project['roots'][0],search._root('/tmp/sx/alpha/sub'))
        self.assertEqual(project['name'],'alpha')

    def test_back_and_cancel_pass_through(self):
        self.assertIs(self.run_search([lambda e:BACK])[0],BACK)
        self.assertIsNone(self.run_search([lambda e:None])[0])

    def test_startup_menu_has_search_above_plain_shell(self):
        from agent_utils.agterm.startup import startup_choices,SEARCH
        labels=startup_choices('claude',DATA)
        self.assertEqual([v for _,v in labels[-2:]],[SEARCH,None])

    def test_kiro_sessions_listed_and_single_root(self):
        data={**DATA,'providers':{'auto_detect':False,'enabled':['kiro-cli']}}
        def kiro(roots,limit):
            return [{'conversation_id':'k1','cwd':roots[0],'title':'Kiro k1'}]
        picked=[]
        def pick(title,entries,back=False):picked.append(entries);return entries[1][1]
        multi={**A,'roots':['/tmp/sx/alpha','/tmp/sx/extra']}
        with mock.patch('agent_utils.agterm.history.kiro_history',kiro):
            window,project,agent,ident=search.search_sessions(data,W,multi,pick=pick)
        self.assertEqual((agent,ident),('kiro-cli','k1'))
        self.assertEqual(len(project['roots']),1)

    def test_agy_rows_are_global_and_resume_in_current_project(self):
        data={**DATA,'providers':{'auto_detect':False,'enabled':['agy']}}
        agy=lambda limit:[{'conversation_id':'g1','title':'plan talk'}]
        def pick(title,entries,back=False):return entries[1][1] if entries[1][0].endswith('any project') else None
        with mock.patch('agent_utils.agterm.history.agy_history',agy):
            window,project,agent,ident=search.search_sessions(data,W,B,pick=pick)
        self.assertEqual((agent,ident,project['name']),('agy','g1','beta'))

    def test_agy_table_parse(self):
        from agent_utils.agterm import history
        out='Saved conversations: 1\n\nID SIZE MODIFIED STATUS TITLE\n7c692a93-9ecb-49ac-a6bf-6269d6edcc32  3.8 MB    2026-11-29 09:05  idle    Fix the thing…\n'
        with mock.patch('subprocess.run',return_value=mock.Mock(stdout=out)):
            rows=history.agy_history(5)
        self.assertEqual(rows[0]['title'],'Fix the thing…')
        self.assertEqual(rows[0]['conversation_id'][:8],'7c692a93')

    def test_move_to_workspace(self):
        calls=[]
        ag=mock.Mock();ag.call=lambda *a,**k:calls.append(a)
        tree={'workspaces':[{'id':'ws1','name':'alpha','sessions':[]},{'id':'ws2','name':'beta','sessions':[{'id':'S'}]}]}
        self.assertIsNone(search.move_to_workspace(ag,tree,'S','W1','w',W,A))
        self.assertEqual(calls,[('session','move','ws1','--target','S','--window','W1')])
        calls.clear()
        self.assertIsNone(search.move_to_workspace(ag,tree,'S','W1','w',W,B))  # already there
        self.assertEqual(calls,[])
        self.assertIn('across windows',search.move_to_workspace(ag,tree,'S','W1','other',W,A))
        self.assertIn('No workspace',search.move_to_workspace(ag,{'workspaces':[]},'S','W1','w',W,A))


if __name__=='__main__':unittest.main()
