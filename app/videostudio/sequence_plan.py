"""Directing the whole sequence (director skills 1.1.0): the picture plan and the motion plan of a video.

Why (owner, ChatGPT and Claude, 2026-12-08): every scene used to be written on its own, so ChatGPT picked the safe
default each time (Satoshi: 30 of 51 clips pushed in, 2 of 51 pictures were wide). Now ChatGPT first plans the whole
video with a fixed vocabulary, code checks the plan for repetition, and only then are pictures and motion written,
scene by scene but from the plan.

The rules are targets, not quotas: a row that breaks one is kept when it gives an exception_reason (a reason in the
story, at least EXCEPTION_MIN characters); flagged rows go back to ChatGPT once and whatever comes back is kept.
Exceptions and rows still breaking a rule are counted in the log.

Only videos whose skills are 1.1.0 or later do this (their image-director has requests/visual-plan.md, their
motion-director requests/motion-plan.md); older videos keep the one-message flow they were made with.
Nothing here ever stops a video: when planning fails, the pictures keep the script writer's texts and the motion
prompts are written without a plan, and the log says so. That choice is saved, so a resumed video never redraws
pictures because ChatGPT answered later.

Ideas on shot functions, one camera move with a reason, and a clear final frame are adapted from
smixs/visual-skills by Serge Shima (CC BY 4.0); see skills/shared/NOTICE.md.
"""
import hashlib
import io
import json
import re
from collections import Counter
from pathlib import Path

from . import skill_loader
from .core import Cancelled, digest

FUNCTIONS = ('establish', 'context', 'action', 'reaction', 'detail', 'reveal', 'pressure', 'explain', 'aftermath', 'transition')
SHOT_SIZES = ('extreme_wide', 'wide', 'full', 'medium', 'medium_close', 'close', 'extreme_close', 'insert')
CAMERA_ANGLES = ('eye_level', 'low', 'high', 'overhead', 'over_the_shoulder', 'profile', 'pov')
# Only moves seen to work on MiniMax H3; pull-outs and orbits make it invent what lies outside the picture.
CAMERA_MOVES = ('static', 'push_in', 'slow_pan', 'slow_tilt', 'gentle_tracking', 'handheld')
SUBJECT_MOTIONS = ('person', 'object', 'environment')

ESTABLISHING = ('extreme_wide', 'wide', 'full')
RUN = 3              # the same value in 3 consecutive scenes is flagged
SHARE = 0.35         # one value in more than 35% of the scenes is flagged
MIN_SCENES_FOR_SHARE = 8
EXCEPTION_MIN = 20   # a shorter exception_reason ("variety", "intentional") counts as none
BLOCKING_MIN = 20    # a scene with people needs real body positions

PART = 30            # scenes per planning message
PROMPT_BATCH = 9     # scenes per picture-prompt message
CLIP_BATCH = 4       # pictures per motion-prompt message (ChatGPT takes at most four)
SCENE_TEXT_MAX = 900
PLAN_FILE = 'visual-sequence-plan.json'
MOTION_FILE = 'motion-sequence-plan.json'
POLICY = 'sequence-plan-v1'

# Plan tokens that must never reach Qwen Image or H3 as words with underscores.
_WORDS = {'extreme_wide': 'extreme wide', 'medium_close': 'medium close-up', 'extreme_close': 'extreme close-up',
          'eye_level': 'eye level', 'over_the_shoulder': 'over-the-shoulder', 'push_in': 'push-in', 'slow_pan': 'slow pan',
          'slow_tilt': 'slow tilt', 'gentle_tracking': 'gentle tracking'}


class PlanFailed(Exception):
    pass


def kind_and_title(job):
    request = job.get('request') or {}
    title = str((job.get('checkpoints', {}).get('script') or {}).get('title') or request.get('project') or '')[:200]
    kind = {'news': 'news / true-crime', 'research': 'research documentary', 'case': 'true-crime case'}.get(request.get('content_style'), 'documentary')
    return kind, title


def _text(value, limit):
    return ' '.join(str(value or '').split())[:limit]


def _plain(text):
    return re.sub(r'\b(' + '|'.join(_WORDS) + r')\b', lambda m: _WORDS[m.group(1)], text)


def _sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _passing(error):
    """A browser hiccup or a sent request whose answer is still to be read back: the step is retried and the plan is
    made then. Only a real failure (bad answers, refusals) is saved as a fallback, which is kept for good."""
    return type(error).__name__ in ('TransientBrowserError', 'UncertainDeliveryError')


def _exception(row):
    reason = _text(row.get('exception_reason'), 300)
    return reason if len(reason) >= EXCEPTION_MIN else ''


# ---------------------------------------------------------------- rules

def _runs(rows, field, rule):
    """Rows that complete a run of RUN equal values (the third, fourth... of the run)."""
    flagged = []
    for k in range(RUN - 1, len(rows)):
        if len({rows[k - n][field] for n in range(RUN)}) == 1:
            flagged.append((rows[k]['index'], f'{rule}: {field} "{rows[k][field]}" in {RUN} scenes in a row'))
    return flagged


def _shares(rows, field, rule):
    if len(rows) < MIN_SCENES_FOR_SHARE:
        return []
    flagged = []
    for value, count in Counter(row[field] for row in rows).items():
        if count > SHARE * len(rows):
            excess = count - int(SHARE * len(rows))
            # The latest rows beyond the share are the ones asked to change (rows without an exception first).
            candidates = [row for row in reversed(rows) if row[field] == value and not row.get('exception_reason')]
            flagged += [(row['index'], f'{rule}: {field} "{value}" in {count} of {len(rows)} scenes (target at most {SHARE:.0%})')
                        for row in candidates[:excess]]
    return flagged


def _unexcused(rows, flagged):
    excused = {row['index'] for row in rows if row.get('exception_reason')}
    seen, out = set(), []
    for index, rule in flagged:
        if index not in excused and (index, rule) not in seen:
            seen.add((index, rule))
            out.append((index, rule))
    return out


def clean_visual(raw, wanted, characters=(), require_attention=False):
    """(valid picture-plan rows by index, {index: why a row was refused})."""
    rows, refused = {}, {}
    known = set(characters)
    for row in raw if isinstance(raw, list) else []:
        if not isinstance(row, dict) or type(row.get('index')) is not int or row['index'] not in wanted:
            continue
        index = row['index']
        if row.get('function') not in FUNCTIONS or row.get('shot_size') not in SHOT_SIZES or row.get('camera_angle') not in CAMERA_ANGLES:
            refused[index] = 'function, shot_size or camera_angle is not one of the allowed values'
            continue
        count = row.get('people_count')
        if type(count) is not int or not 0 <= count <= 200:
            refused[index] = 'people_count must be a whole number'
            continue
        listed = row.get('characters') if isinstance(row.get('characters'), list) else []
        ids = list(dict.fromkeys(c for c in listed if isinstance(c, str) and (not known or c in known)))[:12]
        blocking = _text(row.get('blocking'), 400)
        if count and len(blocking) < BLOCKING_MIN:
            refused[index] = 'people are visible, so blocking must give their body positions, hands and places'
            continue
        if count < len(ids):
            refused[index] = 'people_count is smaller than the number of listed characters'
            continue
        location = _text(row.get('location'), 80).lower()
        if not location:
            refused[index] = 'location is empty'
            continue
        extra = {}
        if require_attention or 'attention_intents' in row or 'attention_targets' in row:
            from .attention import clean_plan
            try:
                extra = clean_plan(dict(row, characters=ids), characters)
            except ValueError as error:
                refused[index] = str(error)
                continue
        rows[index] = {'index': index, 'function': row['function'], 'location': location, 'shot_size': row['shot_size'],
                       'camera_angle': row['camera_angle'], 'people_count': count, 'characters': ids, 'blocking': blocking,
                       **{key: _text(row.get(key), 400) for key in ('gaze', 'key_object', 'light', 'reason')},
                       'exception_reason': _exception(row), **extra}
    return rows, refused


def check_visual(rows):
    """(index, rule) for every row of an ordered picture plan that breaks V1-V3 without an exception_reason.
    V3: the first scene at a new place opens extreme wide, wide or full; function "establish" does not waive it."""
    flagged = _runs(rows, 'shot_size', 'V1') + _shares(rows, 'shot_size', 'V2')
    for k, row in enumerate(rows):
        new_place = k == 0 or row['location'] != rows[k - 1]['location']
        if new_place and row['shot_size'] not in ESTABLISHING:
            flagged.append((row['index'], f'V3: first scene at "{row["location"]}" is {row["shot_size"]}; a new place opens extreme_wide, wide or full'))
    return _unexcused(rows, flagged)


def clean_motion(raw, wanted):
    rows, refused = {}, {}
    for row in raw if isinstance(raw, list) else []:
        if not isinstance(row, dict) or type(row.get('index')) is not int or row['index'] not in wanted:
            continue
        index = row['index']
        if row.get('camera_move') not in CAMERA_MOVES or row.get('subject_motion') not in SUBJECT_MOTIONS:
            refused[index] = 'camera_move or subject_motion is not one of the allowed values'
            continue
        action = _text(row.get('action'), 300)
        if len(action) < 12:
            refused[index] = 'action must be one physical action of 12-300 characters'
            continue
        rows[index] = {'index': index, 'camera_move': row['camera_move'], 'move_reason': _text(row.get('move_reason'), 300),
                       'subject_motion': row['subject_motion'], 'action': action, 'end_frame': _text(row.get('end_frame'), 300),
                       'exception_reason': _exception(row)}
    return rows, refused


def check_motion(rows):
    """(index, rule) for every row of an ordered motion plan that breaks M1-M2 without an exception_reason."""
    return _unexcused(rows, _runs(rows, 'camera_move', 'M1') + _shares(rows, 'camera_move', 'M2'))


def summary(rows, field):
    return ', '.join(f'{value} {count}' for value, count in Counter(row[field] for row in rows).most_common())


# ---------------------------------------------------------------- planning (shared by pictures and motion)

def _plan(ask, items, clean, rules, compact, check, log):
    """Plan `items` (each with 'index') in parts of PART, then send the rows that are missing, refused or break a rule
    back once. ask(part, earlier_plan, corrections, scenes) -> ChatGPT's answer. Returns (rows in order, flags left).
    Raises PlanFailed when a scene still has no valid row."""
    rows, refused = {}, {}
    parts = [items[k:k + PART] for k in range(0, len(items), PART)]
    for number, part in enumerate(parts, 1):
        check()
        earlier = [compact(rows[i]) for i in sorted(rows)]
        answer = ask(f'{number} of {len(parts)} (scenes {part[0]["index"]}-{part[-1]["index"]})', earlier, [], part)
        got, bad = clean(answer.get('scenes') if isinstance(answer, dict) else None, {it['index'] for it in part})
        rows.update(got)
        refused.update({i: why for i, why in bad.items() if i not in got})
    by_index = {it['index']: it for it in items}
    ordered = [rows[it['index']] for it in items if it['index'] in rows]
    problems = {}
    for it in items:
        if it['index'] not in rows:
            problems.setdefault(it['index'], []).append(refused.get(it['index'], 'row missing'))
    for index, rule in rules(ordered):
        problems.setdefault(index, []).append(rule)
    if problems:
        flagged = sorted(problems)
        log(f'Kế hoạch: gửi lại {len(flagged)} cảnh cần sửa cho ChatGPT (một lần).')
        for start in range(0, len(flagged), PART):
            check()
            chunk = flagged[start:start + PART]
            corrections = [{'index': i, 'problems': problems[i]} for i in chunk]
            earlier = [compact(rows[i]) for i in sorted(rows)]
            answer = ask('corrections', earlier, corrections, [by_index[i] for i in chunk])
            got, _bad = clean(answer.get('scenes') if isinstance(answer, dict) else None, set(chunk))
            rows.update(got)
    missing = [it['index'] for it in items if it['index'] not in rows]
    if missing:
        raise PlanFailed(f'no valid plan row for scene {", ".join(str(i + 1) for i in missing[:8])}')
    ordered = [rows[it['index']] for it in items]
    return ordered, rules(ordered)


def _write(path, value):
    path = Path(path)
    part = path.with_suffix('.part.json')
    part.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding='utf-8')
    part.replace(path)


def _read(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _report(rows, left, field, what, log):
    exceptions = sum(1 for row in rows if row.get('exception_reason'))
    line = f'{what}: {summary(rows, field)}'
    if exceptions:
        line += f'; {exceptions} cảnh phá quy tắc có lý do'
    if left:
        line += f'; {len({i for i, _ in left})} cảnh vẫn lặp sau khi sửa (giữ nguyên)'
    log(line + '.')


# ---------------------------------------------------------------- pictures

def wants_pictures(job):
    return skill_loader.for_job(job, 'image-director').has('requests/visual-plan.md')


def _bible(job):
    plan = job.get('checkpoints', {}).get('plan') or {}
    characters = [c for c in plan.get('characters') or [] if isinstance(c, dict) and isinstance(c.get('character_id'), str)]
    return ([{'character_id': c['character_id'], 'name': _text(c.get('name'), 80), 'look': _text(c.get('description'), 300)} for c in characters],
            _text(plan.get('visual_style'), 400))


def _compact_visual(row):
    return {k: row[k] for k in ('index', 'function', 'location', 'shot_size', 'camera_angle', 'people_count', 'characters',
                                'gaze', 'blocking', 'attention_targets', 'attention_intents') if k in row}


def picture_plan_context(job, items, director):
    """Pure identity of the source material used for a saved visual plan."""
    from .scene_review import moment
    kind, title = kind_and_title(job)
    characters, style = _bible(job)
    scenes = [{'index': i, 'seconds': round(float(u.get('duration') or 0), 1), 'narration': _text(u.get('narration'), 1200),
               'written_scene': moment(u.get('visual_prompt'))[:1200], 'character_ids': list(u.get('character_ids') or [])}
              for i, u in enumerate(items)]
    key = _sha([POLICY, director.manifest(), kind, title, style, characters, scenes])
    return kind, title, characters, style, scenes, key


def direct_pictures(pipeline, job, items, check, log):
    """Scene texts written from a plan of the whole video, for a video whose skills plan pictures.

    items: the images stage's scene items, in order (narration, visual_prompt "style | looks | scene", duration,
    character_ids). Returns {'texts': {index: scene_text}, 'plan': {index: row}, 'summary': {...}}, or None when this
    video does not plan pictures. Planned once per video and kept in <video>/visual-sequence-plan.json, so a resumed
    video draws from the very same texts."""
    from .scene_review import moment
    director = skill_loader.for_job(job, 'image-director')
    if not director.has('requests/visual-plan.md'):
        return None
    from .attention import enabled
    require_attention = enabled(director)
    kind, title, characters, style, scenes, key = picture_plan_context(job, items, director)
    path = Path(job['output']) / PLAN_FILE
    saved = _read(path)
    if saved.get('key') != key:
        saved = {'policy': POLICY, 'key': key, 'skill': f'{director.name}@{director.version}'}
    if saved.get('fallback'):
        return {'texts': {}, 'plan': {}, 'summary': {'status': 'fallback', 'reason': saved['fallback']}}

    def ask(part, earlier, corrections, batch):
        return pipeline.llm_json(director.request(
            'requests/visual-plan.md', kind=kind, title=title, style=style, characters=json.dumps(characters, ensure_ascii=False),
            part=part, earlier_plan=json.dumps(earlier, ensure_ascii=False), corrections=json.dumps(corrections, ensure_ascii=False),
            scenes=json.dumps(batch, ensure_ascii=False)), check)

    try:
        if not saved.get('plan'):
            log(f'ChatGPT đang lập kế hoạch hình ảnh cho cả {len(scenes)} cảnh…')
            ids = [c['character_id'] for c in characters]
            rows, left = _plan(ask, scenes, lambda raw, wanted: clean_visual(raw, wanted, ids, require_attention), check_visual, _compact_visual, check, log)
            saved.update(plan=rows, flags_left=[list(f) for f in left], texts={})
            _write(path, saved)
            _report(rows, left, 'shot_size', 'Kế hoạch hình ảnh (cỡ cảnh)', log)
    except Cancelled:
        raise
    except Exception as error:
        if _passing(error):
            raise
        reason = f'{type(error).__name__}: {str(error)[:160]}'
        log(f'Chưa lập được kế hoạch hình ảnh ({reason}); ảnh vẽ theo lời cảnh của kịch bản như trước.')
        saved['fallback'] = reason
        _write(path, saved)
        return {'texts': {}, 'plan': {}, 'summary': {'status': 'fallback', 'reason': reason}}
    plan = {row['index']: row for row in saved['plan']}
    texts = {int(k): v for k, v in (saved.get('texts') or {}).items()}
    todo = [s['index'] for s in scenes if s['index'] not in texts]
    for attempt in range(2):
        if not todo:
            break
        if attempt == 0:
            log(f'ChatGPT đang viết lời vẽ cho {len(todo)} cảnh theo kế hoạch…')
        for start in range(0, len(todo), PROMPT_BATCH):
            check()
            batch = todo[start:start + PROMPT_BATCH]
            near = sorted({n for i in batch for n in (i - 1, i, i + 1) if n in plan})
            try:
                answer = pipeline.llm_json(director.request(
                    'requests/picture-prompts.md', kind=kind, title=title, style=style, characters=json.dumps(characters, ensure_ascii=False),
                    plan=json.dumps([plan[n] for n in near], ensure_ascii=False),
                    scenes=json.dumps([{k: scenes[i][k] for k in ('index', 'narration', 'written_scene')} for i in batch], ensure_ascii=False)), check)
            except Cancelled:
                raise
            except Exception as error:
                log(f'ChatGPT chưa viết được lời vẽ cảnh {batch[0] + 1}-{batch[-1] + 1} ({type(error).__name__}: {str(error)[:120]}).')
                continue
            for row in (answer.get('scenes') if isinstance(answer, dict) else None) or []:
                if isinstance(row, dict) and row.get('index') in batch and isinstance(row.get('scene_text'), str):
                    text = _plain(_text(row['scene_text'], 2000))
                    if 40 <= len(text) <= SCENE_TEXT_MAX:
                        texts[row['index']] = text
            saved['texts'] = {str(k): v for k, v in sorted(texts.items())}
            _write(path, saved)
        todo = [s['index'] for s in scenes if s['index'] not in texts]
    if todo:
        # Kept for good: a later resume must not redraw these pictures from a text written only then.
        saved['kept_writer_text'] = todo
        for i in todo:
            texts[i] = saved['texts'][str(i)] = ''
        _write(path, saved)
        log('Cảnh ' + ', '.join(str(i + 1) for i in todo) + ' giữ lời vẽ của kịch bản (ChatGPT chưa viết được theo kế hoạch).')
    left = saved.get('flags_left') or []
    return {'texts': {i: t for i, t in texts.items() if t}, 'plan': plan,
            'summary': {'status': 'planned', 'shot_sizes': dict(Counter(r['shot_size'] for r in saved['plan'])),
                        'exceptions': sum(1 for r in saved['plan'] if r.get('exception_reason')),
                        'flags_left': len({i for i, _ in left}), 'kept_writer_text': [i + 1 for i in saved.get('kept_writer_text') or []]}}


def picture_plan_beside(picture_path, index):
    """The picture-plan row of a scene, read from the plan kept beside its picture ({} when there is none)."""
    saved = _read(Path(picture_path).parent / PLAN_FILE)
    row = next((r for r in saved.get('plan') or [] if isinstance(r, dict) and r.get('index') == index), None)
    return row or {}


# ---------------------------------------------------------------- motion

def wants_motion(job):
    return skill_loader.for_job(job, 'motion-director').has('requests/motion-plan.md')


def _compact_motion(row):
    return {k: row[k] for k in ('index', 'camera_move', 'subject_motion')}


def _attachments(job_id, label, pictures):
    """JPEG copies inside the folder the ChatGPT browser may attach from: [(index, PIL image)] -> paths."""
    from .cdp_images import SCENE_REVIEW_ROOT
    folder = SCENE_REVIEW_ROOT / f'{job_id}-{label}'
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for index, picture in pictures:
        target = folder / f'scene-{index:04}.jpg'
        small = picture.convert('RGB')
        small.thumbnail((1280, 1280))
        small.save(target, quality=90)
        files.append(target)
    return files


def _drop(files):
    for f in files:
        Path(f).unlink(missing_ok=True)
    if files:
        try:
            Path(files[0]).parent.rmdir()
        except OSError:
            pass


def _words(text):
    return len(text.split())


def direct_motion(pipeline, job, scenes, texts, folder, wide, check, log):
    """H3 prompts written from a motion plan of the whole video, with the real starting pictures attached.

    scenes: the render's scene items (path, duration, image_provider); texts: (narration, picture text) per scene.
    Returns the list of prompts (None where a scene keeps the workflow's calm prompt). The plan is made once per video
    (motion/motion-sequence-plan.json); a prompt is kept per scene with the picture and plan it was written for
    (motion/action-prompts.json), so a corrected video asks again only for the scenes whose picture changed."""
    from PIL import Image
    from .motion_clips import FPS, TALL, WIDE, first_frame, frames_for
    from .scene_review import moment, shows_beside, attention_beside
    from . import attention
    director = skill_loader.for_job(job, 'motion-director')
    use_attention = attention.enabled(director)
    kind, title = kind_and_title(job)
    folder = Path(folder)
    items = []
    for index, (scene, (narration, picture_text)) in enumerate(zip(scenes, texts)):
        seen = shows_beside(scene['path'])
        if not seen:
            drawn = _read(Path(scene['path']).with_suffix('.checkpoint.json')).get('prompt')
            seen = moment(drawn or picture_text)
        picture = picture_plan_beside(scene['path'], index)
        fields = ('function', 'location', 'shot_size', 'camera_angle', 'people_count', 'key_object')
        if use_attention:
            fields += ('characters', 'blocking', 'gaze', 'attention_targets', 'attention_intents')
        items.append({'index': index, 'seconds': round(min(float(scene['duration']), frames_for(scene['duration']) / FPS), 1),
                      'narration': narration[:1200], 'shows': seen[:1200],
                      'picture_plan': {k: picture[k] for k in fields if k in picture},
                      **({'attention_review': attention_beside(scene['path'], picture, narration)} if use_attention else {})})
    plan_path = folder / MOTION_FILE
    plan_key = _sha([POLICY, director.manifest(), kind, title, items if use_attention else [it['narration'] for it in items]])
    saved = _read(plan_path)
    if saved.get('key') != plan_key:
        saved = {'policy': POLICY, 'key': plan_key, 'skill': f'{director.name}@{director.version}'}
        try:
            log(f'ChatGPT đang lập kế hoạch chuyển động cho cả {len(items)} cảnh…')

            def ask(part, earlier, corrections, batch):
                return pipeline.llm_json(director.request(
                    'requests/motion-plan.md', kind=kind, title=title, part=part, earlier_plan=json.dumps(earlier, ensure_ascii=False),
                    corrections=json.dumps(corrections, ensure_ascii=False), scenes=json.dumps(batch, ensure_ascii=False)), check)

            rows, left = _plan(ask, items, clean_motion, check_motion, _compact_motion, check, log)
            saved.update(plan=rows, flags_left=[list(f) for f in left])
            _report(rows, left, 'camera_move', 'Kế hoạch chuyển động (máy quay)', log)
        except Cancelled:
            raise
        except Exception as error:
            if _passing(error):
                raise
            reason = f'{type(error).__name__}: {str(error)[:160]}'
            log(f'Chưa lập được kế hoạch chuyển động ({reason}); lời nhắc H3 viết không theo kế hoạch, vẫn xem ảnh thật.')
            saved['fallback'] = reason
        _write(plan_path, saved)
    plan = {row['index']: row for row in saved.get('plan') or []}
    cache_path = folder / 'action-prompts.json'
    cache = _read(cache_path)
    kept = cache.get('scenes') if cache.get('policy') == POLICY and isinstance(cache.get('scenes'), dict) else {}
    size = WIDE if wide else TALL
    starts, keys = {}, {}
    for it in items:
        start = first_frame(scenes[it['index']]['path'], size, scenes[it['index']].get('image_provider') == 'flow')
        starts[it['index']] = start
        row = dict(it, motion_plan={k: v for k, v in plan.get(it['index'], {}).items() if k != 'index'})
        keys[it['index']] = _sha([director.manifest(), hashlib.sha256(start).hexdigest(), row])
    prompts = {i: entry['prompt'] for i, entry in ((int(k), v) for k, v in kept.items())
               if isinstance(entry, dict) and entry.get('key') == keys.get(i) and entry.get('prompt')}
    todo = [it['index'] for it in items if it['index'] not in prompts]

    def save():
        listed = [prompts.get(i) for i in range(len(items))]
        _write(cache_path, {'policy': POLICY, 'key': plan_key, 'prompts': listed,
                            'scenes': {str(i): {'key': keys[i], 'prompt': p} for i, p in sorted(prompts.items())}})
        return listed

    if todo:
        log(f'ChatGPT đang xem ảnh và viết lời nhắc hành động cho {len(todo)} cảnh…')
    for attempt in range(2):
        for start in range(0, len(todo), CLIP_BATCH):
            check()
            batch = todo[start:start + CLIP_BATCH]
            data = [{'picture': n + 1, 'index': i, 'seconds': items[i]['seconds'], 'narration': items[i]['narration'],
                     'previous_narration': items[i - 1]['narration'][:400] if i else '',
                     'next_narration': items[i + 1]['narration'][:400] if i + 1 < len(items) else '',
                     'shows': items[i]['shows'], 'motion_plan': {k: v for k, v in plan.get(i, {}).items() if k != 'index'},
                     **({'picture_plan': items[i]['picture_plan'], 'attention_review': items[i]['attention_review']} if use_attention else {})}
                    for n, i in enumerate(batch)]
            files = []
            try:
                files = _attachments(job['id'], 'motion', [(i, Image.open(io.BytesIO(starts[i]))) for i in batch])
                answer = pipeline.llm_json(director.request('requests/motion-prompts.md', kind=kind, title=title, count=len(batch),
                                                            scenes=json.dumps(data, ensure_ascii=False)),
                                           check, attachments=[str(f) for f in files])
            except Cancelled:
                raise
            except Exception as error:
                log(f'ChatGPT chưa viết được lời nhắc cảnh {batch[0] + 1}-{batch[-1] + 1} ({type(error).__name__}: {str(error)[:120]}).')
                if attempt:
                    continue
                answer = None
            finally:
                _drop(files)
            for row in (answer.get('scenes') if isinstance(answer, dict) else None) or []:
                if isinstance(row, dict) and row.get('index') in batch and isinstance(row.get('prompt'), str):
                    text = _plain(_text(row['prompt'], 2000))
                    if 40 <= _words(text) <= 220:
                        prompts[row['index']] = text
            save()
        todo = [i for i in todo if i not in prompts]
        if not todo:
            break
    if todo:
        log('Cảnh ' + ', '.join(str(i + 1) for i in todo) + ': ChatGPT chưa viết được lời nhắc; dùng lời nhắc êm mặc định.')
    listed = save()
    return listed if any(listed) else None
