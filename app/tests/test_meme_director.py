import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from videostudio.meme_director import direct, apply_changes
from videostudio.meme_animation_script import AnimationCatalog, MemeScriptError

ROOT = Path(__file__).resolve().parents[1]


class DirectorTests(unittest.TestCase):
    def setUp(self):
        self.source = json.loads((ROOT/'tests/fixtures/meme-animation-script.json').read_text(encoding='utf8'))
        self.source['beats'][4]['act']=[]
        self.catalog = AnimationCatalog()

    def test_never_accepts_changes_to_narration_or_character_identity(self):
        for bad in ({'changes':[{'index':0,'text':'Different story'}]},
                    {'changes':[], 'cast':{'toi':{'name':'Other'}}},
                    {'changes':[{'index':0,'who':'other'}]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                apply_changes(self.source,bad,self.catalog,{'voice_id':self.source['narrator_voice'],'duration_seconds':20})

    def test_preserves_voice_pacing_and_body_appearance(self):
        source=copy.deepcopy(self.source);source.update(speed=1.23,start=.3,gap=.2)
        result=apply_changes(source,{'changes':[{'index':0,'emo':{'toi':'soc'}}]},self.catalog,
                             {'voice_id':source['narrator_voice'],'duration_seconds':20})
        self.assertEqual(result['cast'],source['cast'])
        self.assertEqual([b['text'] for b in result['beats']],[b['text'] for b in source['beats']])
        self.assertEqual((result['speed'],result['start'],result['gap']),(1.23,.3,.2))

    def test_resume_uses_verified_director_receipt_without_asking_again(self):
        with tempfile.TemporaryDirectory(dir=ROOT.parent/'data/test-tmp') as folder:
            p=SimpleNamespace(llm_json=Mock(return_value={'changes':[]}))
            j={'id':'fixture','output':folder,'request':{'voice_id':self.source['narrator_voice'],'duration_seconds':20}}
            rows=[{'duration':2} for _ in self.source['beats']]
            first=direct(p,j,self.source,lambda:None,rows)
            self.assertEqual(first,direct(p,j,self.source,lambda:None,rows))
            self.assertEqual(p.llm_json.call_count,1)

    def test_failure_preserves_source_and_can_resume_after_a_fixed_reply(self):
        with tempfile.TemporaryDirectory(dir=ROOT.parent/'data/test-tmp') as folder:
            before=copy.deepcopy(self.source)
            p=SimpleNamespace(llm_json=Mock(side_effect=[{'changes':[{'index':999,'pose':{}}]}, {'changes':[]}]))
            j={'id':'fixture','output':folder,'request':{'voice_id':self.source['narrator_voice'],'duration_seconds':20}}
            direct(p,j,self.source,lambda:None,[{'duration':2} for _ in self.source['beats']])
            self.assertEqual(self.source,before)
            self.assertEqual(p.llm_json.call_count,2)
