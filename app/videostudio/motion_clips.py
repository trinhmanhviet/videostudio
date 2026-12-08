"""Chuyển động thật: MiniMax H3 turns each scene picture of a news/case video into a real motion clip.

Why (owner, 2026-11-20): the usual video is one still per scene with a slow pan/zoom. The request option
motion_mode='h3' makes every scene a short live-action clip that starts exactly on the scene's picture.
How: one ComfyUI workflow, workflows/minimax_h3_chuyen_dong.json, serves both the owner's own ComfyUI use (drag it
in, pick a picture, set the seconds) and this module (owner, 2026-11-21: "chỉ 1 cái là đủ"). It holds the settings
the owner chose:
- the picture keeps its shape at ~1 megapixel, so 16:9 becomes 1344x768 and 9:16 768x1344 (H3's 768p); a huge
  picture cannot overload the card;
- the two-pass layout of the owner's aimultigen H3 workflow (2026-11-30: "dùng workflow của multigen, nhưng dùng
  model và turbo của ta"): the picture as reference and guided first frame, motion drawn at 0.3 MP in 8 steps
  (er_sde, sgm_uniform, sigma shift 12/3, sparse attention), the latent upscaled to the final size and sharpened in
  3 steps at denoise 0.3; H3's own model with the official turbo LoRA, no CFG. Before it (2026-11-21, one pass at
  1344x768): the unofficial 4-step LoRA drew a crosshatch over soil, official 6 steps was clean with one seed and
  smeared the people with another;
- one action prompt per scene written by ChatGPT (action_prompts, owner 2026-11-30: lively, meaningful action, not
  wind on a still picture) from the scene's narration, its neighbours and the text its picture was drawn from, under
  fixed rules (ACTION_REQUEST); without ChatGPT the workflow's calm prompt that keeps the picture as it is. The very
  first prompt listed smoke and flames and carried the narration loosely: H3 lit fires and smeared faces;
- H.264 at crf 10, so the clip is not compressed twice before the video's own encode.
Here the scene picture is first cropped to the video's shape (first_frame), the clip is as long as the scene, at most
10 s; scenes shorter than 5 s get a 5 s clip cut to the scene; a longer scene continues with a slow zoom on the clip's
last good frame (media.visual_track). 2026-11-20 at 1344x768: a 15 s clip doubled a face and ended in noise, so the
ceiling is 10 s; usable_seconds() still cuts any noise a clip ends in. H3's own sound is not used.
Clips are cached in <job>/motion/ by picture + workflow, so a retried or repeated render does not redraw them.
A scene H3 cannot make keeps the usual pan/zoom (logged); the video is never stopped for it (owner rule: the tool
recovers by itself)."""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import time
from pathlib import Path

from . import skill_loader
from .core import Cancelled, PermanentError, digest

POLICY = 'h3-v2'
WORKFLOW = Path(__file__).with_name('workflows') / 'minimax_h3_chuyen_dong.json'
# Nodes of the workflow this module fills in (and the save node comfy_asset reads, which must be '8').
NODES = {'5': 'LoadImage', '6': 'MiniMaxH3ReferenceToVideo', '8': 'SaveVideo', '9': 'RandomNoise', '11': 'BasicScheduler',
         '19': 'PrimitiveFloat'}
LOADERS = {'UNETLoader': ('diffusion_models', 'unet_name'), 'CLIPLoader': ('text_encoders', 'clip_name'),
           'VAELoader': ('vae', 'vae_name'), 'LoraLoaderModelOnly': ('loras', 'lora_name'),
           'MinimaxH3LatentUpscalerNode2D': ('latent_upscale_models', 'model_name')}
WIDE = (1344, 768)
TALL = (768, 1344)
FPS = 24
MIN_FRAMES = 124      # 5.17 s, start of H3's trained range
MAX_FRAMES = 243      # 10.1 s: longer clips took twice as long and broke (see above)
CLIP_TIMEOUT = 3600   # seconds to wait for one clip (a 10 s clip at 1344x768 takes about ten minutes)
GIVE_UP_AFTER = 3     # consecutive scenes without a clip: H3 is not working now, the rest keep pan/zoom
RETRY_WAIT = 20       # seconds before a scene is tried once more after a passing ComfyUI problem


def workflow():
    """The shared H3 workflow (ComfyUI API format), checked to still have the nodes this module fills in."""
    try:
        data = json.loads(WORKFLOW.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise PermanentError(f'H3 workflow unreadable: {error}') from error
    for node, kind in NODES.items():
        if (data.get(node) or {}).get('class_type') != kind:
            raise PermanentError(f'H3 workflow node {node} should be {kind}')
    return data


def models(flow):
    """(ComfyUI model folder, file name) of every model the workflow loads."""
    return [(LOADERS[node['class_type']][0], node['inputs'][LOADERS[node['class_type']][1]])
            for node in flow.values() if node.get('class_type') in LOADERS]


def frames_for(seconds):
    """H3 frame count for a scene: its length at 24 fps snapped up to H3's 17k+5 grid, kept within 124..243."""
    wanted = max(MIN_FRAMES, math.ceil(float(seconds) * FPS))
    wanted += (5 - wanted % 17) % 17
    return min(MAX_FRAMES, wanted)


def seed_for(job_id, index, attempt=0):
    """The clip's noise seed. attempt > 0 is the owner asking for another take of the same scene."""
    key = f'{job_id}:{index}:{POLICY}' + (f':{attempt}' if attempt else '')
    return int(hashlib.sha256(key.encode()).hexdigest()[:8], 16)


def seed_job(job):
    """The job whose id seeds the clips: a video exported from the scene editor keeps its parent's seeds, so every
    unchanged scene gets the very same clip back (scene_editor.export copies the parent's clips)."""
    return ((job.get('checkpoints') or {}).get('images') or {}).get('motion_seed_job') or job['id']


OVERRIDES = 'overrides.json'


def overrides(folder):
    """Per-scene choices made in the video's scene page: {index: {'prompt': str|None, 'attempt': int}}."""
    try:
        data = json.loads((Path(folder) / OVERRIDES).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    out = {}
    for key, value in (data.items() if isinstance(data, dict) else ()):
        if str(key).isdigit() and isinstance(value, dict):
            prompt = value.get('prompt')
            out[int(key)] = {'prompt': ' '.join(prompt.split())[:2000] if isinstance(prompt, str) and prompt.strip() else None,
                             'attempt': value.get('attempt') if type(value.get('attempt')) is int and value.get('attempt') >= 0 else 0}
    return out


def request_retake(folder, index, prompt=None):
    """The owner wants this scene's clip made again (optionally with their own prompt); the next render of the video
    (Xuất video mới) redoes only this clip."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    current = overrides(folder)
    entry = current.get(index, {'prompt': None, 'attempt': 0})
    entry = {'prompt': ' '.join(prompt.split())[:2000] if isinstance(prompt, str) and prompt.strip() else entry['prompt'],
             'attempt': entry['attempt'] + 1}
    current[index] = entry
    part = folder / (OVERRIDES + '.part')
    part.write_text(json.dumps({str(k): v for k, v in sorted(current.items())}, ensure_ascii=False, indent=1), encoding='utf-8')
    part.replace(folder / OVERRIDES)
    return entry


def scene_clips(output, count):
    """For the scene page: the clip each scene has now (verified against its receipt), the prompt it was made from
    and any retake the owner asked for."""
    folder = Path(output) / 'motion'
    try:
        prompts = json.loads((folder / 'action-prompts.json').read_text(encoding='utf-8')).get('prompts') or []
    except (OSError, ValueError, AttributeError):
        prompts = []
    chosen = overrides(folder)
    rows = []
    for index in range(count):
        best = None
        for receipt in folder.glob(f'scene-{index:04}-*.json') if folder.is_dir() else ():
            clip = receipt.with_suffix('.mp4')
            try:
                saved = json.loads(receipt.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if clip.is_file() and isinstance(saved, dict) and saved.get('sha256') and (best is None or clip.stat().st_mtime > best[0].stat().st_mtime):
                best = (clip, saved)
        override = chosen.get(index) or {}
        rows.append({'clip': str(best[0]) if best else None, 'sha256': best[1]['sha256'] if best else None,
                     'prompt': best[1].get('prompt') if best and best[1].get('prompt') else (prompts[index] if index < len(prompts) else None),
                     'retake': override.get('attempt', 0), 'retake_prompt': override.get('prompt')})
    return rows


def graph(flow, image, frames, seed, prefix, prompt=None):
    """The shared workflow with this scene filled in: its uploaded picture, its length (the workflow turns seconds
    back into the same frame count), its seed, the output name and, when ChatGPT wrote one, its action prompt.
    Steps and LoRA stay the workflow's; without a prompt the workflow's own calm prompt is used."""
    filled = copy.deepcopy(flow)
    if prompt:
        filled['6']['inputs']['prompt'] = prompt
    filled['5']['inputs']['image'] = image
    filled['19']['inputs']['value'] = frames / FPS
    filled['9']['inputs']['noise_seed'] = seed
    filled['8']['inputs']['filename_prefix'] = prefix
    return filled


def first_frame(source, size, flow=False):
    """PNG bytes of the scene picture as H3 should start from it: Flow's bottom 6% removed (as the pan/zoom does),
    then cropped to the video's shape and sized to 1344x768 / 768x1344, which the workflow's own scaling keeps as is."""
    from PIL import Image, ImageOps
    with Image.open(source) as picture:
        picture = picture.convert('RGB')
        if flow:
            picture = picture.crop((0, 0, picture.width, int(picture.height * 0.94) // 2 * 2))
        frame = ImageOps.fit(picture, size, Image.LANCZOS)
    data = io.BytesIO()
    frame.save(data, format='PNG')
    return data.getvalue()


def upload(base, job_id, png, check):
    """Upload the first frame to ComfyUI's input folder (named by content) and verify it arrived intact."""
    import httpx
    from urllib.parse import urlparse
    if urlparse(base).hostname not in ('localhost', '127.0.0.1', '::1'):
        raise PermanentError('Motion clips need the local ComfyUI')
    sha = hashlib.sha256(png).hexdigest()
    name, subfolder = sha + '.png', 'videostudio/motion/' + job_id
    check()
    with httpx.Client(base_url=base.rstrip('/') + '/', timeout=60, trust_env=False) as client:
        existing = client.get('view', params={'filename': name, 'subfolder': subfolder, 'type': 'input'})
        if existing.status_code != 200 or hashlib.sha256(existing.content).hexdigest() != sha:
            answer = client.post('upload/image', data={'type': 'input', 'subfolder': subfolder, 'overwrite': 'true'},
                                 files={'image': (name, png, 'image/png')})
            answer.raise_for_status()
            result = answer.json()
            if result.get('name') != name or result.get('subfolder') != subfolder:
                raise PermanentError('ComfyUI stored the first frame under another name')
    return subfolder + '/' + name


def missing_models(base, flow):
    """Model files and nodes the workflow needs that this ComfyUI does not have (empty when all are there)."""
    import httpx
    with httpx.Client(base_url=base.rstrip('/') + '/', timeout=30, trust_env=False) as client:
        missing, listed = [], {}
        for folder, name in models(flow):
            if folder not in listed:
                answer = client.get('models/' + folder)
                answer.raise_for_status()
                listed[folder] = answer.json()
            if name not in listed[folder]:
                missing.append(name)
        for kind in sorted({node['class_type'] for node in flow.values()}):
            node = client.get('object_info/' + kind)
            if node.status_code != 200 or kind not in node.json():
                missing.append('node ' + kind)
        return missing


def clip_seconds(path, ffprobe='ffprobe'):
    """Length of the picture of a downloaded clip (its sound may run a little longer); a clip without a decodable
    video stream is refused."""
    from .media import probe
    data = probe(path, ffprobe)
    video = next((s for s in data.get('streams', []) if s.get('codec_type') == 'video'), None)
    if not video:
        raise PermanentError('Motion clip has no video stream')
    seconds = float(video.get('duration') or data['format']['duration'])
    if not math.isfinite(seconds) or seconds <= 0:
        raise PermanentError('Motion clip has no length')
    return seconds


def usable_seconds(path, check, ffmpeg='ffmpeg'):
    """Seconds of real picture at the start of a clip. H3 can end a long clip in noise (2026-11-20: a 15 s clip at
    1344x768 turned into brown noise from 13.5 s to the end). A noise frame has almost no large-scale structure: on a
    32x18 grey thumbnail the spread of its brightness falls to a fraction of the clip's own (real frames 24-65, noise
    3-11). The clip is cut a quarter second before the first such frame, dropping the frames that blend into it."""
    from .media import run
    size = 32 * 18
    raw = run([ffmpeg, '-v', 'error', '-i', str(path), '-vf', 'scale=32:18:flags=area,format=gray', '-f', 'rawvideo', '-'], check)
    spreads = []
    for start in range(0, len(raw) - size + 1, size):
        frame = raw[start:start + size]
        mean = sum(frame) / size
        spreads.append(math.sqrt(sum((value - mean) ** 2 for value in frame) / size))
    if not spreads:
        return 0.0
    first = sorted(spreads[:FPS])[len(spreads[:FPS]) // 2]
    floor = max(6.0, first * 0.35)
    for index, spread in enumerate(spreads):
        recent = spreads[max(0, index - FPS):index]
        if spread < floor or (recent and spread < 0.5 * sorted(recent)[len(recent) // 2]):
            return max(0.0, (index - 6) / FPS)
    return len(spreads) / FPS


ACTION_POLICY = 'h3-action-v1'
# Owner, 2026-11-30: H3 videos must be lively, with many actions that mean something, not a still picture with wind.
# Rules drawn from the tests on 2026-11-21..30: a prompt that crams three moves into 7 s lost the axe and turned the
# warrior's back to the camera; "smoke, flames" in a prompt lit fires that were not in the picture.
# What ChatGPT is asked: skills/motion-director/requests/motion-prompts.md (skill_loader.py); each video uses its own
# copy, so a newer text never makes a video that is under way write new prompts and make its clips again.
ACTION_REQUEST = skill_loader.repo('motion-director').text('requests/motion-prompts.md')


def _scene_texts(job, count):
    """Narration and picture prompt of each scene from the script, or empty texts when they do not line up."""
    script = (job.get('checkpoints', {}).get('script') or {}).get('scenes') or []
    if len(script) != count:
        return [('', '')] * count
    return [(' '.join(str(s.get('narration') or '').split()), ' '.join(str(s.get('visual_prompt') or '').split())) for s in script]


def action_prompts(pipeline, job, scenes, folder, check, log, wide=True):
    """One H3 prompt per scene written by ChatGPT (cached in <job>/motion/), or None to keep the workflow's calm prompt.
    A video with director skills 1.1.0 plans the motion of the whole video first and shows ChatGPT the real starting
    pictures (sequence_plan.direct_motion); older videos keep the one-message request below."""
    texts = _scene_texts(job, len(scenes))
    if not any(narration for narration, _ in texts):
        return None
    from . import sequence_plan
    if sequence_plan.wants_motion(job):
        try:
            return sequence_plan.direct_motion(pipeline, job, scenes, texts, folder, wide, check, log)
        except Cancelled:
            raise
        except Exception as error:
            log(f'ChatGPT chưa soạn được lời nhắc hành động ({type(error).__name__}: {str(error)[:160]}); dùng lời nhắc êm mặc định.')
            return None
    # Where ChatGPT has looked at the picture (scene_review.py), describe what was really drawn, not the text it
    # was drawn from: the clip has to start from the picture. Without a review the request stays byte-identical,
    # so prompts (and clips) of videos made before keep their cache.
    from .scene_review import shows
    texts = [(narration, ('As drawn: ' + seen) if (seen := shows(job['output'], index, scene['path'])) else picture)
             for index, (scene, (narration, picture)) in enumerate(zip(scenes, texts))]
    request = job.get('request') or {}
    items = [{'index': index, 'seconds': round(frames_for(scene['duration']) / FPS, 1), 'narration': narration[:1200],
              'previous_narration': texts[index - 1][0][:400] if index else '',
              'next_narration': texts[index + 1][0][:400] if index + 1 < len(texts) else '', 'picture': picture[:1500]}
             for index, (scene, (narration, picture)) in enumerate(zip(scenes, texts))]
    title = str((job.get('checkpoints', {}).get('script') or {}).get('title') or request.get('project') or '')[:200]
    kind = {'news': 'news / true-crime', 'research': 'research documentary'}.get(request.get('content_style'), 'documentary')
    ask = skill_loader.for_job(job, 'motion-director').request('requests/motion-prompts.md', kind=kind, title=title, scenes=json.dumps(items, ensure_ascii=False))
    key = hashlib.sha256(json.dumps([ACTION_POLICY, ask]).encode()).hexdigest()
    cache = folder / 'action-prompts.json'
    try:
        saved = json.loads(cache.read_text(encoding='utf-8'))
        if saved.get('key') == key and len(saved.get('prompts') or []) == len(scenes):
            return saved['prompts']
    except (OSError, ValueError):
        pass
    log(f'ChatGPT đang soạn lời nhắc hành động cho {len(scenes)} cảnh…')
    try:
        answer = pipeline.llm_json(ask, check)
    except Cancelled:
        raise
    except Exception as error:
        log(f'ChatGPT chưa soạn được lời nhắc hành động ({type(error).__name__}: {str(error)[:160]}); dùng lời nhắc êm mặc định.')
        return None
    rows = answer.get('scenes') if isinstance(answer, dict) else None
    prompts = [None] * len(scenes)
    for row in rows if isinstance(rows, list) else []:
        index, text = (row.get('index'), row.get('prompt')) if isinstance(row, dict) else (None, None)
        if type(index) is int and 0 <= index < len(scenes) and isinstance(text, str) and 20 <= len(text.strip()) <= 2000:
            prompts[index] = ' '.join(text.split())
    if not any(prompts):
        log('ChatGPT trả lời không đúng mẫu; dùng lời nhắc êm mặc định.')
        return None
    if not all(prompts):
        log(f'ChatGPT bỏ sót {prompts.count(None)} cảnh; các cảnh đó dùng lời nhắc êm mặc định.')
    cache.write_text(json.dumps({'key': key, 'policy': ACTION_POLICY, 'prompts': prompts}, ensure_ascii=False, indent=1), encoding='utf-8')
    return prompts


def _wait(seconds, check):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        check()
        time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))


def attach(pipeline, job, scenes, wide, check, only=None, on_log=None):
    """The scenes with 'motion_clip' (and 'motion_seconds') added where H3 made a clip. Never raises for a failed
    clip: that scene keeps the usual pan/zoom. Cancellation still stops the job.
    only: make (or reuse) the clip of that one scene index and leave the others untouched (scene page, scene_motion)."""
    store = getattr(pipeline, 'store', None)

    def log(text):
        if on_log:
            on_log(text)
        if store:
            try:
                store.log(job['id'], 'render', text)
            except Exception:
                pass

    size = WIDE if wide else TALL
    try:
        flow = workflow()
        missing = missing_models(pipeline.comfy, flow)
    except Cancelled:
        raise
    except Exception as error:
        log(f'Chưa dùng được chuyển động thật ({type(error).__name__}: {str(error)[:160]}); video dùng ảnh lia/zoom như thường.')
        return scenes
    if missing:
        log('Chưa dùng được chuyển động thật, ComfyUI thiếu: ' + ', '.join(missing) + '. Video dùng ảnh lia/zoom như thường.')
        return scenes
    folder = Path(job['output']) / 'motion'
    folder.mkdir(parents=True, exist_ok=True)
    settings = hashlib.sha256(json.dumps(flow, sort_keys=True).encode()).hexdigest()
    prompts = action_prompts(pipeline, job, scenes, folder, check, log, wide) or [None] * len(scenes)
    chosen = overrides(folder)
    prompts = [(chosen.get(i) or {}).get('prompt') or prompt for i, prompt in enumerate(prompts)]
    seeds = [seed_for(seed_job(job), i, (chosen.get(i) or {}).get('attempt', 0)) for i in range(len(scenes))]
    total = sum(min(float(s['duration']), MAX_FRAMES / FPS) for s in scenes)
    if only is None:
        log(f'Chuyển động thật (MiniMax H3): {len(scenes)} cảnh, khoảng {total:.0f} giây clip ở {size[0]}x{size[1]}, '
            f'{flow["11"]["inputs"]["steps"]} bước, có lượt làm nét.')
    out, failures, made_seconds, spent = [], 0, 0.0, 0.0
    for index, scene in enumerate(scenes):
        check()
        if failures >= GIVE_UP_AFTER or (only is not None and index != only):
            out.append(scene)
            continue
        frames = frames_for(scene['duration'])
        from_flow = scene.get('image_provider') == 'flow'
        try:
            picture = digest(scene['path'])
        except OSError as error:
            log(f'Cảnh {index + 1}: không đọc được ảnh ({error}); giữ ảnh lia/zoom.')
            out.append(scene)
            continue
        identity = hashlib.sha256(json.dumps([POLICY, picture, frames, size, settings, from_flow, seeds[index], prompts[index]]).encode()).hexdigest()
        clip = folder / f'scene-{index:04}-{identity[:12]}.mp4'
        receipt = clip.with_suffix('.json')
        if clip.is_file() and receipt.is_file():
            saved = json.loads(receipt.read_text(encoding='utf-8'))
            if saved.get('identity') == identity and saved.get('sha256') == digest(clip):
                out.append({**scene, 'motion_clip': str(clip), 'motion_seconds': saved['seconds']})
                failures = 0
                continue
        started = time.monotonic()
        eta = ''
        if made_seconds > 0:
            left = sum(min(float(s['duration']), MAX_FRAMES / FPS) for s in scenes[index:])
            eta = f', còn khoảng {spent / made_seconds * left / 60:.0f} phút'
        log(f'H3 làm clip cảnh {index + 1}/{len(scenes)} ({frames / FPS:.1f} giây{eta})…')
        kind = f'images-motion-{index:04}-{identity[:12]}'

        def make():
            image = upload(pipeline.comfy, job['id'], first_frame(scene['path'], size, from_flow), check)
            prefix = f'videostudio/{job["id"]}-motion-{index:04}-{identity[:12]}'
            pipeline.comfy_asset(job, kind, graph(flow, image, frames, seeds[index], prefix, prompts[index]), clip, check,
                                 timeout=CLIP_TIMEOUT)
            length = clip_seconds(clip, getattr(pipeline, 'ffprobe', 'ffprobe'))
            if length < min(float(scene['duration']), frames / FPS) - 0.2:
                raise PermanentError(f'Motion clip is {length:.2f}s, expected {frames / FPS:.2f}s')
            usable = usable_seconds(clip, check, getattr(pipeline, 'ffmpeg', 'ffmpeg'))
            if usable < 1.0:
                raise PermanentError('Motion clip is noise from the start')
            if usable < length - 0.1:
                log(f'Cảnh {index + 1}: clip H3 bị nhiễu từ giây {usable + 0.25:.1f}; dùng {usable:.1f} giây đầu, phần còn lại giữ khung tốt cuối.')
            return min(length, usable)

        try:
            for attempt in range(2):
                try:
                    seconds = make()
                    break
                except (Cancelled, PermanentError):
                    raise
                except Exception as error:
                    # ComfyUI busy, VRAM not yet released, a dropped connection: wait once, then try the scene again.
                    if attempt:
                        raise
                    log(f'Cảnh {index + 1}: ComfyUI chưa sẵn sàng ({type(error).__name__}: {str(error)[:160]}); '
                        f'chờ {RETRY_WAIT} giây rồi thử lại.')
                    _wait(RETRY_WAIT, check)
        except Cancelled:
            raise
        except Exception as error:
            failures += 1
            clip.unlink(missing_ok=True)
            if isinstance(error, PermanentError):
                # A failed ComfyUI prompt stays failed in its receipt; drop it so a later render tries afresh.
                (Path(job['output']) / (kind + '-receipt.json')).unlink(missing_ok=True)
            log(f'Cảnh {index + 1}: H3 chưa làm được clip ({type(error).__name__}: {str(error)[:200]}); giữ ảnh lia/zoom.')
            if failures >= GIVE_UP_AFTER:
                log(f'{GIVE_UP_AFTER} cảnh liền không làm được clip: các cảnh còn lại dùng ảnh lia/zoom.')
            out.append(scene)
            continue
        receipt.write_text(json.dumps({'identity': identity, 'sha256': digest(clip), 'seconds': seconds, 'frames': frames,
                                       'size': list(size), 'policy': POLICY, 'seed': seeds[index],
                                       'prompt': prompts[index] or flow['6']['inputs']['prompt']}, ensure_ascii=False), encoding='utf-8')
        spent += time.monotonic() - started
        made_seconds += min(float(scene['duration']), frames / FPS)
        failures = 0
        out.append({**scene, 'motion_clip': str(clip), 'motion_seconds': seconds})
    made = sum(1 for s in out if s.get('motion_clip'))
    if only is None:
        log(f'Chuyển động thật: {made}/{len(scenes)} cảnh có clip H3'
            + (f', {len(scenes) - made} cảnh giữ ảnh lia/zoom.' if made < len(scenes) else '.'))
        if made:
            out = _video_qa(pipeline, job, out, wide, check, on_log, log)
    return out


def _video_qa(pipeline, job, out, wide, check, on_log, log):
    """Video QA (director skills 1.1.0, video_review.py): ChatGPT judges every clip; a clip with a severe fault is made
    once more with a simpler prompt and a new seed, then judged again for the log. Never stops the video."""
    from . import video_review
    try:
        if not video_review.wanted(job):
            return out
        texts = _scene_texts(job, len(out))
        retakes = video_review.review(pipeline, job, out, texts, check, log)
        for index in retakes:
            log(f'Làm lại clip cảnh {index + 1} (Video QA thấy lỗi nặng)…')
            out = attach(pipeline, job, out, wide, check, only=index, on_log=on_log)
        if retakes:
            video_review.review(pipeline, job, out, texts, check, log, only=set(retakes), allow_retake=False)
    except Cancelled:
        raise
    except Exception as error:
        log(f'Video QA dừng giữa chừng ({type(error).__name__}: {str(error)[:160]}); video dùng các clip hiện có.')
    return out
