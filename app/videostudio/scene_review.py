"""ChatGPT looks at every drawn scene picture before the video uses it.

Without this step the pipeline is blind: ChatGPT writes a picture text, ComfyUI draws it and nobody checks that the
picture shows the moment (a woman waiting at a red light ended up standing in the road between two empty scooters).
Here ChatGPT sees up to four pictures at a time, each with the narration and the moment it should show. A wrong
picture gets a corrected scene text and is drawn again, at most MAX_REDRAWS times. What ChatGPT says the final
picture really shows is kept beside it (images-XXXX.review.json), so the motion prompts describe the real picture
instead of the text it was drawn from.

It never stops a video: no ChatGPT browser, an unreadable answer or a picture still wrong after the redraws only
leave a log line, and the video goes on with the picture it has.
"""
import json
from pathlib import Path

from PIL import Image

from . import skill_loader
from . import attention
from .cdp_images import SCENE_REVIEW_ROOT
from .core import Cancelled, digest
from .sequence_plan import _plain    # plan tokens (medium_close) never reach the picture text

POLICY = 'scene-review-v1'
BATCH = 4            # ChatGPT takes at most four pictures per message
MAX_REDRAWS = 2

# What ChatGPT is asked: skills/image-director/requests/picture-review.md (skill_loader.py); each video uses its own copy.
REQUEST = skill_loader.repo('image-director').text('requests/picture-review.md')


def review_file(output, index):
    return Path(output) / f'images-{index:04}.review.json'


def load(output, index, picture_sha, review_key=None):
    """The review of exactly this picture (same bytes), or None."""
    try:
        saved = json.loads(review_file(output, index).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return saved if (isinstance(saved, dict) and saved.get('policy') == POLICY and saved.get('sha256') == picture_sha
                     and (review_key is None or saved.get('review_key') == review_key)) else None


def shows(output, index, path):
    """What ChatGPT saw in this picture, '' when it has not looked at these exact bytes."""
    try:
        saved = load(output, index, digest(path))
    except OSError:
        return ''
    return str((saved or {}).get('shows') or '')


def shows_beside(path):
    """What ChatGPT saw in this picture, read from the review kept beside it (a corrected copy of a video points at its
    parent's pictures), '' when it has not looked at these exact bytes."""
    path = Path(path)
    try:
        saved = json.loads(path.with_suffix('.review.json').read_text(encoding='utf-8'))
        sha = digest(path)
    except (OSError, ValueError):
        return ''
    ok = isinstance(saved, dict) and saved.get('policy') == POLICY and saved.get('sha256') == sha
    return str(saved.get('shows') or '') if ok else ''


def review_context(director, plan, narration, visual_prompt):
    """Publish approval inputs before asking, so an unavailable recheck cannot revive an older pass."""
    values = {'skill': director.manifest(), 'plan': plan, 'narration': ' '.join(str(narration or '').split()),
              'moment': moment(visual_prompt)}
    if attention.enabled(director):
        base, _extra = _split(visual_prompt)
        values['appearance'] = ' | '.join(base[1:-1]) if len(base) >= 3 else ''
    return dict(values, review_key=attention.fingerprint([attention.SCHEMA, values]))


def attention_beside(path, plan, narration=None):
    """QA facts for this exact picture AND attention contract; motion never mistakes an old review for approval."""
    path = Path(path)
    missing = {'schema': attention.SCHEMA, 'qa_status': 'unreviewed', 'attention_status': 'uncertain',
               'observed_attention': [], 'problems': ['No matching attention review for this picture and plan.']}
    try:
        saved = json.loads(path.with_suffix('.review.json').read_text(encoding='utf8'))
        inputs = json.loads(path.with_suffix('.review-input.json').read_text(encoding='utf8'))
        try:
            drawn = json.loads(path.with_suffix('.checkpoint.json').read_text(encoding='utf8')).get('prompt')
        except (OSError, ValueError, TypeError, AttributeError):
            drawn = None
        director = skill_loader.for_job({'output': str(path.parent)}, 'image-director')
        expected = drawn if isinstance(drawn, str) else (
            'Review style | ' + inputs['appearance'] + ' | ' + inputs['moment'] if inputs.get('appearance') else inputs['moment'])
        current = review_context(director, plan, inputs['narration'] if narration is None else narration, expected)
        if (saved.get('policy') != POLICY or saved.get('sha256') != digest(path) or
                saved.get('review_schema') != attention.SCHEMA or
                saved.get('attention_contract_key') != attention.contract_key(plan) or
                inputs.get('review_key') != current['review_key'] or saved.get('review_key') != current['review_key']):
            return missing
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return missing
    return {'schema': attention.SCHEMA, 'review_key': saved['review_key'],
            **{k: saved[k] for k in ('qa_status', 'attention_status', 'observed_attention', 'problems') if k in saved}}


def _split(visual_prompt):
    parts = [s.strip() for s in str(visual_prompt or '').split(' | ') if s.strip()]
    cut = next((k for k, s in enumerate(parts) if s.startswith('Scene intent:')), len(parts))
    return parts[:cut], parts[cut:]


def moment(visual_prompt):
    """The scene part of a "style | looks | scene" picture text: the moment the picture should show."""
    base, _extra = _split(visual_prompt)
    return ' '.join(base[-1].split()) if base else ''


def with_scene(visual_prompt, scene_text):
    """Same style and looks, a corrected moment: swap the scene part of a "style | looks | scene" picture text."""
    base, extra = _split(visual_prompt)
    base = base[:-1] + [scene_text] if len(base) >= 2 else [scene_text]
    return ' | '.join(base + extra)


def _write(path, value):
    part = path.with_suffix('.part.json')
    part.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding='utf-8')
    part.replace(path)


def _copies(job_id, batch):
    """Small JPEG copies inside the folder the ChatGPT browser may attach from."""
    folder = SCENE_REVIEW_ROOT / str(job_id)
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for index, path in batch:
        target = folder / f'scene-{index:04}.jpg'
        with Image.open(path) as picture:
            small = picture.convert('RGB')
            small.thumbnail((1280, 1280))
            small.save(target, quality=90)
        files.append(target)
    return files


def _rows(answer, wanted, plan=None, require_attention=False):
    rows = answer.get('pictures') if isinstance(answer, dict) else None
    out = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or type(row.get('index')) is not int or row['index'] not in wanted:
            continue
        ok, seen = row.get('ok'), row.get('shows')
        if type(ok) is not bool or not isinstance(seen, str) or not seen.strip():
            continue
        problems = row.get('problems') if isinstance(row.get('problems'), list) else []
        fixed = row.get('fixed_prompt') if isinstance(row.get('fixed_prompt'), str) else ''
        out[row['index']] = {'ok': ok, 'shows': ' '.join(seen.split())[:900],
                             'problems': [' '.join(str(p).split())[:300] for p in problems if str(p).strip()][:6],
                             'fixed_prompt': '' if ok else _plain(' '.join(fixed.split()))[:1200]}
        if require_attention:
            measured = attention.assess((plan or {}).get(row['index']), row)
            physical = row.get('non_attention_ok')
            status = 'fail' if physical is False else measured['status']
            needs_recheck = measured['needs_recheck'] or (ok and measured['status'] == 'fail')
            if type(physical) is not bool:
                status, needs_recheck = 'uncertain', True
                measured['problems'].append('The non-attention image judgment is missing or invalid.')
            elif status == 'pass' and (not ok or out[row['index']]['problems']):
                status, needs_recheck = 'uncertain', True
                measured['problems'].append('The overall judgment conflicts with otherwise passing structured judgments.')
            out[row['index']].update(
                ok=status == 'pass', qa_status=status, attention_status=measured['status'],
                non_attention_ok=physical,
                observed_attention=measured['observed_attention'], description_consistency=measured['description_consistency'],
                needs_recheck=needs_recheck,
                problems=list(dict.fromkeys(out[row['index']]['problems'] + measured['problems']))[:12],
                fixed_prompt='' if status != 'fail' else _plain(' '.join(fixed.split()))[:1200])
    return out


def observation_items(items, plan, job):
    """Identity/prop inventories only: no intended action, gaze, staging, narration or prior verdict."""
    bible = {c['character_id']: c for c in (job.get('checkpoints', {}).get('plan') or {}).get('characters', [])
             if isinstance(c, dict) and isinstance(c.get('character_id'), str)}
    neutral = []
    for item in items:
        row = (plan or {}).get(item['index']) or {}
        targets = [{k: t[k] for k in ('id', 'type', 'description')} for t in row.get('attention_targets', [])]
        people = {t['id']: t['description'] for t in targets if t['type'] == 'person'}
        actors = []
        for intent in row.get('attention_intents', []):
            who = intent['character_id']; known = bible.get(who) or {}
            actors.append({'character_id': who, 'name': known.get('name') or people.get(who) or 'the visible person',
                           'appearance': str(known.get('description') or '')[:500]})
        neutral.append({'picture': item['picture'], 'index': item['index'], 'actors': actors, 'targets': targets})
    return neutral


def _attention_repair(plan):
    """Positive staging from the already approved plan when a biased first PASS supplied no corrected prompt."""
    catalog = {t['id']: t for t in plan.get('attention_targets', [])}
    pieces = [_plain(f"{plan.get('shot_size', 'medium')} shot, {plan.get('camera_angle', 'eye_level')}."),
              str(plan.get('blocking') or '')[:360]]
    for intent in plan.get('attention_intents', []):
        target = intent['allowed_target_ids'][0] if intent['mode'] in ('contextual', 'intentional_away') else intent['target_id']
        detail = catalog.get(target) or {}
        actor = (catalog.get(intent['character_id']) or {}).get('description') or 'The person'
        orientation = 'head and visible eyes' if intent['mode'] == 'direct_gaze' else 'shoulders and head'
        pieces.append(f"{actor[:90]} turns their {orientation} toward {str(detail.get('description') or target)[:120]} "
                      f"at {str(detail.get('position') or 'the planned position')[:80]}.")
    pieces.append(str(plan.get('light') or '')[:100])
    return ' '.join(pieces)[:1200]


def confirm_attention(original, observed, plan):
    """Compare a blind observation with intent. Never feed intent back into the independent observation."""
    independent = dict(observed or {})
    raw_rows = independent.get('observed_attention')
    independent['observed_attention'] = [dict(row, consistency='aligned' if row.get('certainty') == 'clear' else 'uncertain')
                                         for row in raw_rows if isinstance(row, dict)] if isinstance(raw_rows, list) else []
    judged = attention.assess(plan, independent)
    if not isinstance(independent.get('shows'), str) or not independent['shows'].strip():
        judged.update(status='uncertain', problems=['The independent picture observation is missing.'])
    status = judged['status']
    return dict(original, ok=status == 'pass', qa_status=status, attention_status=status,
                initial_attention_review={k: original.get(k) for k in ('shows', 'observed_attention', 'qa_status')},
                independent_attention_checked=True, description_consistency=judged.get('description_consistency'),
                shows=independent.get('shows') or original['shows'], observed_attention=judged['observed_attention'],
                needs_recheck=False, problems=judged['problems'],
                fixed_prompt=_attention_repair(plan or {}) if status == 'fail' else '')


def _observation_rows(answer, wanted):
    """Duplicate indices are ambiguous, never last-write-wins acceptance."""
    rows = answer.get('pictures') if isinstance(answer, dict) else None
    out = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or type(row.get('index')) is not int or row['index'] not in wanted:
            continue
        index = row['index']
        out[index] = None if index in out else row
    return out


def review_and_fix(pipeline, job, scenes, redraw, check, log, plan=None):
    """Check every picture images-XXXX.png of `job` and redraw the wrong ones.

    scenes: the image stage's scene items, in order (narration, visual_prompt).
    redraw(index, scene_text, attempt): draws picture `index` again from the corrected scene text ('' = same text,
    new seed) and records `attempt` as review_redraws in its checkpoint.
    plan: {index: picture-plan row} when the video planned its pictures (sequence_plan.py); each picture is then
    judged against its plan too. Without a plan the request stays exactly as before.
    Returns a short summary dict; never raises except Cancelled."""
    output = Path(job['output'])
    paths = [output / f'images-{i:04}.png' for i in range(len(scenes))]
    request = job.get('request') or {}
    title = str((job.get('checkpoints', {}).get('script') or {}).get('title') or request.get('project') or '')[:200]
    kind = {'news': 'news / true-crime', 'research': 'research documentary', 'case': 'true-crime case'}.get(request.get('content_style'), 'documentary')
    asked = set()                      # picture hashes already shown to ChatGPT in this run
    director = skill_loader.for_job(job, 'image-director')
    require_attention = attention.enabled(director)
    contexts = {i: review_context(director, plan.get(i) if plan else None, scene.get('narration'), scene.get('visual_prompt'))
                for i, scene in enumerate(scenes)} if require_attention else {}
    review_keys = {i: value['review_key'] for i, value in contexts.items()}
    for i, value in contexts.items():
        _write(paths[i].with_suffix('.review-input.json'), value)

    def reviewed(index, sha):
        return load(output, index, sha, review_keys.get(index))

    def redraws(index):
        try:
            saved = json.loads(paths[index].with_suffix('.checkpoint.json').read_text(encoding='utf-8'))
            return int(saved.get('review_redraws') or 0)
        except (OSError, ValueError, TypeError):
            return 0

    for _round in range(MAX_REDRAWS + 1):
        check()
        todo = []
        for index, path in enumerate(paths):
            sha = digest(path)
            identity = (index, sha, review_keys[index]) if require_attention else sha
            cached = reviewed(index, sha)
            if (cached is None or require_attention and cached.get('review_availability') == 'unavailable') and identity not in asked:
                todo.append(index)
        for start in range(0, len(todo), BATCH):
            check()
            batch = todo[start:start + BATCH]
            names = ', '.join(str(i + 1) for i in batch)
            log(f'ChatGPT đang xem ảnh cảnh {names}…')
            items = [{'picture': n + 1, 'index': i, 'narration': ' '.join(str(scenes[i].get('narration') or '').split())[:800],
                      'meant_to_show': moment(scenes[i].get('visual_prompt'))[:1200],
                      **({'appearance': contexts[i]['appearance']} if require_attention else {}),
                      **({'plan': {k: v for k, v in plan[i].items() if k not in ('index', 'reason', 'exception_reason')}}
                         if plan and i in plan else {})}
                     for n, i in enumerate(batch)]
            shas = {i: digest(paths[i]) for i in batch}
            files = []
            rows = {}
            try:
                files = _copies(job['id'], [(i, paths[i]) for i in batch])
                answer = pipeline.llm_json(director.request('requests/picture-review.md', kind=kind, title=title, count=len(batch), scenes=json.dumps(items, ensure_ascii=False)),
                                           check, attachments=[str(f) for f in files])
                rows = _rows(answer, set(batch), plan, require_attention)
                # One focused recheck of contradictions/missing evidence, using the very same picture bytes.
                recheck = [i for i, row in rows.items() if row.get('needs_recheck')]
                if recheck and director.has('requests/attention-recheck.md'):
                    try:
                        corrected = pipeline.llm_json(director.request(
                            'requests/attention-recheck.md', kind=kind, title=title, count=len(batch),
                            scenes=json.dumps(items, ensure_ascii=False),
                            original_reviews=json.dumps([dict(index=i, **rows[i]) for i in recheck], ensure_ascii=False)),
                            check, attachments=[str(f) for f in files])
                        checked = _rows(corrected, set(recheck), plan, True)
                        for i in recheck:
                            if i in checked:
                                rows[i] = dict(checked[i], consistency_rechecks=1)
                            else:
                                rows[i]['consistency_rechecks'] = 1
                    except Cancelled:
                        raise
                    except Exception as error:
                        log(f'Chưa rà soát lại được hướng nhìn ({type(error).__name__}); giữ trạng thái chưa đạt, không tự duyệt.')
                        for i in recheck:
                            rows[i]['review_availability'] = 'unavailable'
                candidates = [i for i, row in rows.items() if row.get('qa_status') == 'pass'
                              and ((plan or {}).get(i) or {}).get('people_count', 0)]
                if require_attention and candidates and director.has('requests/attention-observe.md'):
                    neutral_items = observation_items([item for item in items if item['index'] in candidates], plan, job)
                    try:
                        log('Quan sát độc lập hướng nhìn trước khi duyệt cảnh ' + ', '.join(str(i + 1) for i in candidates) + '…')
                        seen = pipeline.llm_json(director.request('requests/attention-observe.md', count=len(batch),
                                                                  scenes=json.dumps(neutral_items, ensure_ascii=False)),
                                                 check, attachments=[str(f) for f in files], isolated=True)
                        observations = _observation_rows(seen, set(candidates))
                        for i in candidates:
                            rows[i] = confirm_attention(rows[i], observations.get(i), (plan or {}).get(i))
                    except Cancelled:
                        raise
                    except Exception as error:
                        log(f'Chưa quan sát độc lập được ({type(error).__name__}); các cảnh này chưa được coi là đạt.')
                        for i in candidates:
                            rows[i].update(ok=False, qa_status='uncertain', attention_status='uncertain',
                                           problems=['Independent attention observation unavailable.'], fixed_prompt='',
                                           review_availability='unavailable', independent_attention_checked=False)
            except Cancelled:
                raise
            except Exception as error:
                log(f'ChatGPT chưa xem được ảnh ({type(error).__name__}: {str(error)[:160]}); video dùng ảnh hiện có, không duyệt tiếp.')
                return {'status': 'unavailable', **({'review_schema': attention.SCHEMA, 'qa_approved': False} if require_attention else {})}
            finally:
                for f in files:
                    f.unlink(missing_ok=True)
                try:
                    (SCENE_REVIEW_ROOT / str(job['id'])).rmdir()
                except OSError:
                    pass
            asked.update((i, sha, review_keys[i]) if require_attention else sha for i, sha in shas.items())
            for i in batch:
                row = rows.get(i)
                if row is None:
                    log(f'Cảnh {i + 1}: ChatGPT không trả lời đúng mẫu; giữ ảnh hiện có.')
                    continue
                if digest(paths[i]) != shas[i]:
                    log(f'Cảnh {i + 1}: ảnh đã đổi trong lúc duyệt; không gắn kết quả cũ vào ảnh mới.')
                    continue
                binding = {'review_schema': attention.SCHEMA, 'review_key': review_keys[i],
                           'attention_contract_key': attention.contract_key((plan or {}).get(i))} if require_attention else {}
                _write(review_file(output, i), {'policy': POLICY, 'sha256': shas[i], 'redraws': redraws(i), **binding, **row})
                if not row['ok']:
                    log(f'Cảnh {i + 1} chưa đúng: ' + ('; '.join(row['problems']) or 'không khớp lời đọc')[:300])
        wrong = []
        for index, path in enumerate(paths):
            saved = reviewed(index, digest(path))
            if (saved and saved['ok'] is False and redraws(index) < MAX_REDRAWS
                    and (not require_attention or saved.get('qa_status') == 'fail')):
                wrong.append((index, saved))
        if not wrong:
            break
        for index, saved in wrong:
            check()
            attempt = redraws(index) + 1
            log(f'Vẽ lại cảnh {index + 1} theo góp ý của ChatGPT (lần {attempt}/{MAX_REDRAWS})…')
            try:
                redraw(index, saved.get('fixed_prompt') or '', attempt)
            except Cancelled:
                raise
            except Exception as error:
                log(f'Không vẽ lại được cảnh {index + 1} ({type(error).__name__}: {str(error)[:160]}); giữ ảnh hiện có.')
    summary = {'status': 'checked', 'ok': 0, 'redrawn_ok': 0, 'still_wrong': [], 'unchecked': []}
    if require_attention:
        summary.update(review_schema=attention.SCHEMA, uncertain=[])
    for index, path in enumerate(paths):
        saved = reviewed(index, digest(path))
        if saved is None:
            summary['unchecked'].append(index + 1)
        elif require_attention and saved.get('qa_status') == 'uncertain':
            summary['uncertain'].append(index + 1)
        elif not saved['ok']:
            summary['still_wrong'].append(index + 1)
        elif saved.get('redraws'):
            summary['redrawn_ok'] += 1
        else:
            summary['ok'] += 1
    line = f"ChatGPT đã duyệt ảnh: {summary['ok']} cảnh đạt ngay, {summary['redrawn_ok']} cảnh đạt sau khi vẽ lại"
    if summary['still_wrong']:
        line += ', vẫn chưa ổn sau ' + str(MAX_REDRAWS) + ' lần vẽ lại: cảnh ' + ', '.join(map(str, summary['still_wrong']))
    if summary['unchecked']:
        line += ', chưa duyệt được: cảnh ' + ', '.join(map(str, summary['unchecked']))
    if require_attention:
        summary['qa_approved'] = not (summary['still_wrong'] or summary['unchecked'] or summary['uncertain'])
        if summary['uncertain']:
            line += ', chưa đủ bằng chứng về hướng nhìn: cảnh ' + ', '.join(map(str, summary['uncertain']))
    log(line + '.')
    return summary
