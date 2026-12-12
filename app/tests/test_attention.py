"""Attention is a relation between a person, an action and a target, not a flattering portrait."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from videostudio import attention, scene_review, sequence_plan, video_review
from videostudio.core import digest


def plan(index=0, mode='task_attention', target='screen'):
    return {'index': index, 'function': 'action', 'location': 'office', 'shot_size': 'wide',
            'camera_angle': 'profile', 'people_count': 1, 'characters': ['investigator'],
            'blocking': 'The investigator sits at the desk, using the keyboard in front of him.',
            'gaze': 'He attends to the screen in front of him.', 'key_object': 'monitor',
            'light': 'daylight', 'reason': 'He reads the message.', 'exception_reason': '',
            'attention_targets': [{'id': 'screen', 'type': 'screen', 'description': 'computer monitor', 'position': 'left'},
                                  {'id': 'ledger', 'type': 'object', 'description': 'hardware wallet in his hands', 'position': 'lower centre'},
                                  {'id': 'window', 'type': 'environment', 'description': 'apartment window', 'position': 'right'}],
            'attention_intents': [{'character_id': 'investigator', 'target_id': target, 'mode': mode,
                                   'reason': '', 'allowed_target_ids': []}]}


def observation(target='screen', basis='eyes', consistency='aligned'):
    return {'character_id': 'investigator', 'observed_target_id': target, 'evidence_basis': basis,
            'consistency': consistency, 'evidence': 'His eyes and face point toward ' + str(target) + '.'}


def verdict(target='screen', basis='eyes', consistency='aligned', **extra):
    return {'index': 0, 'ok': True, 'shows': 'The investigator uses the computer and looks toward ' + str(target) + '.',
            'problems': [], 'fixed_prompt': '', 'observed_attention': [observation(target, basis, consistency)],
            'description_consistency': 'consistent', 'non_attention_ok': True, **extra}


class InitialRegressionTests(unittest.TestCase):
    def test_the_visual_plan_keeps_each_person_and_attention_target(self):
        raw = plan()
        rows, refused = sequence_plan.clean_visual([raw], {0}, ['investigator'])
        self.assertEqual(refused, {})
        self.assertEqual(rows[0].get('attention_intents'), raw['attention_intents'])
        self.assertEqual(rows[0].get('attention_targets'), raw['attention_targets'])

    def test_ok_true_cannot_approve_a_person_looking_away_from_the_task(self):
        # Satoshi 44/47/53/54: QA sees the wrong target but still returns ok=true.
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            picture = out / 'images-0000.png'
            Image.new('RGB', (640, 360), (20, 50, 90)).save(picture)
            asks, redraws = [], []

            def ask(prompt, check, attachments=None):
                asks.append(prompt)
                return {'pictures': [verdict('camera', consistency='misaligned')]}

            def redraw(index, text, attempt):
                redraws.append(attempt)
                Image.new('RGB', (640, 360), (attempt * 60, 50, 90)).save(picture)
                picture.with_suffix('.checkpoint.json').write_text(json.dumps({'review_redraws': attempt}), encoding='utf8')

            director = SimpleNamespace(has=lambda path: True, manifest=lambda: {'name': 'image-director', 'version': '1.2.0'},
                                       request=lambda request, **values: json.dumps(values))
            job = {'id': 'attention-test', 'output': str(out), 'request': {}, 'checkpoints': {}}
            scenes = [{'narration': 'He reads the monitor.', 'visual_prompt': 'He sits and reads the monitor.'}]
            with patch.object(scene_review.skill_loader, 'for_job', return_value=director), \
                    patch.object(scene_review, 'SCENE_REVIEW_ROOT', out / 'copies'):
                result = scene_review.review_and_fix(SimpleNamespace(llm_json=ask), job, scenes, redraw,
                                                     lambda: None, lambda line: None, plan={0: plan()})
            self.assertEqual(result['still_wrong'], [1])
            self.assertEqual(redraws, [1, 2])
            saved = json.loads(picture.with_suffix('.review.json').read_text(encoding='utf8'))
            self.assertFalse(saved['ok'])
            self.assertEqual(saved['sha256'], digest(picture))


class AttentionContractTests(unittest.TestCase):
    def test_invalid_contracts_are_refused_instead_of_silently_cleaned_away(self):
        variants = []
        p = plan(); p.pop('attention_intents'); variants.append(p)
        p = plan(); p['attention_intents'] = []; variants.append(p)
        p = plan(); p['attention_intents'][0]['target_id'] = 'monitor_alias'; variants.append(p)
        p = plan(); p['attention_intents'][0]['target_id'] = ['screen']; variants.append(p)
        p = plan(); p['attention_intents'] *= 2; variants.append(p)
        p = plan(); p['attention_targets'] *= 2; variants.append(p)
        for raw in variants:
            with self.subTest(raw=raw):
                rows, refused = sequence_plan.clean_visual([raw], {0}, ['investigator'], require_attention=True)
                self.assertEqual(rows, {})
                self.assertIn(0, refused)

    def test_both_visible_characters_need_independent_intents(self):
        p = plan(); p.update(people_count=2, characters=['investigator', 'weber'])
        with self.assertRaises(ValueError):
            attention.clean_plan(p)

    def test_a_small_dialogue_cannot_hide_the_second_person_as_an_unreviewed_extra(self):
        p = plan(); p['people_count'] = 2
        with self.assertRaises(ValueError):
            attention.clean_plan(p)

    def test_legacy_rows_still_work_without_attention(self):
        p = {k: v for k, v in plan().items() if not k.startswith('attention_')}
        rows, refused = sequence_plan.clean_visual([p], {0}, ['investigator'])
        self.assertEqual(refused, {})
        self.assertNotIn('attention_intents', rows[0])

    def test_a_people_free_picture_has_no_fabricated_attention(self):
        p = plan(); p.update(people_count=0, characters=[], attention_targets=[], attention_intents=[])
        self.assertEqual(attention.assess(p, verdict(observed_attention=[]))['status'], 'pass')

    def test_a_contextual_exception_needs_a_concrete_reason_and_alternative(self):
        p = plan(mode='contextual')
        for reason, allowed in [('', ['window']), ('natural behavior', ['window']), ('He reacts to the knock from the window.', [])]:
            p['attention_intents'][0].update(reason=reason, allowed_target_ids=allowed)
            with self.assertRaises(ValueError):
                attention.clean_plan(p)

    def test_camera_cannot_be_mislabelled_as_the_required_screen(self):
        p = plan()
        p['attention_targets'][0]['id'] = 'camera'
        p['attention_intents'][0]['target_id'] = 'camera'
        with self.assertRaises(ValueError):
            attention.clean_plan(p)


class AttentionDecisionTests(unittest.TestCase):
    def test_the_four_satoshi_failures_cannot_be_overruled_by_ok_true(self):
        for scene, target, wrong in [(44, 'screen', 'camera'), (47, 'screen', 'window'),
                                     (53, 'ledger', 'window'), (54, 'screen', 'window')]:
            with self.subTest(scene=scene):
                row = verdict(wrong, consistency='aligned')  # even an erroneous "aligned" must not overrule IDs
                parsed = scene_review._rows({'pictures': [row]}, {0}, {0: plan(target=target)}, True)[0]
                self.assertFalse(parsed['ok'])
                self.assertEqual(parsed['qa_status'], 'fail')

    def test_head_body_evidence_is_enough_for_a_task_seen_over_the_shoulder(self):
        self.assertEqual(attention.assess(plan(), verdict(basis='head_body'))['status'], 'pass')

    def test_hidden_eyes_cannot_prove_direct_eye_contact(self):
        result = attention.assess(plan(mode='direct_gaze'), verdict(basis='head_body'))
        self.assertEqual(result['status'], 'uncertain')
        self.assertFalse(result['needs_recheck'])

    def test_hands_on_keyboard_alone_do_not_prove_attention(self):
        result = attention.assess(plan(), verdict(basis='interaction'))
        self.assertEqual(result['status'], 'uncertain')

    def test_clear_exclusion_can_prove_wrong_attention_without_naming_the_actual_destination(self):
        row = verdict(None, consistency='misaligned')
        row['observed_attention'][0]['excluded_target_ids'] = ['screen']
        self.assertEqual(attention.assess(plan(), row)['status'], 'fail')

    def test_partial_exclusion_does_not_reject_a_still_possible_contextual_alternative(self):
        p = plan(mode='contextual')
        p['attention_intents'][0].update(reason='He is glancing at the window after an audible knock.', allowed_target_ids=['window'])
        row = verdict(None, consistency='misaligned')
        row['observed_attention'][0]['excluded_target_ids'] = ['screen']
        self.assertEqual(attention.assess(p, row)['status'], 'uncertain')
        row['observed_attention'][0]['excluded_target_ids'].append('window')
        self.assertEqual(attention.assess(p, row)['status'], 'fail')

    def test_an_observed_target_cannot_also_be_excluded(self):
        row = verdict()
        row['observed_attention'][0]['excluded_target_ids'] = ['screen']
        result = attention.assess(plan(), row)
        self.assertEqual(result['status'], 'uncertain')
        self.assertTrue(result['needs_recheck'])

    def test_a_clear_wrong_target_fails_even_if_the_target_is_offscreen(self):
        p = plan(); p['attention_targets'][0]['position'] = 'offscreen_left'
        self.assertEqual(attention.assess(p, verdict(basis='head_body'))['status'], 'pass')
        self.assertEqual(attention.assess(p, verdict('window', consistency='misaligned'))['status'], 'fail')

    def test_a_concrete_reaction_can_use_the_planned_alternate_target(self):
        p = plan(mode='contextual')
        p['attention_intents'][0].update(reason='He turns toward the window after hearing a knock there.', allowed_target_ids=['window'])
        self.assertEqual(attention.assess(p, verdict('window'))['status'], 'pass')
        self.assertEqual(attention.assess(p, verdict('camera'))['status'], 'fail')

    def test_intentionally_looking_away_is_checked_against_the_declared_alternative(self):
        p = plan(mode='intentional_away')
        p['attention_intents'][0].update(reason='He deliberately avoids the screen after seeing the loss.', allowed_target_ids=['window'])
        self.assertEqual(attention.assess(p, verdict('window'))['status'], 'pass')
        self.assertEqual(attention.assess(p, verdict('screen'))['status'], 'fail')

    def test_missing_duplicate_and_unknown_observations_are_uncertain(self):
        for rows in [None, [], [observation(), observation()], [dict(observation(), character_id='someone_else')],
                     [dict(observation(), observed_target_id=['screen'])], [dict(observation(), character_id=['investigator'])],
                     [dict(observation(), observed_target_id='monitor_alias')]]:
            with self.subTest(rows=rows):
                result = attention.assess(plan(), verdict(observed_attention=rows))
                self.assertEqual(result['status'], 'uncertain')
                self.assertTrue(result['needs_recheck'])

    def test_conflicting_description_requires_a_focused_recheck(self):
        result = attention.assess(plan(), verdict(description_consistency='conflicting'))
        self.assertEqual(result['status'], 'uncertain')
        self.assertTrue(result['needs_recheck'])

    def test_an_unresolved_description_conflict_cannot_prove_a_wrong_target(self):
        result = attention.assess(plan(), verdict('camera', description_consistency='conflicting'))
        self.assertEqual(result['status'], 'uncertain')
        self.assertTrue(result['needs_recheck'])

    def test_blank_problem_strings_do_not_trigger_a_redraw(self):
        row = verdict(problems=[' ', ''])
        parsed = scene_review._rows({'pictures': [row]}, {0}, {0: plan()}, True)[0]
        self.assertTrue(parsed['ok'])
        self.assertEqual(parsed['qa_status'], 'pass')

    def test_an_uncertain_attention_only_failure_is_not_a_definite_physical_failure(self):
        row = verdict('camera', ok=False, description_consistency='conflicting', problems=['The gaze accounts disagree.'])
        parsed = scene_review._rows({'pictures': [row]}, {0}, {0: plan()}, True)[0]
        self.assertEqual(parsed['qa_status'], 'uncertain')

    def test_a_separately_confirmed_physical_failure_still_needs_redrawing(self):
        row = verdict(None, basis='none', consistency='uncertain', ok=False, non_attention_ok=False,
                      description_consistency='uncertain', problems=['The body is duplicated.'])
        parsed = scene_review._rows({'pictures': [row]}, {0}, {0: plan()}, True)[0]
        self.assertEqual(parsed['qa_status'], 'fail')

    def test_missing_non_attention_judgment_cannot_silently_pass(self):
        row = verdict(); row.pop('non_attention_ok')
        parsed = scene_review._rows({'pictures': [row]}, {0}, {0: plan()}, True)[0]
        self.assertEqual(parsed['qa_status'], 'uncertain')
        self.assertTrue(parsed['needs_recheck'])

    def test_a_missing_plan_never_counts_as_approval(self):
        self.assertEqual(attention.assess(None, verdict())['status'], 'uncertain')

    def test_a_free_text_phrase_is_not_used_as_a_gaze_detector(self):
        row = verdict(shows='He does NOT look at the camera; he reads his monitor.')
        self.assertEqual(attention.assess(plan(), row)['status'], 'pass')


class MotionAttentionTests(unittest.TestCase):
    def test_motion_receives_attention_contract_observations_and_source_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp); picture = out / 'images-0000.png'
            Image.new('RGB', (640, 360), (80, 70, 60)).save(picture)
            p = plan()
            (out / sequence_plan.PLAN_FILE).write_text(json.dumps({'plan': [p]}), encoding='utf8')
            review = dict(verdict('camera'), policy=scene_review.POLICY, sha256=digest(picture), review_schema=attention.SCHEMA,
                          attention_contract_key=attention.contract_key(p), qa_status='fail', attention_status='fail')
            picture.with_suffix('.review.json').write_text(json.dumps(review), encoding='utf8')
            asked = []
            def ask(prompt, check, attachments=None):
                data = json.loads(prompt); asked.append(data)
                if data['request'] == 'requests/motion-plan.md':
                    return {'scenes': [{'index': 0, 'camera_move': 'static', 'move_reason': 'The view keeps the workstation stable.',
                                        'subject_motion': 'person', 'action': 'He pauses the typing with his hands still on the keys.',
                                        'end_frame': 'His hands rest on the keyboard.', 'exception_reason': ''}]}
                return {'scenes': [{'index': 0, 'prompt': 'The investigator pauses at his workstation. ' * 12}]}
            director = SimpleNamespace(name='motion-director', version='1.2.0', has=lambda path: True, manifest=lambda: {'name': 'motion-director', 'version': '1.2.0'},
                                       request=lambda request, **values: json.dumps(dict(request=request, **values)))
            context = scene_review.review_context(director, p, 'He reads the message.', 'He looks at the screen.')
            picture.with_suffix('.review-input.json').write_text(json.dumps(context), encoding='utf8')
            review['review_key'] = context['review_key']
            picture.with_suffix('.review.json').write_text(json.dumps(review), encoding='utf8')
            job = {'id': 'motion-attention', 'output': str(out), 'request': {}, 'checkpoints': {}}
            folder = out / 'motion'; folder.mkdir()
            with patch.object(sequence_plan.skill_loader, 'for_job', return_value=director):
                sequence_plan.direct_motion(SimpleNamespace(llm_json=ask), job, [{'path': str(picture), 'duration': 3}],
                                            [('He reads the message.', 'He looks at the screen.')], folder, True, lambda: None, lambda line: None)
            items = json.loads(asked[0]['scenes'])
            self.assertEqual(items[0]['picture_plan'].get('attention_intents'), p['attention_intents'])
            self.assertEqual(items[0].get('attention_review', {}).get('qa_status'), 'fail')
            self.assertEqual(items[0]['attention_review']['observed_attention'][0]['observed_target_id'], 'camera')
            # Same picture, new contract: the old QA must not be treated as approval.
            changed = copy.deepcopy(p); changed['attention_intents'][0]['target_id'] = 'ledger'
            self.assertEqual(scene_review.attention_beside(picture, changed)['qa_status'], 'unreviewed')


class ReviewLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)
        self.picture = self.out / 'images-0000.png'
        Image.new('RGB', (640, 360), (90, 80, 70)).save(self.picture)
        self.job = {'id': 'review-life', 'output': str(self.out), 'request': {}, 'checkpoints': {}}
        self.scenes = [{'narration': 'He reads the message.', 'visual_prompt': 'He looks at the screen.'}]
        self.director = SimpleNamespace(name='image-director', version='1.2.0', has=lambda path: path != 'requests/attention-observe.md',
                                       manifest=lambda: {'name': 'image-director', 'version': '1.2.0'},
                                       request=lambda request, **values: json.dumps(dict(request=request, **values)))
        for obj, name, value in [(scene_review.skill_loader, 'for_job', lambda *a: self.director),
                                  (scene_review, 'SCENE_REVIEW_ROOT', self.out / 'copies')]:
            p = patch.object(obj, name, value); p.start(); self.addCleanup(p.stop)
        self.asked, self.draws = [], []
        self.answers = []

    def ask(self, prompt, check, attachments=None, isolated=False):
        self.asked.append(dict(json.loads(prompt), transport_isolated=isolated))
        answer = self.answers.pop(0) if self.answers else verdict()
        if isinstance(answer, Exception):
            raise answer
        return answer if 'pictures' in answer else {'pictures': [answer]}

    def run_review(self, expected=None):
        return scene_review.review_and_fix(SimpleNamespace(llm_json=self.ask), self.job, self.scenes,
                                           lambda *a: self.draws.append(a), lambda: None, lambda t: None,
                                           plan={0: expected or plan()})

    def test_uncertain_evidence_is_not_blindly_redrawn(self):
        self.answers = [verdict(None, basis='none', consistency='uncertain')]
        result = self.run_review()
        self.assertEqual(result['uncertain'], [1])
        self.assertFalse(result['qa_approved'])
        self.assertEqual(self.draws, [])
        self.assertEqual(len(self.asked), 1)

    def test_a_contradiction_gets_one_targeted_rereview_and_can_be_resolved(self):
        self.answers = [verdict(description_consistency='conflicting'), verdict()]
        result = self.run_review()
        self.assertTrue(result['qa_approved'])
        self.assertEqual(len(self.asked), 2)
        self.assertEqual(self.asked[1]['request'], 'requests/attention-recheck.md')
        saved = json.loads(self.picture.with_suffix('.review.json').read_text(encoding='utf8'))
        self.assertEqual(saved['consistency_rechecks'], 1)
        self.assertEqual(self.draws, [])

    def test_persistent_contradictions_do_not_trigger_an_infinite_loop(self):
        self.answers = [verdict(description_consistency='conflicting')] * 5
        result = self.run_review()
        self.assertEqual(result['uncertain'], [1])
        self.assertEqual(len(self.asked), 2)
        self.assertEqual(self.draws, [])

    def test_a_failed_recheck_cannot_approve_a_conflicting_review(self):
        self.answers = [verdict(description_consistency='conflicting'), RuntimeError('browser unavailable')]
        result = self.run_review()
        self.assertFalse(result['qa_approved'])
        self.assertEqual(result['uncertain'], [1])

    def test_the_same_image_and_contract_reuse_their_review(self):
        self.run_review(); self.run_review()
        self.assertEqual(len(self.asked), 1)

    def test_the_same_image_with_a_new_contract_requires_a_new_review(self):
        self.run_review()
        self.answers = [verdict('ledger')]
        result = self.run_review(plan(target='ledger'))
        self.assertEqual(len(self.asked), 2)
        self.assertTrue(result['qa_approved'])

    def test_a_new_skill_fingerprint_requires_a_new_review_of_the_same_bytes(self):
        self.run_review()
        self.director.manifest = lambda: {'name': 'image-director', 'version': '1.2.1'}
        self.run_review()
        self.assertEqual(len(self.asked), 2)

    def test_an_unavailable_rereview_cannot_leave_the_old_pass_available_to_motion(self):
        self.run_review()
        self.scenes[0]['narration'] = 'A different narrated event at this same workstation.'
        self.answers = [RuntimeError('browser unavailable')]
        self.run_review()
        self.assertEqual(scene_review.attention_beside(self.picture, plan())['qa_status'], 'unreviewed')

    def test_a_picture_changed_while_reviewing_never_receives_a_stale_pass(self):
        original = self.ask
        def ask(*a, **kw):
            answer = original(*a, **kw)
            Image.new('RGB', (640, 360), (10, 20, 30)).save(self.picture)
            return answer
        self.ask = ask
        result = self.run_review()
        self.assertFalse(result['qa_approved'])
        self.assertEqual(result['unchecked'], [1])
        self.assertFalse(self.picture.with_suffix('.review.json').exists())

    def test_a_pass_requires_a_blind_attention_confirmation(self):
        self.director.has = lambda path: True
        blind = verdict(); blind['observed_attention'][0]['certainty'] = 'clear'
        self.answers = [verdict(), blind]
        result = self.run_review()
        self.assertTrue(result['qa_approved'])
        self.assertEqual(len(self.asked), 2)
        self.assertEqual(self.asked[1]['request'], 'requests/attention-observe.md')
        self.assertTrue(self.asked[1]['transport_isolated'])
        items = json.loads(self.asked[1]['scenes'])
        for item in items:
            for forbidden in ('narration', 'meant_to_show', 'plan', 'attention_intents', 'original_review'):
                self.assertNotIn(forbidden, item)
        self.assertNotIn('mode', json.dumps(items))

    def test_a_missing_blind_confirmation_never_approves_the_original_pass(self):
        self.director.has = lambda path: True
        self.answers = [verdict(), dict(verdict(), observed_attention=[])]
        result = self.run_review()
        self.assertFalse(result['qa_approved'])
        self.assertEqual(result['uncertain'], [1])
        self.assertEqual(self.draws, [])

    def test_a_biased_pass_is_overruled_by_blind_observation(self):
        self.director.has = lambda path: True
        blind = verdict(None)
        blind['observed_attention'][0].update(certainty='clear', excluded_target_ids=['screen'])
        self.answers = [verdict(), blind]
        # Prevent generation in this test: it checks acceptance when the redraw budget is already exhausted.
        self.picture.with_suffix('.checkpoint.json').write_text(json.dumps({'review_redraws': 2}), encoding='utf8')
        result = self.run_review()
        self.assertFalse(result['qa_approved'])
        self.assertEqual(result['still_wrong'], [1])
        self.assertEqual(len(self.asked), 2)
        saved = json.loads(self.picture.with_suffix('.review.json').read_text(encoding='utf8'))
        self.assertTrue(saved['independent_attention_checked'])
        self.assertIn('monitor', saved['fixed_prompt'].lower())

    def test_duplicate_blind_rows_cannot_overwrite_a_rejection_in_either_order(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                self.picture.with_suffix('.review.json').unlink(missing_ok=True)
                self.director.has = lambda path: True
                good = verdict(); good['observed_attention'][0]['certainty'] = 'clear'
                bad = verdict(None); bad['observed_attention'][0].update(certainty='clear', excluded_target_ids=['screen'])
                duplicates = [bad, good] if not reverse else [good, bad]
                self.answers = [verdict(), {'pictures': duplicates}]
                result = self.run_review()
                self.assertFalse(result['qa_approved'])
                self.assertEqual(result['uncertain'], [1])

    def test_a_temporary_observer_outage_is_retried_on_resume_without_redrawing(self):
        self.director.has = lambda path: True
        self.answers = [verdict(), RuntimeError('temporary observer outage')]
        first = self.run_review()
        self.assertFalse(first['qa_approved'])
        blind = verdict(); blind['observed_attention'][0]['certainty'] = 'clear'
        self.answers = [verdict(), blind]
        resumed = self.run_review()
        self.assertTrue(resumed['qa_approved'])
        self.assertEqual(self.draws, [])


class VideoSourceQualityTests(unittest.TestCase):
    def test_attention_drift_cannot_be_waived_as_a_minor_technical_problem(self):
        answer = {'clips': [{'index': 0, 'severity': 'minor', 'attention_status': 'drift',
                             'attention_evidence': 'The man turns toward the camera after initially watching his partner.',
                             'problems': ['Wrong attention during dialogue.'], 'retake_prompt': ''}]}
        row = video_review._rows(answer, {0}, require_attention=True)[0]
        self.assertEqual(row['severity'], 'severe')
        self.assertFalse(row['ok'])

    def test_source_attention_mismatch_is_not_approved_or_blindly_retried_as_motion(self):
        answer = {'clips': [{'index': 0, 'severity': 'minor', 'attention_status': 'source_mismatch',
                             'attention_evidence': 'The gaze misses the partner from the first sampled frame onward.',
                             'problems': ['This is already present in the source.'], 'retake_prompt': ''}]}
        row = video_review._rows(answer, {0}, require_attention=True)[0]
        self.assertEqual(row['attention_status'], 'source_mismatch')
        self.assertNotEqual(row['severity'], 'severe')
        self.assertTrue(row['needs_source_review'])

    def test_missing_video_attention_evidence_does_not_count_as_preserved(self):
        row = video_review._rows({'clips': [{'index': 0, 'severity': 'none', 'problems': [], 'retake_prompt': ''}]},
                                 {0}, require_attention=True)[0]
        self.assertEqual(row['attention_status'], 'uncertain')

    def test_a_technically_good_clip_cannot_approve_a_failed_source_picture(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp); pic = out / 'images-0000.png'; p = plan()
            Image.new('RGB', (640, 360), (40, 50, 60)).save(pic)
            (out / sequence_plan.PLAN_FILE).write_text(json.dumps({'plan': [p]}), encoding='utf8')
            source = dict(verdict('camera'), policy=scene_review.POLICY, sha256=digest(pic), review_schema=attention.SCHEMA,
                          attention_contract_key=attention.contract_key(p), qa_status='fail', attention_status='fail')
            pic.with_suffix('.review.json').write_text(json.dumps(source), encoding='utf8')
            folder = out / 'motion'; folder.mkdir(); clip = folder / 'scene.mp4'; clip.write_bytes(b'fixture only')
            scenes = [{'path': str(pic), 'duration': 4, 'motion_clip': str(clip), 'motion_seconds': 4}]
            asked = []
            def ask(prompt, check, attachments=None):
                asked.append(json.loads(prompt))
                return {'clips': [{'index': 0, 'severity': 'none', 'problems': [], 'retake_prompt': ''}]}
            def sheet(path, seconds, flags, target, check, ffmpeg):
                Image.new('RGB', (128, 72), (80, 90, 100)).save(target)
                return [0, 1, 2, 3]
            director = SimpleNamespace(has=lambda path: True, manifest=lambda: {'version': '1.2.0'},
                                       request=lambda request, **values: json.dumps(values))
            context = scene_review.review_context(director, p, 'text', 'picture')
            pic.with_suffix('.review-input.json').write_text(json.dumps(context), encoding='utf8')
            source['review_key'] = context['review_key']
            pic.with_suffix('.review.json').write_text(json.dumps(source), encoding='utf8')
            job = {'id': 'source-qa', 'output': str(out), 'request': {}, 'checkpoints': {}}
            with patch.object(video_review, 'flags', return_value=[]), patch.object(video_review, 'contact_sheet', side_effect=sheet), \
                    patch('videostudio.skill_loader.for_job', return_value=director):
                video_review.review(SimpleNamespace(llm_json=ask), job, scenes, [('text', 'picture')], lambda: None, lambda t: None)
                saved = json.loads(video_review.verdict_file(clip).read_text(encoding='utf8'))
                self.assertEqual(saved['severity'], 'none')
                self.assertEqual(saved['source_qa_status'], 'fail')
                self.assertFalse(saved['qa_approved'])
                items = json.loads(asked[0]['clips'])
                self.assertEqual(items[0]['source_attention']['qa_status'], 'fail')
                # Successful source rereview under new narration, with the same observations, also invalidates QA.
                context = scene_review.review_context(director, p, 'new narration', 'picture')
                pic.with_suffix('.review-input.json').write_text(json.dumps(context), encoding='utf8')
                source['review_key'] = context['review_key']
                pic.with_suffix('.review.json').write_text(json.dumps(source), encoding='utf8')
                video_review.review(SimpleNamespace(llm_json=ask), job, scenes, [('new narration', 'picture')], lambda: None, lambda t: None)
                self.assertEqual(len(asked), 2)
                # A new source contract must invalidate the clip's cached semantic QA even when video bytes match.
                changed = copy.deepcopy(p); changed['attention_intents'][0]['target_id'] = 'ledger'
                (out / sequence_plan.PLAN_FILE).write_text(json.dumps({'plan': [changed]}), encoding='utf8')
                video_review.review(SimpleNamespace(llm_json=ask), job, scenes, [('text', 'picture')], lambda: None, lambda t: None)
                self.assertEqual(len(asked), 3)


if __name__ == '__main__':
    unittest.main()
