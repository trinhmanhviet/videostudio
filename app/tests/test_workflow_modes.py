import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from videostudio.core import PermanentError, Store, validate_request
from videostudio.providers import Pipeline, NarrationDurationError, WRITER_LANDSCAPE, timeline_duration


class WorkflowModeRequestTests(unittest.TestCase):
    base = {'idea': 'A factual topic', 'voice_id': 'preset:test', 'duration_seconds': 45}

    def test_legacy_api_request_without_mode_stays_legacy_compatible(self):
        self.assertNotIn('workflow_mode', validate_request(self.base))

    def test_accepts_explicit_direct_chatgpt_research_mode(self):
        self.assertEqual(validate_request({**self.base,'workflow_mode':'research'})['workflow_mode'], 'research')

    def test_accepts_supplied_narration_and_keeps_lines(self):
        request = {**self.base, 'workflow_mode': 'provided_narration',
                   'idea': 'Dòng lời đọc thứ nhất.\n\nDòng thứ hai.'}
        normalized = validate_request(request)
        self.assertEqual(normalized['workflow_mode'], 'provided_narration')
        self.assertEqual(normalized['idea'], request['idea'])

    def test_rejects_unknown_mode_and_blank_supplied_lines(self):
        with self.assertRaises(ValueError):
            validate_request({**self.base, 'workflow_mode': 'skip_everything'})
        with self.assertRaises(ValueError):
            validate_request({**self.base, 'workflow_mode': 'provided_narration', 'idea': ' \n  \n'})

    def test_store_job_identity_includes_workflow_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / 'jobs.db', Path(tmp) / 'out')
            job, _ = store.create({**self.base, 'workflow_mode': 'provided_narration',
                                   'idea': 'Line one.\nLine two.'}, 'mode-key')
            self.assertEqual(job['request']['workflow_mode'], 'provided_narration')
            self.assertEqual(store.get(job['id'])['request']['idea'], 'Line one.\nLine two.')


class ResearchModeTests(unittest.TestCase):
    def test_provided_mode_uses_measured_speech_duration_everywhere(self):
        job={'request':{'workflow_mode':'provided_narration','duration_seconds':45},'checkpoints':{'speech':{'duration_seconds':31.25}}}
        self.assertEqual(timeline_duration(job),31.25)

    def test_requests_without_workflow_mode_also_use_measured_duration(self):
        job={'request':{'duration_seconds':45},'checkpoints':{'speech':{'duration_seconds':31.25}}}
        self.assertEqual(timeline_duration(job),31.25)

    def test_plan_requests_direct_structured_facts_without_required_urls(self):
        from types import SimpleNamespace
        pipeline=Pipeline.__new__(Pipeline);pipeline.preflight=lambda scope=None:{'ready':True,'checks':[]}
        pipeline.voices=SimpleNamespace(selected=lambda voice:None)
        prompts=[]
        context={'summary':'A directly researched summary.','facts':[{'claim':'One claim','explanation':'A direct explanation.'}],'uncertainties':[]}
        pipeline.llm_json=lambda prompt,check:(prompts.append(prompt) or {'title':'Topic','visual_prompt':'sieve','music_prompt':'quiet instrumental','research_context':context})
        job={'id':'job','request':{'workflow_mode':'research','idea':'topic','voice_id':'preset:test'}}
        with patch.dict('os.environ',{'VS_LLM_TRANSPORT':'cdp'}):result=pipeline.plan(job,lambda:None)
        self.assertEqual(result['research_context'],context)
        self.assertIn('Do not make independent URL access a prerequisite',prompts[0])
        self.assertNotIn('source_urls',result)

    def test_research_returns_chatgpt_context_without_fetching_urls(self):
        pipeline = Pipeline.__new__(Pipeline)
        context = {'summary': 'Direct research context', 'facts': [{'claim': 'A fact', 'basis': 'ChatGPT response'}], 'caveats': ['uncertain']}
        job = {'id': 'job', 'output': tempfile.mkdtemp(),
               'request': {'workflow_mode': 'research'},
               'checkpoints': {'plan': {'research_context': context}}}
        with patch('videostudio.sources.fetch_source', side_effect=AssertionError('must not fetch URLs')):
            result = pipeline.research(job, lambda: None)
        self.assertEqual(result['mode'], 'chatgpt_unverified')
        self.assertEqual(result['context'], context)
        self.assertEqual(result['sources'], [])


class ProvidedNarrationTests(unittest.TestCase):
    def test_visual_planning_maps_every_line_without_rewriting_narration(self):
        pipeline = Pipeline.__new__(Pipeline)
        calls = []
        def llm(prompt, check):
            calls.append(prompt)
            return {'scenes': [
                {'line_id': 'line-0001', 'visual_prompt': 'A ceramic sieve in a Neolithic kitchen', 'character_ids': []},
                {'line_id': 'line-0002', 'visual_prompt': 'Milk curds separating from whey', 'character_ids': []},
            ], 'characters': []}
        pipeline.llm_json = llm
        lines = 'Chiếc rây giữ lại sữa.\nSữa đông tách khỏi nước.'
        job = {'id': 'job', 'output': tempfile.mkdtemp(),
               'request': {'workflow_mode': 'provided_narration', 'idea': lines, 'duration_seconds': 30,
                           'image_provider': 'chatgpt'},
               'checkpoints': {'plan': {'title': 'Cheese', 'visual_style': 'warm documentary'},
                               'research': {'context': {}, 'sources': []}}}
        result = pipeline._provided_script_draft(job, lambda: None)
        self.assertEqual([scene['narration'] for scene in result['scenes']], lines.splitlines())
        self.assertEqual([scene['scene_id'] for scene in result['scenes']], ['line-0001', 'line-0002'])
        self.assertIn('visual metadata only', calls[0].lower())
        self.assertIn(WRITER_LANDSCAPE, calls[0])

    def test_visual_plan_tells_the_writer_pictures_are_landscape(self):
        from types import SimpleNamespace
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.preflight = lambda scope=None: {'ready': True, 'checks': []}
        pipeline.voices = SimpleNamespace(selected=lambda voice: None)
        prompts = []
        pipeline.llm_json = lambda prompt, check: (prompts.append(prompt) or {'title': 'T', 'visual_style': 'documentary', 'music_prompt': 'piano', 'characters': []})
        job = {'id': 'job', 'request': {'workflow_mode': 'provided_narration', 'idea': 'Một dòng.', 'voice_id': 'preset:test', 'image_provider': 'comfy'}}
        with patch.dict('os.environ', {'VS_LLM_TRANSPORT': 'cdp'}):
            pipeline.plan(job, lambda: None)
        self.assertIn(WRITER_LANDSCAPE, prompts[0])
        self.assertIn('16:9', WRITER_LANDSCAPE)
        self.assertIn('never write an aspect ratio', WRITER_LANDSCAPE)

    def test_character_ids_in_capitals_are_made_lower_case_not_refused(self):
        # 2026-12-08, Satoshi: ChatGPT wrote CHAR_001...; the video stopped at the plan three times.
        from types import SimpleNamespace
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.preflight = lambda scope=None: {'ready': True, 'checks': []}
        pipeline.voices = SimpleNamespace(selected=lambda voice: None)
        people = [{'character_id': 'CHAR_001', 'name': 'A', 'description': 'A man.'},
                  {'character_id': 'char 001', 'name': 'B', 'description': 'A woman.'},
                  {'character_id': '7', 'name': 'C', 'description': 'A child.'}]
        pipeline.llm_json = lambda prompt, check: {'title': 'T', 'visual_style': 'documentary', 'music_prompt': 'piano', 'characters': people}
        job = {'id': 'job', 'request': {'workflow_mode': 'provided_narration', 'idea': 'Một dòng.', 'voice_id': 'preset:test', 'image_provider': 'comfy'}}
        with patch.dict('os.environ', {'VS_LLM_TRANSPORT': 'cdp'}):
            plan = pipeline.plan(job, lambda: None)
        self.assertEqual([c['character_id'] for c in plan['characters']], ['char_001', 'char_001_2', 'c_7'])

    def test_one_long_paragraph_is_split_into_sentence_scenes(self):
        from videostudio.providers import narration_lines
        sentence = 'Cảnh sát đến ngôi nhà lúc nửa đêm và thấy cửa sau vẫn mở toang. '
        story = (sentence * 12).strip()
        lines = narration_lines(story)
        self.assertGreater(len(lines), 2)
        self.assertTrue(all(len(line) <= 260 for line in lines))
        self.assertEqual(' '.join(lines), story)
        self.assertEqual(narration_lines('Dòng một.\n\nDòng hai.'), ['Dòng một.', 'Dòng hai.'])
        long_word = 'x' * 400
        self.assertEqual(narration_lines(long_word), [long_word])
        quoted = '“A lô! Tôi là Jennifer.” Cô nói. ' * 10
        self.assertEqual(' '.join(narration_lines(quoted)), quoted.strip())

    def test_visual_mapping_must_cover_each_input_line_exactly_once(self):
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.llm_json = lambda prompt, check: {'scenes': [
            {'line_id': 'line-0001', 'visual_prompt': 'A sieve', 'character_ids': []},
            {'line_id': 'line-0001', 'visual_prompt': 'Milk', 'character_ids': []},
        ], 'characters': []}
        job = {'id': 'job', 'output': tempfile.mkdtemp(),
               'request': {'workflow_mode': 'provided_narration', 'idea': 'First line.\nSecond line.', 'duration_seconds': 30},
               'checkpoints': {'plan': {'title': 'test'}, 'research': {'context': {}, 'sources': []}}}
        with self.assertRaises(ValueError):
            pipeline._provided_script_draft(job, lambda: None)

    def _parts_job(self, count):
        lines = [f'Dòng số {i + 1}.' for i in range(count)]
        job = {'id': 'job', 'output': tempfile.mkdtemp(),
               'request': {'workflow_mode': 'provided_narration', 'idea': '\n'.join(lines), 'duration_seconds': 30},
               'checkpoints': {'plan': {'title': 'T', 'visual_style': 'documentary', 'visual_grouping_version': 1,
                                        'characters': [{'character_id': 'satoshi', 'name': 'Satoshi', 'description': 'A man.'}]},
                               'research': {'context': {}, 'sources': []}}}
        return job, lines

    @staticmethod
    def _answer_for(prompt):
        import json, re
        data = json.loads(prompt[prompt.index('{"line_ids"'):])
        ids = data['line_ids']
        return data, {'scenes': [{'line_id': line_id, 'visual_prompt': 'The same desk', 'visual_group_id': 'desk',
                                  'character_ids': ['satoshi']} for line_id in ids],
                      'characters': [{'character_id': 'satoshi', 'name': 'Satoshi',
                                      'appearance_evidence': ['grey hoodie', f'part of {ids[0]}']}]}

    def test_a_long_narration_is_asked_in_parts_and_put_back_together(self):
        # 2026-12-08, Satoshi: one answer for 132 lines came back empty three times.
        job, lines = self._parts_job(100)
        pipeline = Pipeline.__new__(Pipeline)
        seen = []

        def llm(prompt, check):
            data, answer = self._answer_for(prompt)
            seen.append(data)
            return answer
        pipeline.llm_json = llm
        result = pipeline._provided_script_draft(job, lambda: None)
        self.assertEqual([len(d['line_ids']) for d in seen], [34, 34, 32])
        self.assertEqual([i for d in seen for i in d['line_ids']], [f'line-{i + 1:04}' for i in range(100)])
        self.assertEqual(seen[1]['context_before'], lines[31:34])
        self.assertEqual(seen[1]['previous_visual_prompt'], 'The same desk')
        self.assertEqual(seen[0]['previous_visual_prompt'], '')
        # One label per part: the same label in two parts is never merged into one picture.
        self.assertEqual(len(result['scenes']), 3)
        self.assertEqual(result['narration'], ' '.join(lines))
        self.assertEqual(' '.join(s['narration'] for s in result['scenes']), ' '.join(lines))
        self.assertEqual(result['characters'], [{'character_id': 'satoshi', 'name': 'Satoshi', 'appearance_evidence':
                         ['grey hoodie', 'part of line-0001', 'part of line-0035', 'part of line-0069']}])

    def test_a_short_narration_keeps_its_one_request_unchanged(self):
        import json
        job, lines = self._parts_job(40)
        pipeline = Pipeline.__new__(Pipeline)
        prompts = []

        def llm(prompt, check):
            prompts.append(prompt)
            return self._answer_for(prompt)[1]
        pipeline.llm_json = llm
        result = pipeline._provided_script_draft(job, lambda: None)
        self.assertEqual(len(prompts), 1)
        plan = job['checkpoints']['plan']
        self.assertTrue(prompts[0].endswith(json.dumps({'line_ids': [f'line-{i + 1:04}' for i in range(40)], 'narration_lines': lines,
                                                         'visual_style': 'documentary', 'planned_characters': plan['characters']}, ensure_ascii=False)))
        self.assertNotIn('This is part', prompts[0])
        self.assertEqual(len(result['scenes']), 1)
        self.assertEqual(result['characters'][0]['appearance_evidence'], ['grey hoodie', 'part of line-0001'])

    def test_a_part_that_misses_a_line_stops_the_script(self):
        job, _ = self._parts_job(90)
        pipeline = Pipeline.__new__(Pipeline)

        def llm(prompt, check):
            data, answer = self._answer_for(prompt)
            if data['line_ids'][0] != 'line-0001':
                answer['scenes'].pop()
            return answer
        pipeline.llm_json = llm
        with self.assertRaises(ValueError):
            pipeline._provided_script_draft(job, lambda: None)

    def test_an_empty_chatgpt_answer_is_asked_again_before_the_step_fails(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from videostudio.providers import TransientBrowserError
        empty = Mock(status_code=409, json=lambda: {'ok': False, 'code': 'ask_again', 'error': 'empty'}, text='')
        good = Mock(status_code=200, json=lambda: {'ok': True, 'data': {'your_response': {'fine': 1}}}, text='')
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.context = SimpleNamespace(job='job', text_provider=None)
        with patch.dict('os.environ', {'VS_LLM_TRANSPORT': 'cdp'}), patch('videostudio.providers.httpx.post', side_effect=[empty, good]) as post:
            self.assertEqual(pipeline.llm_json('prompt', lambda: None), {'fine': 1})
        self.assertEqual(post.call_count, 2)
        with patch.dict('os.environ', {'VS_LLM_TRANSPORT': 'cdp'}), patch('videostudio.providers.httpx.post', return_value=empty) as post:
            with self.assertRaises(TransientBrowserError):
                pipeline.llm_json('prompt', lambda: None)
        self.assertEqual(post.call_count, 3)

    def test_a_browser_hiccup_that_sent_nothing_is_tried_again_after_a_pause(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        hiccup = Mock(status_code=503, json=lambda: {'ok': False, 'code': 'browser_unavailable', 'error': 'Composer unavailable; no prompt sent'}, text='')
        good = Mock(status_code=200, json=lambda: {'ok': True, 'data': {'your_response': {'fine': 1}}}, text='')
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.context = SimpleNamespace(job='job', text_provider=None)
        with patch.dict('os.environ', {'VS_LLM_TRANSPORT': 'cdp'}), patch('videostudio.providers.UNSENT_PAUSE', 0),                 patch('videostudio.providers.httpx.post', side_effect=[hiccup, good]) as post:
            self.assertEqual(pipeline.llm_json('prompt', lambda: None), {'fine': 1})
        self.assertEqual(post.call_count, 2)

    def test_an_answer_string_missing_its_last_bracket_is_still_read(self):
        from videostudio.providers import closed_json
        self.assertEqual(closed_json('{"scenes":[{"index":0,"prompt":"a \\"quoted\\" word }"}]'),
                         {'scenes': [{'index': 0, 'prompt': 'a "quoted" word }'}]})
        self.assertEqual(closed_json('{"a": 1}'), {'a': 1})
        self.assertIsNone(closed_json('{"a": [1}'))          # wrong bracket order is not guessed
        self.assertIsNone(closed_json('{"a": "open string'))  # cut inside a text is not guessed
        self.assertIsNone(closed_json('not json'))

    def test_supplied_narration_is_never_rewritten_after_duration_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', {'VS_DURATION_REWRITE_ATTEMPTS': '3'}):
            pipeline = Pipeline.__new__(Pipeline)
            original = {'narration': 'Keep these exact words.', 'scenes': [
                {'scene_id': 'line-0001', 'narration': 'Keep these exact words.', 'visual_prompt': 'A quiet room'}]}
            job = {'id': 'job', 'output': tmp,
                   'request': {'workflow_mode': 'provided_narration', 'idea': 'Keep these exact words.',
                               'duration_seconds': 30, 'voice_id': 'preset:test'},
                   'checkpoints': {'script': original, 'research': {'context': {}, 'sources': []}}}
            pipeline._speech_attempt = lambda *args: (_ for _ in ()).throw(NarrationDurationError('too long'))
            pipeline.llm_json = lambda *args: self.fail('must not ask ChatGPT to rewrite supplied narration')
            with self.assertRaises(PermanentError):
                pipeline.speech(job, lambda: None)


if __name__ == '__main__':
    unittest.main()
