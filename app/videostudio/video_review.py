"""Video QA for MiniMax H3 clips (director skills 1.1.0): CPU checks with ffmpeg first, then ChatGPT looks at frames.

Why (owner, ChatGPT and Claude, 2026-12-08): nobody looked at a clip after H3 made it. Four frames in a 2x2 sheet
show big faults (a face that melts, a second copy of a person, an object that appears, the wrong action) but not
whether the motion is smooth, so ffmpeg first scans every frame for black frames, a frozen picture and sudden jumps
(blackdetect, freezedetect, scdet, all on the CPU). A clip with such a flag gets its sheet built around the flagged
moment. ChatGPT then judges 4 sheets per message. A severe fault makes the clip once more (one retake at most, GPU
time is dear); a minor one is only reported.
"""
import io
import json
import re
import subprocess
import time
from pathlib import Path

from PIL import Image, ImageDraw

BLACK = 'blackdetect=d=0.2:pix_th=0.10'
FREEZE = 'freezedetect=n=0.002:d=1.0'
JUMP = 'scdet=threshold=12'
SHEET_TILE = (640, 360)

_BLACK = re.compile(r'black_start:([\d.]+) black_end:([\d.]+)')
_FREEZE = re.compile(r'freeze_start: ([\d.]+)')
_FREEZE_END = re.compile(r'freeze_end: ([\d.]+)')
_JUMP = re.compile(r'lavfi\.scd\.score: ([\d.]+), lavfi\.scd\.time: ([\d.]+)')


def _stderr(args, check, timeout=300):
    """ffmpeg's log (its filters report on stderr); stops when check() raises."""
    p = subprocess.Popen([str(a) for a in args], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    start = time.monotonic()
    try:
        while True:
            check()
            try:
                _out, err = p.communicate(timeout=.25)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() - start > timeout:
                    raise TimeoutError('ffmpeg check timed out')
        if p.returncode:
            raise RuntimeError(err.decode(errors='replace')[-2000:])
        return err.decode(errors='replace')
    finally:
        if p.poll() is None:
            p.kill()
            p.communicate()


def flags(path, seconds, check, ffmpeg='ffmpeg'):
    """Moments in a clip that look broken: [{'kind': 'black'|'frozen'|'jump', 'at': s, 'until': s, ...}]."""
    log = _stderr([ffmpeg, '-hide_banner', '-nostats', '-i', path, '-vf', f'{BLACK},{FREEZE},{JUMP}', '-an', '-f', 'null', '-'], check)
    found = [{'kind': 'black', 'at': float(a), 'until': float(b)} for a, b in _BLACK.findall(log)]
    starts, ends = [float(x) for x in _FREEZE.findall(log)], [float(x) for x in _FREEZE_END.findall(log)]
    found += [{'kind': 'frozen', 'at': at, 'until': ends[k] if k < len(ends) else float(seconds)} for k, at in enumerate(starts)]
    found += [{'kind': 'jump', 'at': float(t), 'score': float(s)} for s, t in _JUMP.findall(log)]
    return sorted(found, key=lambda f: f['at'])


def sheet_times(seconds, found):
    """Four moments for the sheet: start, thirds and end, or around the first flagged moment."""
    end = max(0.0, float(seconds) - 0.05)
    if not found:
        return [0.0, end / 3, 2 * end / 3, end]
    at = min(max(found[0]['at'], 0.0), end)
    return sorted({0.0, max(0.0, at - 0.3), min(end, at + 0.3), end})[:4] if end else [0.0]


def _frame(path, at, check, ffmpeg):
    data = subprocess.run([ffmpeg, '-v', 'error', '-ss', f'{at:.3f}', '-i', str(path), '-frames:v', '1', '-f', 'image2pipe',
                           '-vcodec', 'png', '-'], capture_output=True, timeout=60).stdout
    check()
    return Image.open(io.BytesIO(data)).convert('RGB') if data else Image.new('RGB', SHEET_TILE)


def contact_sheet(path, seconds, found, target, check, ffmpeg='ffmpeg'):
    """A 2x2 JPEG of the clip at sheet_times(), each tile labelled with its second."""
    times = sheet_times(seconds, found)
    width, height = SHEET_TILE
    sheet = Image.new('RGB', (width * 2, height * 2), (20, 20, 20))
    draw = ImageDraw.Draw(sheet)
    for k, at in enumerate(times):
        tile = _frame(path, at, check, ffmpeg)
        tile.thumbnail(SHEET_TILE)
        x, y = (k % 2) * width, (k // 2) * height
        sheet.paste(tile, (x, y))
        draw.rectangle((x, y, x + 74, y + 22), fill=(0, 0, 0))
        draw.text((x + 6, y + 5), f'{at:.1f} s', fill=(255, 255, 255))
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(target, quality=88)
    return times


# ---------------------------------------------------------------- ChatGPT judges the sheets

POLICY = 'video-review-v1'
BATCH = 4            # ChatGPT takes at most four pictures per message
SEVERITIES = ('none', 'minor', 'severe')
ATTENTION_STATES = ('preserved', 'drift', 'source_mismatch', 'uncertain')


def wanted(job):
    """Video QA runs for videos whose motion-director has it (skills 1.1.0), unless the request turns it off."""
    from . import skill_loader
    return (job.get('request') or {}).get('video_review', True) is not False and \
        skill_loader.for_job(job, 'motion-director').has('requests/video-review.md')


def verdict_file(clip):
    return Path(clip).with_suffix('.qa.json')


def _load(clip, sha, review_key=None):
    try:
        saved = json.loads(verdict_file(clip).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return saved if (isinstance(saved, dict) and saved.get('policy') == POLICY and saved.get('sha256') == sha
                     and (review_key is None or saved.get('review_key') == review_key and saved.get('attention_status') in ATTENTION_STATES)) else None


def _rows(answer, wanted_indices, require_attention=False):
    rows = answer.get('clips') if isinstance(answer, dict) else None
    out = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or type(row.get('index')) is not int or row['index'] not in wanted_indices:
            continue
        severity = row.get('severity')
        if severity not in SEVERITIES:
            continue
        attention_status = row.get('attention_status')
        attention_evidence = ' '.join(str(row.get('attention_evidence') or '').split())[:1000]
        if require_attention:
            if attention_status not in ATTENTION_STATES or not attention_evidence:
                attention_status = 'uncertain'
            if attention_status == 'drift':severity = 'severe'
        problems = row.get('problems') if isinstance(row.get('problems'), list) else []
        retake = ' '.join(str(row.get('retake_prompt') or '').split()) if severity == 'severe' else ''
        if retake and not 40 <= len(retake.split()) <= 220:
            retake = ''
        out[row['index']] = {'severity': severity, 'ok': severity != 'severe',
                             'problems': [' '.join(str(p).split())[:300] for p in problems if str(p).strip()][:6],
                             'retake_prompt': retake[:2000]}
        if require_attention:
            out[row['index']].update(attention_status=attention_status, attention_evidence=attention_evidence,
                                     needs_source_review=attention_status == 'source_mismatch')
    return out


def review(pipeline, job, scenes, texts, check, log, only=None, allow_retake=True):
    """ChatGPT judges every H3 clip of `scenes` (attach()'s result) from its ffmpeg flags and a 2x2 sheet.

    texts: (narration, picture text) per scene. only: the scene indices to judge (default: every clip).
    A severe fault in a clip that was never made again is recorded as a retake (motion_clips.request_retake, with
    ChatGPT's simpler prompt; the retake gets a new seed) and its index returned: the caller makes those clips once
    more. Verdicts are kept beside each clip (<clip>.qa.json), so a resumed render does not ask again.
    Never raises except Cancelled."""
    from .core import Cancelled, digest
    from .motion_clips import overrides, request_retake
    from .scene_review import moment, shows_beside, attention_beside
    from .sequence_plan import MOTION_FILE, _attachments, _drop, kind_and_title, picture_plan_beside
    from . import attention
    folder = Path(job['output']) / 'motion'
    ffmpeg = getattr(pipeline, 'ffmpeg', 'ffmpeg')
    kind, title = kind_and_title(job)
    from . import skill_loader
    director = skill_loader.for_job(job, 'motion-director')
    use_attention = attention.enabled(director)
    source_reviews, review_keys = {}, {}
    try:
        planned = {row['index']: row for row in json.loads((folder / MOTION_FILE).read_text(encoding='utf-8')).get('plan') or []}
    except (OSError, ValueError, TypeError, KeyError):
        planned = {}
    clips = [(i, s) for i, s in enumerate(scenes) if s.get('motion_clip') and (only is None or i in only)]
    verdicts, todo = {}, []
    for index, scene in clips:
        try:
            sha = digest(scene['motion_clip'])
        except OSError:
            continue
        if use_attention:
            picture_plan = picture_plan_beside(scene['path'], index)
            source_reviews[index] = dict(picture_plan=picture_plan, **attention_beside(
                scene['path'], picture_plan, texts[index][0] if index < len(texts) else None))
            review_keys[index] = attention.fingerprint([director.manifest(), source_reviews[index], digest(scene['path'])])
        saved = _load(scene['motion_clip'], sha, review_keys.get(index))
        if saved:
            verdicts[index] = saved
        else:
            todo.append((index, scene, sha))
    if todo:
        log(f'Video QA: ffmpeg soát {len(todo)} clip (khung đen, hình đứng, giật cảnh), ChatGPT xem 4 clip một lần…')
    for start in range(0, len(todo), BATCH):
        check()
        batch = todo[start:start + BATCH]
        items, sheets, extra = [], [], {}
        for n, (index, scene, sha) in enumerate(batch):
            clip, seconds = scene['motion_clip'], float(scene.get('motion_seconds') or scene['duration'])
            try:
                found = flags(clip, seconds, check, ffmpeg)
            except Cancelled:
                raise
            except Exception as error:
                log(f'Cảnh {index + 1}: ffmpeg chưa soát được clip ({type(error).__name__}); chỉ xem ảnh.')
                found = []
            sheet = Path(clip).with_suffix('.sheet.jpg')
            times = contact_sheet(clip, seconds, found, sheet, check, ffmpeg)
            try:
                receipt = json.loads(Path(clip).with_suffix('.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                receipt = {}
            narration, picture_text = texts[index] if index < len(texts) else ('', '')
            row = planned.get(index) or {}
            items.append({'sheet': n + 1, 'index': index, 'seconds': round(seconds, 1), 'sheet_times': [round(t, 1) for t in times],
                          'narration': narration[:1200], 'shows': (shows_beside(scene['path']) or moment(picture_text))[:1200],
                          'planned': {k: row[k] for k in ('camera_move', 'action', 'end_frame') if k in row},
                          'prompt': str(receipt.get('prompt') or '')[:2000],
                          **({'source_attention': source_reviews[index]} if use_attention else {}),
                          'ffmpeg_flags': [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in f.items()} for f in found[:12]]})
            sheets.append((index, sheet))
            extra[index] = {'sha256': sha, 'flags': found[:12], 'sheet_times': times}
        files = []
        try:
            files = _attachments(job['id'], 'qa', [(i, Image.open(p)) for i, p in sheets])
            answer = pipeline.llm_json(director.request('requests/video-review.md', kind=kind, title=title, count=len(items),
                                                        clips=json.dumps(items, ensure_ascii=False)),
                                       check, attachments=[str(f) for f in files])
        except Cancelled:
            raise
        except Exception as error:
            log(f'ChatGPT chưa xem được clip ({type(error).__name__}: {str(error)[:160]}); video dùng các clip hiện có, không duyệt tiếp.')
            break
        finally:
            _drop(files)
        rows = _rows(answer, {i for i, _s, _h in batch}, use_attention)
        for index, scene, _sha in batch:
            row = rows.get(index)
            if row is None:
                log(f'Cảnh {index + 1}: ChatGPT không trả lời đúng mẫu về clip; giữ clip hiện có.')
                continue
            verdict = {'policy': POLICY, **extra[index], **row}
            if use_attention:
                verdict.update(review_key=review_keys[index], source_qa_status=source_reviews[index]['qa_status'],
                               qa_approved=row['ok'] and source_reviews[index]['qa_status'] == 'pass'
                               and row['attention_status'] == 'preserved')
            part = verdict_file(scene['motion_clip']).with_suffix('.part.json')
            part.write_text(json.dumps(verdict, ensure_ascii=False, indent=1), encoding='utf-8')
            part.replace(verdict_file(scene['motion_clip']))
            verdicts[index] = verdict
            if row['severity'] != 'none':
                log(f'Cảnh {index + 1}: clip lỗi {"nặng" if row["severity"] == "severe" else "nhỏ"}: ' + ('; '.join(row['problems']) or 'không rõ')[:300])
    retakes = []
    taken = overrides(folder)
    for index, verdict in sorted(verdicts.items()):
        if allow_retake and verdict.get('severity') == 'severe' and (taken.get(index) or {}).get('attempt', 0) == 0:
            request_retake(folder, index, verdict.get('retake_prompt') or None)
            retakes.append(index)
    counts = {s: sum(1 for v in verdicts.values() if v.get('severity') == s) for s in SEVERITIES}
    if verdicts:
        line = f'Video QA: {counts["none"]} clip đạt, {counts["minor"]} lỗi nhỏ (chỉ ghi lại), {counts["severe"]} lỗi nặng'
        if retakes:
            line += '; làm lại một lần cảnh ' + ', '.join(str(i + 1) for i in retakes)
        elif counts['severe'] and allow_retake:
            line += ' (đã làm lại rồi, không làm thêm)'
        if use_attention:
            unresolved = [i for i, v in verdicts.items() if v.get('attention_status') != 'preserved']
            if unresolved:line += '; hướng nhìn chưa được duyệt ở cảnh ' + ', '.join(str(i + 1) for i in unresolved)
        log(line + '.')
    return retakes
