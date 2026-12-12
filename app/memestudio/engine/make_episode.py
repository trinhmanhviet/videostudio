"""Auto-stage an episode from script.json + voice.json into a HyperFrames composition (index.html).

The script only says, per beat: scene, who speaks (N = narrator voice-over), focus, emotions, actions, punch
(a reaction cut after the line). Everything else is decided here by rules:
  * timing      - from the measured voice of each beat (+ gap, + reaction cut)
  * blocking    - cast order per scene -> evenly spaced marks; entering characters start off-stage
  * camera      - wide on a new scene, medium on the speaker/focus, close-up on strong emotion or action,
                  never the same shot twice in a row, slow push-in during every shot, shake on impacts
  * reactions   - after a "punch" line, a close-up of the listener with the given face
  * lip sync    - character lines only (narration is voice-over), from the loudness of the line
  * sound       - SFX from actions, scene changes and reactions -> sfx.json (mixed by make_sfx.py)
Layout follows the reference format: title band on top, a landscape story window, payoff band below,
captions inside the window.
Run from memestudio/:  python engine/make_voice.py episodes/<tập>  ;  python engine/make_episode.py episodes/<tập>
                       python engine/make_sfx.py episodes/<tập>    ;  node node_modules/hyperframes/bin/hyperframes.mjs render episodes/<tập> ...
Check a script only:   python engine/make_episode.py episodes/<tập> --check
"""
import hashlib
import json
import shutil
import sys
import wave
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from prop_layer import layer as prop_layer, validate as validate_props, load_sizes as load_prop_sizes
from action_cues import VERSION as CUE_VERSION, validate_cues, expand_beats
from scene_fx import validate_effects, layer as effect_layer
from scene_staging import validate_staging, describe_staging, render_staging
from html import escape
from PIL import ImageFont

import numpy as np

def fail(message):
    """Print a (Vietnamese) error to stdout as UTF-8 and stop; stderr on Windows mangles the accents."""
    sys.stdout.reconfigure(encoding='utf-8')
    print(message)
    raise SystemExit(1)


MS = Path(__file__).resolve().parents[1]          # memestudio/
ROOT = MS.parent                                   # videostudio repo (voices, speech worker)
_args = [a for a in sys.argv[1:] if not a.startswith('--')]
if not _args:
    fail('Cách dùng: python engine\\make_episode.py episodes\\<tập> [--check]')
HERE = Path(_args[0]).resolve()                    # episode folder (script.json lives here)
PACK = MS / 'assets'
WARD = PACK / 'rig' / 'wardrobe'
PARTS = PACK / 'rig' / 'parts'
BACKGROUNDS = PACK / 'backgrounds'
PROP_ROOT=ROOT/'assets/Meme_Animation_Asset_Pack/catalog'
PROP_LIB={}
FX_LIB={}
PROP_LAYOUTS = {}
if (PROP_ROOT/'library.json').is_file():
    for item in json.loads((PROP_ROOT/'library.json').read_text(encoding='utf8')).get('items',[]):
        path=(PROP_ROOT/item['file']).resolve()
        if item.get('kind') == 'fx' and path.is_relative_to(PROP_ROOT.resolve()) and path.is_file():
            FX_LIB[item['id']] = path
        if item.get('kind') == 'prop' and path.is_relative_to(PROP_ROOT.resolve()) and path.is_file():
            PROP_LIB[item['id']] = path
            if isinstance(item.get('handheld_layout'), dict):
                PROP_LAYOUTS[item['id']] = item['handheld_layout']
MS_PROPS = PACK / 'props'
if MS_PROPS.is_dir():
    for p in MS_PROPS.glob('*.png'):
        if p.stem not in PROP_LIB:PROP_LIB[p.stem]=p.resolve()
A = HERE / 'assets'
A.mkdir(parents=True, exist_ok=True)

FACES = json.loads((PACK / 'rig' / 'faces' / 'faces.json').read_text(encoding='utf-8'))
CATALOG = {i['id']: i for i in json.loads((WARD / 'wardrobe.json').read_text(encoding='utf-8'))['items']}
ACTIONS = {'walk_in': 1, 'gesture': 1, 'angry': 1, 'shock': 1, 'tremble': 1, 'press': 1, 'look_up': 1,
           'point': 2, 'lean': 2, 'ding': 0}      # name -> number of character ids it takes (ding takes a count)
# Body poses a beat can set per character; a pose lasts until changed and resets to stand on a new scene.
# Optional second value: sit -> prop id of the seat; bend/butt -> character id or left/right (bend towards it,
# point the backside at it); lie_back/lie_front -> left/right (where the head goes).
POSES = {'stand', 'sit', 'sit_ground', 'kneel', 'lie_back', 'lie_front', 'bend', 'butt', 'crawl', 'pick', 'fall', 'run'}
# Drawn pose bodies (tools/import_rig_poses.py): the rig head is put on the sprite's neck. Poses in SPRITE_ONLY
# have no rig fallback (a front-view rig cannot fake them) and need a drawing for the character's costume.
SPRITE_ONLY = {'butt', 'crawl', 'pick', 'fall', 'run'}
try:
    POSE_SPRITES = {(i['costume'], i['pose']): i for i in json.loads(
        (MS / 'assets' / 'rig' / 'poses' / 'poses.json').read_text(encoding='utf-8'))['items']}
except (OSError, ValueError, KeyError):
    POSE_SPRITES = {}
PROP_SIZES = load_prop_sizes(MS / 'assets' / 'prop_sizes.json')


def validate(script):
    """Every id must exist; returns a list of problems (empty = OK)."""
    import math
    bad = []
    faces = set(FACES['faces'])
    for k in ('title', 'payoff'):
        if not (isinstance(script.get(k), list) and len(script[k]) == 2):
            bad.append(f'{k}: cần đúng 2 dòng')
    for cid, c in script.get('cast', {}).items():
        item = CATALOG.get(c.get('costume'))
        if not item or item['kind'] != 'costume':
            bad.append(f'cast.{cid}.costume không có: {c.get("costume")}')
        for a in c.get('acc', []):
            aid = a['id'] if isinstance(a, dict) else a
            if aid not in CATALOG or CATALOG[aid]['kind'] == 'costume':
                bad.append(f'cast.{cid}.acc không có: {aid}')
        if c.get('face') not in faces:
            bad.append(f'cast.{cid}.face không có: {c.get("face")}')
        if not c.get('voice'):
            bad.append(f'cast.{cid}.voice trống')
    for sid, s in script.get('scenes', {}).items():
        if not (BACKGROUNDS / f"{s.get('bg')}.png").is_file():
            bad.append(f'scenes.{sid}.bg không có file: {s.get("bg")}')
        if not 1 <= len(s.get('cast', [])) <= 3:
            bad.append(f'scenes.{sid}.cast phải có 1-3 vai')
        for cid in s.get('cast', []):
            if cid not in script.get('cast', {}):
                bad.append(f'scenes.{sid}.cast có vai lạ: {cid}')
    for i, b in enumerate(script.get('beats', [])):
        where = f'beats[{i}]'
        scene = script.get('scenes', {}).get(b.get('scene'))
        if not scene:
            bad.append(f'{where}.scene không có: {b.get("scene")}')
            continue
        here = scene['cast']
        if 'background' in b and (not isinstance(b['background'], str)
                or b['background'] != Path(b['background']).name
                or not (BACKGROUNDS / f"{b['background']}.png").is_file()):
            bad.append(f'{where}.background không có file: {b.get("background")}')
        if b.get('who') != 'N' and b.get('who') not in here:
            bad.append(f'{where}.who phải là "N" hoặc vai có trong cảnh: {b.get("who")}')
        if b.get('who') == 'N' and b.get('focus') not in here:
            bad.append(f'{where}.focus phải là vai có trong cảnh: {b.get("focus")}')
        if not str(b.get('text', '')).strip():
            bad.append(f'{where}.text trống')
        for cid, f in b.get('emo', {}).items():
            if cid not in here or f not in faces:
                bad.append(f'{where}.emo sai: {cid}={f}')
        for a in b.get('act', []):
            if not a or a[0] not in ACTIONS:
                bad.append(f'{where}.act không hỗ trợ: {a}')
            elif a[0] == 'ding':
                if len(a) != 2 or not isinstance(a[1], int) or not 1 <= a[1] <= 6:
                    bad.append(f'{where}.act ding cần số lần 1-6: {a}')
            elif len(a) != 1 + ACTIONS[a[0]] or any(x not in here for x in a[1:]):
                bad.append(f'{where}.act {a[0]} cần {ACTIONS[a[0]]} vai có trong cảnh: {a}')
        for cid, spec in (b.get('pose') or {}).items():
            kind, arg = (spec, None) if isinstance(spec, str) else (spec + [None])[:2] if isinstance(spec, list) and 1 <= len(spec) <= 2 else (None, None)
            if cid not in here or kind not in POSES:
                bad.append(f'{where}.pose sai: {cid}={spec}')
            elif kind == 'sit' and arg is not None and arg not in script.get('props', {}):
                bad.append(f'{where}.pose sit: ghế phải là id trong props: {arg}')
            elif kind in SPRITE_ONLY and (script['cast'][cid]['costume'], kind) not in POSE_SPRITES:
                bad.append(f'{where}.pose {kind}: chưa có hình dáng "{kind}" cho trang phục '
                           f'{script["cast"][cid]["costume"]} (chạy: python tools/make_pose_sheet.py --missing <thư mục tập>)')
            elif kind in ('bend', 'butt', 'crawl', 'pick', 'run', 'kneel', 'fall') and arg is not None and arg not in here and arg not in ('left', 'right'):
                bad.append(f'{where}.pose {kind}: hướng phải là vai trong cảnh hoặc left/right: {arg}')
            elif kind in ('lie_back', 'lie_front') and arg not in (None, 'left', 'right'):
                bad.append(f'{where}.pose {kind}: đầu quay left hoặc right: {arg}')
            elif kind in ('stand', 'sit_ground') and arg is not None:
                bad.append(f'{where}.pose {kind} không nhận tham số: {spec}')
        p = b.get('punch')
        if p and (p.get('who') not in here or p.get('face') not in faces):
            bad.append(f'{where}.punch sai: {p}')
    if script.get('props') or any(isinstance(b,dict) and b.get('notes') for b in script.get('beats',[])):bad.extend(validate_props(script,PROP_LIB))
    for beat in script.get('beats',[]):
        for key in ('pause_before','pause_after','reaction_seconds'):
            value=beat.get(key,0)
            if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=2:bad.append('Invalid comic pause')
    bad.extend(validate_cues(script, faces, POSE_SPRITES, PROP_SIZES))
    bad.extend(validate_staging(script))
    if any(b.get('fx') for b in script.get('beats', [])):
        bad.extend(validate_effects(script, FX_LIB))
    return bad


if '--check' in sys.argv:
    target = HERE / 'script.json'
    problems = validate(json.loads(target.read_text(encoding='utf-8')))
    sys.stdout.reconfigure(encoding='utf-8')
    print('\n'.join(problems) if problems else f'OK: {target.name} hợp lệ')
    raise SystemExit(1 if problems else 0)

SCRIPT = json.loads((HERE / 'script.json').read_text(encoding='utf-8'))
CUES = SCRIPT.get('compiler_version') == CUE_VERSION
_problems = validate(SCRIPT)
if _problems:
    fail('script.json lỗi:\n' + '\n'.join(_problems))

def voices_match(script, rows):
    """Verify the requested source and measured WAV without loading the speech runtime."""
    if not isinstance(rows, list) or len(rows) != len(script['beats']):
        return False
    try:
        speed = float(script.get('speed', 1.0))
        for n, (row, beat) in enumerate(zip(rows, script['beats'])):
            who = beat['who']
            vid = script['narrator_voice'] if who == 'N' else script['cast'][who]['voice']
            if (row['n'] != n or row['who'] != who or row['text'] != beat['text']
                    or row['voice'] != vid or row['resolved_voice']['id'] != vid
                    or row['file'] != f'assets/voice/{n:02}_{who}.wav'):
                return False
            payload = {'t': beat['text'], 'v': row['resolved_voice']}
            if speed != 1.0:
                payload['s'] = speed
            ident = hashlib.sha256(json.dumps(payload,
                                               sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            wav = HERE / row['file']
            if (row['source_id'] != ident or wav.with_suffix('.id').read_text() != ident
                    or hashlib.sha256(wav.read_bytes()).hexdigest() != row['wav_sha256']):
                return False
    except (KeyError, TypeError, OSError):
        return False
    return True


try:
    VOICE = json.loads((HERE / 'voice.json').read_text(encoding='utf-8'))
except (OSError, ValueError):
    fail('voice.json thiếu hoặc lỗi: chạy lại engine/make_voice.py')
if not voices_match(SCRIPT, VOICE):
    fail('voice.json không khớp script.json: chạy lại engine/make_voice.py')
HEAD_SCALE, HEAD_CHIN, HEADS = 0.6372, FACES['head']['chin'], list(FACES['faces'])
NECK, SHOULDER_L, SHOULDER_R = (3, -52), (-29, -52), (31, -52)
RIGHT_HAND_GRIP = {'hang': (2, 49), 'palm': (42, 23), 'point': (43, 23)}

# ---- layout (1080x1920): title band, story window, payoff band
WIN_X, WIN_Y, WIN_W, WIN_H = 0, 300, 1080, 960
WORLD_W, WORLD_H = 1600, 1037               # stage coordinates; wide shot shows all of it
K0 = max(WIN_W / WORLD_W, WIN_H / WORLD_H)
S = 2.6                                     # rig units -> stage px
HIP_Y = 760                                 # hip line on stage
GROUND_UNITS = 52.6                         # soles below the hip, rig units (legs 0.72 x 113 px - 40 px offset)
MARKS = {1: [800], 2: [560, 1040], 3: [430, 800, 1170]}
SHOTS = {'wide': (None, 1.0), 'medium': (-150, 1.45), 'close': (-250, 2.2)}
START = float(SCRIPT.get('start', 0.15 if SCRIPT.get('speed', 1.0) != 1.0 else 0.3))
GAP = float(SCRIPT.get('gap', 0.12 if SCRIPT.get('speed', 1.0) != 1.0 else 0.3))
REACT = float(SCRIPT.get('react', 0.45 if SCRIPT.get('speed', 1.0) != 1.0 else 0.8))
TAIL = float(SCRIPT.get('tail', 0.6 if SCRIPT.get('speed', 1.0) != 1.0 else 1.0))
FPS = 30


def copy(src, name):
    shutil.copyfile(src, A / name)
    return f'assets/{name}'


# ------------------------------------------------------------------ timing
BEATS, cursor = [], START
for i, (beat, v) in enumerate(zip(SCRIPT['beats'], VOICE)):
    cursor+=float(beat.get('pause_before',0))
    b = {**beat, 'i': i, 'file': v['file'], 'dur': v['duration'], 'start': cursor, 'end': cursor + v['duration']}
    cursor = b['end'] + GAP + float(beat.get('pause_after',0))
    if beat.get('punch'):
        b['react'] = (b['end'] + 0.05, b['end'] + 0.05 + float(beat.get('reaction_seconds',REACT)))
        cursor = b['react'][1] + 0.1 + float(beat.get('pause_after',0))
    BEATS.append(b)
payoff_start = BEATS[-1]['end']
D = round(max(cursor + TAIL, payoff_start + 1.4), 2)
for i, beat in enumerate(BEATS):
    beat['display_end'] = BEATS[i+1]['start'] if i+1 < len(BEATS) else D
try:
    VISUAL_BEATS = expand_beats(BEATS, enabled=CUES)
except ValueError as error:
    fail(str(error))
prop_states = {}
previous_scene = None
for i, beat in enumerate(VISUAL_BEATS):
    if beat['scene'] != previous_scene:
        prop_states = {pid: state for pid, state in prop_states.items() if state['placement'] == 'table'}
        previous_scene = beat['scene']
    beat['_before_props'] = dict(prop_states)
    for pid, value in beat.get('props', {}).items():
        state = dict(value)
        prop_states.pop(pid, None)
        if state['placement'] == 'hidden':
            continue
        if state['placement'] == 'table':
            state['_location'] = SCRIPT['scenes'][beat['scene']]['bg']
        else:
            prop_states = {key: old for key, old in prop_states.items()
                           if old['placement'] != 'held' or old.get('owner') != state.get('owner')}
        prop_states[pid] = state
    beat['_prop_states'] = dict(prop_states)
SCENE_ORDER, _seen = [], {}
_background, _background_scene = None, None
for b in VISUAL_BEATS:
    if b['scene'] != _background_scene:
        _background = SCRIPT['scenes'][b['scene']]['bg']
        _background_scene = b['scene']
    _background = b.get('background', _background)
    if not SCENE_ORDER or SCENE_ORDER[-1]['scene'] != b['scene'] or SCENE_ORDER[-1]['background'] != _background:
        _seen[b['scene']] = _seen.get(b['scene'], 0) + 1
        # Instance ids must not collide with a real scene named e.g. room_2
        # when the story returns to room for a second time.
        sid = f'block_{len(SCENE_ORDER):04}'
        same_scene = bool(SCENE_ORDER and SCENE_ORDER[-1]['scene'] == b['scene'])
        SCENE_ORDER.append({'id': sid, 'scene': b['scene'], 'location':SCRIPT['scenes'][b['scene']]['bg'],
                            'background': _background, 'continues': same_scene,
                            'start': 0.0 if not SCENE_ORDER else b['start'] - (0 if same_scene else 0.15), 'beats': []})
    SCENE_ORDER[-1]['beats'].append(b)
for n, sc in enumerate(SCENE_ORDER):
    sc['end'] = SCENE_ORDER[n + 1]['start'] if n + 1 < len(SCENE_ORDER) else D

# ------------------------------------------------------------------ blocking
for sc in SCENE_ORDER:
    cast = SCRIPT['scenes'][sc['scene']]['cast']
    sc['x'] = dict(zip(cast, MARKS[len(cast)]))
    sc['enters'] = {a[1]: b['start'] for b in sc['beats'] for a in b.get('act', []) if a[0] == 'walk_in'}


def inst(sc, cid):
    return f"{sc['id']}_{cid}"


# ------------------------------------------------------------------ character DOM
def head_box(p, size, offset=None):
    offset = offset or {}
    dx = float(offset.get('dx', 0))
    dy = float(offset.get('dy', 0))
    scale_mul = float(offset.get('scale', 1.0))
    rot_add = float(offset.get('rotation', 0))
    k = p['scale'] * scale_mul
    w, h = size
    ax, ay = p['anchor'][0] * k, p['anchor'][1] * k
    left, top = p['at'][0] + dx - HEAD_CHIN[0] - ax, p['at'][1] + dy - HEAD_CHIN[1] - ay
    rot = p.get('rotation', 0) + rot_add
    turn = f'; transform:rotate({rot}deg); transform-origin:{ax:.2f}px {ay:.2f}px' if rot else ''
    return f'left:{left:.2f}px; top:{top:.2f}px; width:{w * k:.2f}px; height:{h * k:.2f}px{turn}'


def placed(item, offset=None):
    offset = offset or {}
    dx = float(offset.get('dx', 0))
    dy = float(offset.get('dy', 0))
    scale_mul = float(offset.get('scale', 1.0))
    k = item['scale'] * scale_mul
    w, h = item['size']
    return (f"left:{item['place'][0] + dx - item['anchor'][0] * k:.2f}px; top:{item['place'][1] + dy - item['anchor'][1] * k:.2f}px; "
            f"width:{w * k:.2f}px; height:{h * k:.2f}px")


def character(sc, cid):
    I = inst(sc, cid)
    held_props = prop_layer(SCRIPT.get('props', {}), sc, PROP_LIB, copy, owner=cid, asset_layouts=PROP_LAYOUTS, sizes=PROP_SIZES)
    # A drawn body hides armR, so its hand attachment must be outside that joint.
    sprite_props = held_props.replace(f'{sc["id"]}_prop_', f'{sc["id"]}_sprite_prop_') if CUES else ''
    sprite_grip = (f'<div id="{I}_sprite_grip" class="joint" style="opacity:0">{sprite_props}</div>' if CUES else '')
    grip_x, grip_y = RIGHT_HAND_GRIP['hang']
    card = SCRIPT['cast'][cid]
    costume = CATALOG[card['costume']]
    dress = costume['hides_legs']
    p = {n: copy(PARTS / f'component_{n:03}.png', f'p{n:03}.png') for n in (17, 22, 25, 40, 41, 55)}
    chin = f'left:{-HEAD_CHIN[0]}px; top:{-HEAD_CHIN[1]}px'
    heads = [f'<img src="{copy(PACK / "rig" / "faces" / "head_base.png", "head_base.png")}" alt="" style="{chin}" />']
    c_offset = card.get('costume_offset', {})
    acc_items = card.get('acc', [])
    face_items = []
    body_acc_items = []
    for a in acc_items:
        aid = a['id'] if isinstance(a, dict) else a
        if aid not in CATALOG:
            continue
        item = CATALOG[aid]
        off = a if isinstance(a, dict) else card.get('acc_offsets', {}).get(aid, {})
        if item['kind'] == 'face':
            face_items.append((item, off))
        else:
            body_acc_items.append((item, off, aid))
    faces_html = []
    for name in HEADS:
        fd = FACES['faces'][name]
        src = copy(PACK / 'rig' / 'faces' / fd['file_nomouth'], f'face_{name}_nomouth.png')
        msrc = copy(PACK / 'rig' / 'faces' / fd['mouth_file'], f'mouth_{name}.png')
        px, py = fd['mouth_pivot']
        inner = [f'<img src="{src}" alt="" style="{chin}" />',
                 f'<div id="{I}_m_{name}" class="joint" style="left:{px - HEAD_CHIN[0]:.2f}px; top:{py - HEAD_CHIN[1]:.2f}px">'
                 f'<img src="{msrc}" alt="" style="left:{-px:.2f}px; top:{-py:.2f}px" /></div>']
        for item, off in face_items:
            inner.append(f'<img src="{copy(WARD / item["file"], "w_" + item["id"] + ".png")}" alt="" '
                         f'style="{head_box(item["per_face"][name], item["size"], off)}" />')
        faces_html.append(f'<div id="{I}_h_{name}" class="joint" style="opacity:{1 if name == card["face"] else 0}">'
                          + ''.join(inner) + '</div>')
    # Lying face down hides the faces: the blank base head plus hair reads as the back of the head.
    heads.append(f'<div id="{I}_faces" class="joint">' + ''.join(faces_html) + '</div>')
    for item, off, aid in body_acc_items:
        heads.append(f'<img src="{copy(WARD / item["file"], "w_" + aid + ".png")}" alt="" style="{head_box(item, item["size"], off)}" />')
    legs = '' if dress else (
        f'<div id="{I}_legs" class="joint"><div class="limb legsize">'
        f'<img id="{I}_leg0" src="{p[40]}" alt="" style="left:-66.5px; top:-40px" />'
        f'<img id="{I}_leg1" src="{p[41]}" alt="" style="left:-66px; top:-40px; opacity:0" />'
        f'<div class="flip"><img id="{I}_leg2" src="{p[41]}" alt="" style="left:-66px; top:-40px; opacity:0" /></div>'
        f'</div></div>')
    seats = ''.join(seat_html(I, pid, POSE_SPRITES.get((card['costume'], 'sit')) if (card['costume'], 'sit') in sc.get('sprites', {}).get(cid, ()) else None)
                    for pid in sorted(sc.get('seats', {}).get(cid, ())))
    sprites = ''.join(sprite_html(I, POSE_SPRITES[key]) for key in sorted(sc.get('sprites', {}).get(cid, ())))
    effects = effect_layer(sc, cid, BEATS, FX_LIB, copy, js, sfx)
    stage_back = ''.join(sc.get('_stage_back', {}).get(cid, []))
    stage_front = ''.join(sc.get('_stage_front', {}).get(cid, []))
    staged = any(b.get('stage') for b in BEATS)
    stage_open = f'<div id="{I}_stage_pose" class="joint">' if staged else ''
    stage_close = '</div>' if staged else ''
    return f'''
          <div id="{I}" class="joint" style="left:{sc['x'][cid]}px; top:{HIP_Y}px"><div class="joint unit">
            <img id="{I}_shadow" src="{p[55]}" alt="" style="position:absolute; left:-60px; top:{30 if dress else 36}px; width:120px; height:31px; opacity:.35" />{seats}
            {stage_back}{stage_open}<div id="{I}_pose" class="joint">{legs}{sprites}{sprite_grip}{effects}
            <div id="{I}_torso" class="joint">
            <div id="{I}_body" class="joint">
              <div id="{I}_armL" class="joint" style="left:{SHOULDER_L[0]}px; top:{SHOULDER_L[1]}px"><div class="limb armsize">
                <div class="flip"><img id="{I}_armL_hang" src="{p[17]}" alt="" style="left:-19px; top:-10px" /></div>
                <img id="{I}_armL_point" src="{p[22]}" alt="" style="left:-114px; top:-9px; opacity:0" /></div></div>
              <div id="{I}_armR" class="joint" style="left:{SHOULDER_R[0]}px; top:{SHOULDER_R[1]}px"><div class="limb armsize">
                <img id="{I}_armR_hang" src="{p[17]}" alt="" style="left:-19px; top:-10px" />
                <div class="flip"><img id="{I}_armR_palm" src="{p[25]}" alt="" style="left:-103px; top:-8px; opacity:0" />
                <img id="{I}_armR_point" src="{p[22]}" alt="" style="left:-114px; top:-9px; opacity:0" /></div></div>
                <div id="{I}_grip" class="joint" style="left:{grip_x}px;top:{grip_y}px">{held_props}</div></div>
              <img id="{I}_costume" src="{copy(WARD / costume['file'], 'w_' + card['costume'] + '.png')}" alt="" style="{placed(costume, c_offset)}" />
              <div id="{I}_headpos" class="joint" style="left:{NECK[0]}px; top:{NECK[1]}px"><div id="{I}_neck" class="joint"><div class="limb headsize">
                {''.join(heads)}
              </div></div></div>
            </div>
            </div></div>{stage_close}{stage_front}
          </div></div>'''


SEAT_WIDTH_UNITS = 74    # a stool/chair is a bit wider than the hips; its top hides behind the torso (rig units)


def sprite_html(I, item):
    """A drawn pose body, standing on the floor and centred on the character's mark (hidden until used)."""
    k = item['scale']
    w, h = item['size']
    src = copy(PACK / 'rig' / 'poses' / item['file'], f"pose_{item['costume']}_{item['pose']}.png")
    return (f'<div id="{I}_spr_{item["pose"]}" class="joint" style="opacity:0">'
            f'<img src="{src}" alt="" style="left:{-w / 2 * k:.2f}px; top:{GROUND_UNITS - item["ground"] * k:.2f}px; '
            f'width:{w * k:.2f}px; height:{h * k:.2f}px" /></div>')


def sprite_neck(item, side):
    """(x, y, rotation) that moves the head from the rig neck onto the sprite's neck; side -1 = mirrored."""
    k = item['scale']
    x = (item['neck'][0] - item['size'][0] / 2) * k * side
    # neck already marks the chin's attachment on the body. A separate screen-y
    # lift detaches a rotated head from its collar (38 rig units for lie_back).
    y = GROUND_UNITS - (item['ground'] - item['neck'][1]) * k
    return round(x - NECK[0], 2), round(y - NECK[1], 2), item['head_rotation'] * side


def seat_html(I, pid, sprite=None):
    """A stool/chair under a sitting character: real width, cut to seat height, behind the legs. With a drawn
    sitting body the seat fills the gap from the sprite's seat point down to the floor."""
    asset = SCRIPT['props'][pid].get('asset')
    if asset not in PROP_LIB:
        return ''
    from PIL import Image
    with Image.open(PROP_LIB[asset]) as im:
        bounds = im.convert('RGBA').getchannel('A').point(lambda v: 255 if v > 16 else 0).getbbox() or (0, 0, *im.size)
        width, height = im.size
    left, top, right, bottom = bounds
    k = SEAT_WIDTH_UNITS / (right - left)
    cx = 0.0
    if sprite and sprite.get('seat'):
        sk = sprite['scale']
        seat_y = GROUND_UNITS - (sprite['ground'] - sprite['seat'][1]) * sk
        k = (GROUND_UNITS - seat_y) / (bottom - top)
        cx = (sprite['seat'][0] - sprite['size'][0] / 2) * sk
    src = copy(PROP_LIB[asset], 'prop_' + asset + '.png')
    return (f'<img id="{I}_seat_{pid}" src="{src}" alt="" style="position:absolute; opacity:0; '
            f'left:{cx - (left + right) / 2 * k:.2f}px; top:{GROUND_UNITS - bottom * k:.2f}px; '
            f'width:{width * k:.2f}px; height:{height * k:.2f}px" />')


# ------------------------------------------------------------------ actions -> seek-safe GSAP
js, sfx = [], []
L = '...later'


def t_(v):
    return f'{v:.3f}'


def face(I, name, t):
    js.append(f'tl.set({json.dumps(["#" + I + "_h_" + h for h in HEADS])}, {{ opacity: 0 }}, {t_(t)}); '
              f'tl.set("#{I}_h_{name}", {{ opacity: 1 }}, {t_(t)});')


def arm(I, side, variant, t):
    ids = ['hang', 'point'] if side == 'L' else ['hang', 'palm', 'point']
    js.append(f'tl.set({json.dumps(["#" + I + "_arm" + side + "_" + v for v in ids])}, {{ opacity: 0 }}, {t_(t)}); '
              f'tl.set("#{I}_arm{side}_{variant}", {{ opacity: 1 }}, {t_(t)});')
    if side == 'R':
        x, y = RIGHT_HAND_GRIP[variant]
        js.append(f'tl.set("#{I}_grip", {{ left: {x}, top: {y} }}, {t_(t)});')


def yoyo(sel, prop, a, b, period, t0, t1, ease='sine.inOut'):
    n = max(1, int((t1 - t0) / period) // 2 * 2 - 1)
    js.append(f'tl.fromTo("{sel}", {{ {prop}: {a} }}, {{ {prop}: {b}, duration: {period}, ease: "{ease}", yoyo: true, repeat: {n}, {L} }}, {t_(t0)});')


def talk(I, t0, t1):
    yoyo(f'#{I}_neck', 'rotation', 0, 4, 0.18, t0, t1)
    yoyo(f'#{I}_body', 'y', 0, -2.5, 0.18, t0, t1)


def gesture(I, t0, t1):
    arm(I, 'R', 'palm', t0)
    yoyo(f'#{I}_armR', 'rotation', -20, 12, 0.4, t0, t1)
    arm(I, 'R', 'hang', t1)
    js.append(f'tl.set("#{I}_armR", {{ rotation: 0 }}, {t_(t1)});')


def point(I, t0, t1, right):
    side, lean = ('R', 5) if right else ('L', -5)
    arm(I, side, 'point', t0)
    js.append(f'tl.fromTo("#{I}_arm{side}", {{ rotation: {-45 if right else 45} }}, {{ rotation: 0, duration: 0.3, ease: "back.out(2.5)", {L} }}, {t_(t0)});')
    js.append(f'tl.fromTo("#{I}_body", {{ rotation: 0 }}, {{ rotation: {lean}, duration: 0.3, ease: "power2.out", {L} }}, {t_(t0)});')
    js.append(f'tl.to("#{I}_body", {{ rotation: 0, duration: 0.2 }}, {t_(t1 - 0.2)});')
    arm(I, side, 'hang', t1)
    js.append(f'tl.set("#{I}_arm{side}", {{ rotation: 0 }}, {t_(t1)});')
    sfx.append(('whoosh', t0, 0.8))


def walk(I, t0, t1, x0):
    js.append(f'tl.fromTo("#{I}", {{ x: {x0} }}, {{ x: 0, duration: {t_(t1 - t0)}, ease: "power1.out", {L} }}, {t_(t0)});')
    legs = json.dumps([f'#{I}_leg0', f'#{I}_leg1', f'#{I}_leg2'])
    steps = int((t1 - t0) / 0.1)
    for k in range(steps):
        js.append(f'tl.set({legs}, {{ opacity: 0 }}, {t_(t0 + k * 0.1)}); tl.set("#{I}_{("leg0", "leg1", "leg0", "leg2")[k % 4]}", {{ opacity: 1 }}, {t_(t0 + k * 0.1)});')
    js.append(f'tl.set({legs}, {{ opacity: 0 }}, {t_(t1)}); tl.set("#{I}_leg0", {{ opacity: 1 }}, {t_(t1)});')
    yoyo(f'#{I}_body', 'y', 0, -5, 0.1, t0, t1, 'sine.out')
    js.append(f'tl.set(["#{I}_armL", "#{I}_armR"], {{ rotation: 0 }}, {t_(t1)});')
    sfx.append(('whoosh', t0, 0.9))


def shock(I, t, hold):
    face(I, 'soc', t)
    js.append(f'tl.fromTo("#{I}_neck", {{ y: 0, scale: 1 }}, {{ y: -8, scale: 1.12, duration: 0.25, ease: "back.out(3)", {L} }}, {t_(t)});')
    js.append(f'tl.fromTo("#{I}_armL", {{ rotation: 0 }}, {{ rotation: 35, duration: 0.2, ease: "back.out(3)", {L} }}, {t_(t)});')
    js.append(f'tl.fromTo("#{I}_armR", {{ rotation: 0 }}, {{ rotation: -35, duration: 0.2, ease: "back.out(3)", {L} }}, {t_(t)});')
    js.append(f'tl.to("#{I}_neck", {{ y: 0, scale: 1, duration: 0.2 }}, {t_(t + hold)});')
    js.append(f'tl.to(["#{I}_armL", "#{I}_armR"], {{ rotation: 0, duration: 0.2 }}, {t_(t + hold)});')
    sfx.append(('impact', t, 1.0))


def angry(I, t, dur=0.6):
    yoyo(f'#{I}_neck', 'rotation', -9, 9, 0.08, t, t + dur, 'none')
    js.append(f'tl.set("#{I}_neck", {{ rotation: 0 }}, {t_(t + dur)});')
    sfx.append(('impact', t, 0.6))


def tremble(I, t0, t1):
    yoyo(f'#{I}_body', 'x', -3, 3, 0.05, t0, t1, 'none')
    js.append(f'tl.set("#{I}_body", {{ x: 0 }}, {t_(t1)});')
    sfx.append(('impact', t0, 0.8))


def lean(I, t0, t1, right):
    js.append(f'tl.fromTo("#{I}_body", {{ rotation: 0, x: 0 }}, {{ rotation: {8 if right else -8}, x: {25 if right else -25}, duration: 0.25, ease: "power2.out", {L} }}, {t_(t0)});')
    js.append(f'tl.to("#{I}_body", {{ rotation: 0, x: 0, duration: 0.25 }}, {t_(t1)});')


def press(I, t0, t1, right):
    side = 'R' if right else 'L'
    arm(I, side, 'point', t0)
    yoyo(f'#{I}_arm{side}', 'rotation', 0, -12 if right else 12, 0.11, t0, t1, 'power1.inOut')
    arm(I, side, 'hang', t1)
    js.append(f'tl.set("#{I}_arm{side}", {{ rotation: 0 }}, {t_(t1)});')
    k = t0
    while k < t1 - 0.1:
        sfx.append(('click', k, 1.8))
        k += 0.22


def look_up(I, t0, t1):
    js.append(f'tl.fromTo("#{I}_neck", {{ rotation: 0, y: 0 }}, {{ rotation: -7, y: -4, duration: 0.4, ease: "power2.out", {L} }}, {t_(t0)});')
    js.append(f'tl.to("#{I}_neck", {{ rotation: 0, y: 0, duration: 0.3 }}, {t_(t1)});')


def cry(I, t0, t1):
    js.append(f'tl.fromTo("#{I}_neck", {{ rotation: 0, y: 0 }}, {{ rotation: -10, y: 3, duration: 0.5, ease: "power2.out", {L} }}, {t_(t0)});')
    js.append(f'tl.to("#{I}_neck", {{ rotation: 0, y: 0, duration: 0.2 }}, {t_(t1)});')


def mouth_track(path):
    with wave.open(str(path)) as w:
        rate, ch = w.getframerate(), w.getnchannels()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(float)
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    hop = rate // FPS
    rms = np.array([np.sqrt(np.mean(data[i:i + hop] ** 2)) + 1e-9 for i in range(0, len(data) - hop + 1, hop)])
    db = np.convolve(20 * np.log10(rms / 32768), np.ones(2) / 2, mode='same')
    level = np.clip((db - (np.percentile(db, 95) - 24)) / 24, 0, 1)
    out, last, held = [], None, 0
    for v in level:
        s = 0.35 if v < 0.3 else 0.65 if v < 0.7 else 1.0
        if last is not None and s != last and held < 2:
            s = last
        held = held + 1 if s == last else 1
        out.append(s)
        last = s
    out[-1] = 0.35
    return out


def lipsync(I, path, t0):
    mouths = json.dumps([f'#{I}_m_{h}' for h in HEADS])
    prev = None
    track = mouth_track(HERE / path)
    for k, s in enumerate(track):
        if s != prev:
            js.append(f'tl.set({mouths}, {{ scaleY: {s} }}, {t_(t0 + k / FPS)});')
            prev = s
    js.append(f'tl.set({mouths}, {{ scaleY: 1 }}, {t_(t0 + len(track) / FPS + 0.05)});')


# ------------------------------------------------------------------ camera
CAM = []        # (scene, t, shot, subject)


def cam_values(sc, shot, subj, push=1.0):
    aim, zoom = SHOTS[shot]
    if aim is not None:
        aim += sc.get('cam_drop', {}).get(subj, 0)      # lying/sitting subjects sit lower in frame
    zoom *= push
    if shot == 'wide':
        cx, cy = WORLD_W / 2, WORLD_H / 2
    else:
        cx, cy = sc['x'][subj], HIP_Y + aim
    k = K0 * zoom
    vw, vh = WIN_W / k, WIN_H / k
    cx = min(max(cx, vw / 2), WORLD_W - vw / 2)
    cy = min(max(cy, vh / 2), WORLD_H - vh / 2)
    return round(WIN_W / 2 - cx * k, 2), round(WIN_H / 2 - cy * k, 2), round(k, 5)


def shot(sc, t0, t1, kind, subj):
    x0, y0, k0 = cam_values(sc, kind, subj)
    x1, y1, k1 = cam_values(sc, kind, subj, 1 if CUES else 1.05)
    js.append(f'tl.fromTo("#{sc["id"]}_world", {{ x: {x0}, y: {y0}, scale: {k0} }}, '
              f'{{ x: {x1}, y: {y1}, scale: {k1}, duration: {t_(max(0.2, t1 - t0))}, ease: "none", {L} }}, {t_(t0)});')
    CAM.append((sc['id'], round(t0, 2), kind, subj))


def shake(sc, t, amp=14):
    js.append(f'tl.fromTo("#{sc["id"]}_shake", {{ x: 0, y: 0 }}, {{ keyframes: [{{ x: {-amp}, y: 5 }}, {{ x: {amp}, y: -6 }}, '
              f'{{ x: {-amp // 2}, y: 3 }}, {{ x: {amp // 3}, y: -2 }}, {{ x: 0, y: 0 }}], duration: 0.45, ease: "none", {L} }}, {t_(t)});')


STAND = {'px': 0, 'py': 0, 'pr': 0, 'ls': 1, 'lx': 1, 'tr': 0, 'fo': 1, 'sx': 1}


def pose_spec(spec):
    return (spec, None) if isinstance(spec, str) else tuple((list(spec) + [None])[:2])


def towards(sc, cid, target):
    """+1 = to the right of the character, -1 = left; default faces the middle of the stage."""
    if target in ('left', 'right'):
        return -1 if target == 'left' else 1
    if target in sc['x'] and target != cid:
        return 1 if sc['x'][target] > sc['x'][cid] else -1
    return 1 if sc['x'][cid] < WORLD_W / 2 else -1


def sprite_for(sc, cid, kind):
    item = POSE_SPRITES.get((SCRIPT['cast'][cid]['costume'], kind))
    return item if kind != 'stand' and kind != 'bend' else None


def sprite_side(sc, cid, kind, arg):
    """1 = draw as made, -1 = mirrored. Drawings face right; butt has its backside on the left; lie_back has
    its head on the left and lie_front on the right."""
    if kind == 'butt':
        return 1 if towards(sc, cid, arg) < 0 else -1
    if kind == 'lie_back':
        return -1 if arg == 'right' else 1
    if kind == 'lie_front':
        return -1 if arg == 'left' else 1
    if kind in ('sit_ground', 'fall') and arg is None:
        return 1
    return towards(sc, cid, arg)


def pose_values(sc, cid, kind, arg):
    """Pose -> transforms in rig units (origin = hip). px/py/pr move the whole figure, ls/lx squash the
    legs (knees bent), tr bends the torso at the hip, fo shows/hides the face, sx stretches the shadow.
    Poses with a drawn body keep the rig untransformed (the sprite replaces it)."""
    v = dict(STAND)
    item = sprite_for(sc, cid, kind)
    if item:
        v.update(fo=1 if item['face'] else 0, sx=1.0 + 0.004 * item['size'][0] * item['scale'] / 1.2)
        return v
    if kind == 'sit':
        v.update(py=GROUND_UNITS * 0.55, ls=0.45, lx=1.2)
    elif kind == 'sit_ground':
        v.update(py=GROUND_UNITS * 0.8, ls=0.2, lx=1.25)
    elif kind == 'kneel':
        v.update(py=GROUND_UNITS * 0.5, ls=0.5)
    elif kind in ('lie_back', 'lie_front'):
        d = -1 if arg == 'right' else 1                    # 1: head to the left
        v.update(pr=-90 * d, px=50 * d, py=LIE_DROP, sx=2.2, fo=0 if kind == 'lie_front' else 1)
    elif kind == 'bend':
        v.update(tr=55 * towards(sc, cid, arg))
    return v


def apply_sprite(sc, cid, old, new, t, legs):
    """Swap between the rig body and drawn pose bodies: hide/show parts, move the head onto the new neck."""
    I = inst(sc, cid)
    old_item, new_item = sprite_for(sc, cid, old[0]), sprite_for(sc, cid, new[0])
    if old_item is None and new_item is None:
        return
    rig = [f'#{I}_armL', f'#{I}_armR', f'#{I}_costume'] + ([f'#{I}_legs'] if legs else [])
    if old_item:
        js.append(f'tl.set("#{I}_spr_{old[0]}", {{ opacity: 0 }}, {t_(t)});')
    if new_item:
        sc.setdefault('sprites', {}).setdefault(cid, set()).add((SCRIPT['cast'][cid]['costume'], new[0]))
        side = sprite_side(sc, cid, *new)
        if CUES:
            # Sprite neck/hand coordinates already include mirroring. A previous
            # partner-facing rig must not mirror its head a second time.
            js.append(f'tl.set("#{I}_body", {{ scaleX: 1 }}, {t_(t)});')
        if CUES and new_item.get('hand_r'):
            hx, hy = new_item['hand_r']
            hx = (hx - new_item['size'][0] / 2) * new_item['scale'] * side
            hy = GROUND_UNITS - (new_item['ground'] - hy) * new_item['scale']
            js.append(f'tl.set("#{I}_sprite_grip", {{ opacity: 1, left: {hx:.3f}, top: {hy:.3f} }}, {t_(t)});')
        x, y, r = sprite_neck(new_item, side)
        js.append(f'tl.set({json.dumps(rig)}, {{ opacity: 0 }}, {t_(t)}); '
                  f'tl.set("#{I}_spr_{new[0]}", {{ opacity: 1, scaleX: {side} }}, {t_(t)}); '
                  f'tl.set("#{I}_headpos", {{ x: {x}, y: {y}, rotation: {r} }}, {t_(t)});')
        # a quick squash-and-settle sells the instant change of drawing
        js.append(f'tl.fromTo("#{I}_pose", {{ scaleY: 0.92, scaleX: 1.05 }}, {{ scaleY: 1, scaleX: 1, duration: 0.25, ease: "back.out(3)", {L} }}, {t_(t)});')
    else:
        if CUES:
            js.append(f'tl.set("#{I}_sprite_grip", {{ opacity: 0 }}, {t_(t)});')
        js.append(f'tl.set({json.dumps(rig)}, {{ opacity: 1 }}, {t_(t)}); '
                  f'tl.set("#{I}_headpos", {{ x: 0, y: 0, rotation: 0 }}, {t_(t)});')


def apply_pose(sc, cid, old, new, t, legs):
    I = inst(sc, cid)
    a, b = old, new
    js.append(f'tl.fromTo("#{I}_pose", {{ x: {a["px"]}, y: {a["py"]}, rotation: {a["pr"]} }}, '
              f'{{ x: {b["px"]}, y: {b["py"]}, rotation: {b["pr"]}, duration: 0.35, ease: "power2.inOut", {L} }}, {t_(t)});')
    js.append(f'tl.fromTo("#{I}_torso", {{ rotation: {a["tr"]} }}, {{ rotation: {b["tr"]}, duration: 0.35, ease: "power2.inOut", {L} }}, {t_(t)});')
    js.append(f'tl.fromTo("#{I}_shadow", {{ scaleX: {a["sx"]} }}, {{ scaleX: {b["sx"]}, duration: 0.35, {L} }}, {t_(t)});')
    if legs:
        js.append(f'tl.fromTo("#{I}_legs", {{ scaleY: {a["ls"]}, scaleX: {a["lx"]} }}, '
                  f'{{ scaleY: {b["ls"]}, scaleX: {b["lx"]}, duration: 0.35, ease: "power2.inOut", {L} }}, {t_(t)});')
    js.append(f'tl.set("#{I}_faces", {{ opacity: {b["fo"]} }}, {t_(t + 0.17)});')


LIE_DROP = 10            # lying: hip drop so the side of the body rests on the floor (rig units)
CAM_DROP = {'lie_back': 230, 'lie_front': 230, 'sit_ground': 130, 'butt': 130, 'kneel': 90, 'sit': 80, 'bend': 80,
            'crawl': 150, 'pick': 110, 'fall': 170}
STRONG = {'soc', 'gian', 'khoc'}
BIG_ACTS = {'shock', 'tremble', 'angry', 'press'}


def cue_hand(sc, cid, facing, variant, t):
    """Two clear contact poses using the existing flat rig, mirrored toward its partner."""
    I = inst(sc, cid)
    sc.setdefault('_facing', {})[cid] = facing
    js.append(f'tl.set("#{I}_body", {{ scaleX: {facing} }}, {t_(t)});')
    arm(I, 'R', variant, t)
    js.append(f'tl.set("#{I}_armR", {{ rotation: 0 }}, {t_(t)});')


def cue_move(sc, cid, x, t0, t1):
    I = inst(sc, cid)
    old = sc.setdefault('_offsets', {}).get(cid, 0)
    js.append(f'tl.fromTo("#{I}", {{ x: {old:.3f} }}, {{ x: {x:.3f}, duration: {t1-t0:.3f}, ease: "power1.inOut", {L} }}, {t_(t0)});')
    if abs(x-old) > 5:
        yoyo(f'#{I}_body', 'y', 0, -2, .09, t0, t1)
    sc['_offsets'][cid] = x


def direct_cue(sc, beat, poses):
    """Compile one contact, then its consequence. Unsupported staging is explicit."""
    import math
    from prop_layer import prop_layout, sized_layout, _image_geometry, HELD_BOX
    cue, t = beat['_cue'], beat['start']
    actor = cue.get('actor_id', beat.get('focus') if beat['who'] == 'N' else beat['who'])
    I = inst(sc, actor)
    action = cue.get('act')
    if action == 'fall':
        prep = t - .5
        face(I, 'soc', prep)
        js.append(f'tl.fromTo("#{I}_pose", {{ rotation: 0 }}, {{ rotation: -35, duration: .38, ease: "power2.in", {L} }}, {t_(prep)});')
        sfx.append(('impact', t, .9))
        shake(sc, t, amp=8)
        return
    if action not in ('press', 'transfer'):
        return
    pid = cue['target_prop']
    before = beat['_before_props'].get(pid, {})
    donor = before.get('owner')
    if before.get('placement') != 'held' or donor not in sc['x']:
        fail('UNSUPPORTED_CONTACT: press/transfer currently needs a prop held by a visible partner; stage it explicitly')
    receiver = actor if action == 'press' else beat['props'][pid]['owner']
    if receiver == donor or any(poses[c][0] != 'stand' for c in (donor, receiver)):
        fail('UNSUPPORTED_CONTACT: use two standing partners at contact')
    direction = 1 if sc['x'][receiver] > sc['x'][donor] else -1
    prep = t - .28
    if action == 'press':
        cue_hand(sc, donor, direction, 'palm', beat['_source_start'])
    cue_hand(sc, donor, direction, 'palm', prep)
    cue_hand(sc, receiver, -direction, 'point' if action == 'press' else 'palm', prep)
    donor_x = sc['x'][donor] + sc.get('_offsets', {}).get(donor, 0)
    gx, gy = RIGHT_HAND_GRIP['palm']
    contact_x = donor_x + direction * (SHOULDER_R[0] + gx) * S
    contact_y = HIP_Y + (SHOULDER_R[1] + gy) * S
    reach_x = gx
    angle = 0
    if action == 'press':
        card = SCRIPT['props'][pid]; path = PROP_LIB[card['asset']]
        layout = PROP_LAYOUTS.get(card['asset']) or sized_layout(path, PROP_SIZES.get(card['asset'], (.12, 'hand')))
        layout = prop_layout(pid, card, layout)
        (w, h), bounds = _image_geometry(path)
        k = min(HELD_BOX[0]/(bounds[2]-bounds[0]), HELD_BOX[1]/(bounds[3]-bounds[1])) * layout['scale']
        # The real phone screen is in its upper centre, rather than at the image's grip.
        dx, dy = (w*.5 - w*layout['grip_x'])*k, (h*.48 - h*layout['grip_y'])*k
        contact_x += direction * dx * S; contact_y += dy * S
        # Grip is the fist centre. The actual pointing fingertip is farther out
        # on component_022 (including its 0.66 scale and mirrored image offset).
        px, py = 72.0, 14.0
        length = math.hypot(px, py)
        required_y = (contact_y-HIP_Y)/S - SHOULDER_R[1]
        if abs(required_y) >= length:
            fail('UNSUPPORTED_CONTACT: target is outside this hand pose reach')
        angle = math.asin(required_y/length) - math.atan2(py, px)
        reach_x = px*math.cos(angle)-py*math.sin(angle)
        js.append(f'tl.set("#{inst(sc,receiver)}_armR", {{ rotation: {math.degrees(angle):.3f} }}, {t_(prep)});')
    receiver_x = contact_x + direction * (SHOULDER_R[0] + reach_x) * S
    cue_move(sc, receiver, receiver_x-sc['x'][receiver], prep, t)
    if action == 'transfer':
        arm(inst(sc, donor), 'R', 'hang', t+.16)
        old_x = sc['_offsets'][receiver]
        cue_move(sc, receiver, old_x + direction*90, t+.18, t+.5)
    if action == 'press':
        sfx.append(('click', t, 1.0))
        sfx.append(('chime', t+.16, .7))
        marker = f'{sc["id"]}_contact_{beat["i"]}'
        sc.setdefault('_contacts', []).append((marker, contact_x, contact_y))
        js.append(f'tl.fromTo("#{marker}", {{ opacity: 1, scale: 1 }}, {{ opacity: 0, scale: 1, duration: .55, ease: "power1.in", {L} }}, {t_(t)});')
        arm(inst(sc, receiver), 'R', 'hang', t+.32)
        js.append(f'tl.set("#{inst(sc,receiver)}_armR", {{ rotation: 0 }}, {t_(t+.32)});')

# ------------------------------------------------------------------ direct every scene
for n, sc in enumerate(SCENE_ORDER):
    cast = SCRIPT['scenes'][sc['scene']]['cast']
    js.append(f'tl.set("#{sc["id"]}_shake", {{ x: 0, y: 0 }}, 0);')
    for cid in cast:
        I = inst(sc, cid)
        off = (900 if sc['x'][cid] > WORLD_W / 2 else -900) if cid in sc['enters'] else 0
        js.append(f'tl.set("#{I}", {{ x: {off} }}, 0); tl.set("#{I}_body", {{ rotation: 0, x: 0, y: 0, scaleY: 1 }}, 0); '
                  f'tl.set(["#{I}_armL", "#{I}_armR"], {{ rotation: 0 }}, 0); tl.set("#{I}_neck", {{ rotation: 0, y: 0, scale: 1 }}, 0);')
        js.append(f'tl.set({json.dumps(["#" + I + "_m_" + h for h in HEADS])}, {{ scaleY: 1 }}, 0);')
        period = 0.7 + 0.1 * cast.index(cid)
        yoyo(f'#{I}_body', 'scaleY', 1, 1.02, period, sc['start'], sc['end'])
    if n:
        sfx.append(('whoosh', sc['start'], 0.5))
    prev = None
    poses = {cid: ('stand', None) for cid in cast}
    for cid in cast:
        I = inst(sc, cid)
        js.append(f'tl.set("#{I}_pose", {{ x: 0, y: 0, rotation: 0, scaleX: 1, scaleY: 1 }}, 0); tl.set("#{I}_torso", {{ rotation: 0 }}, 0); '
                  f'tl.set("#{I}_shadow", {{ scaleX: 1 }}, 0); tl.set("#{I}_faces", {{ opacity: 1 }}, 0); '
                  f'tl.set("#{I}_headpos", {{ x: 0, y: 0, rotation: 0 }}, 0);')
        if not CATALOG[SCRIPT['cast'][cid]['costume']]['hides_legs']:
            js.append(f'tl.set("#{I}_legs", {{ scaleY: 1, scaleX: 1 }}, 0);')
    if sc.get('continues'):
        # A background change creates new DOM nodes, not a new physical scene.
        sc['beats'][0]['pose'] = {**SCENE_ORDER[n-1].get('_exit_poses', {}), **(sc['beats'][0].get('pose') or {})}
    for j, b in enumerate(sc['beats']):
        t0, t1 = b['start'], b['end']
        for cid, spec in (b.get('pose') or {}).items():
            new = pose_spec(spec)
            if new == poses[cid]:
                continue
            I = inst(sc, cid)
            old_seat = poses[cid][1] if poses[cid][0] == 'sit' else None
            new_seat = new[1] if new[0] == 'sit' else None
            if old_seat and old_seat != new_seat:
                js.append(f'tl.set("#{I}_seat_{old_seat}", {{ opacity: 0 }}, {t_(t0)});')
            if new_seat:
                sc.setdefault('seats', {}).setdefault(cid, set()).add(new_seat)
                js.append(f'tl.set("#{I}_seat_{new_seat}", {{ opacity: 1 }}, {t_(t0)});')
            has_legs = not CATALOG[SCRIPT['cast'][cid]['costume']]['hides_legs']
            apply_pose(sc, cid, pose_values(sc, cid, *poses[cid]), pose_values(sc, cid, *new), t0, has_legs)
            apply_sprite(sc, cid, poses[cid], new, t0, has_legs)
            if CUES and new[0] == 'run':
                I = inst(sc, cid)
                side = sprite_side(sc, cid, *new)
                js.append(f'tl.fromTo("#{I}", {{ x: {-120*side} }}, {{ x: 0, duration: {max(.3,t1-t0):.3f}, ease: "none", {L} }}, {t_(t0)});')
            poses[cid] = new
        b['_seats'] = {arg for kind, arg in poses.values() if kind == 'sit' and arg}
        # arms are part of a drawn pose body, and lying characters do not wave
        lying = {cid for cid, (kind, _) in poses.items() if kind in ('lie_back', 'lie_front') or sprite_for(sc, cid, kind)}
        speaker = None if b['who'] == 'N' else b['who']
        subj = speaker or b.get('focus') or cast[0]
        for cid, f in b.get('emo', {}).items():
            face(inst(sc, cid), f, b.get('_reaction_time', t0))
        acts = b.get('act', [])
        for a in acts:
            I = inst(sc, a[1]) if len(a) > 1 and isinstance(a[1], str) else None
            if a[0] == 'walk_in':
                walk(I, t0, t0 + 1.0, 900 if sc['x'][a[1]] > WORLD_W / 2 else -900)
            elif a[0] == 'gesture':
                if a[1] not in lying:                      # no arm waving while lying down
                    gesture(I, t0, t1 + 0.1)
            elif a[0] == 'point':
                point(I, t0, t1 + 0.2, sc['x'][a[2]] > sc['x'][a[1]])
            elif a[0] == 'angry':
                angry(I, t0)
            elif a[0] == 'shock':
                shock(I, t0, max(0.4, t1 - t0 - 0.1))
            elif a[0] == 'tremble':
                tremble(I, t0, t1)
            elif a[0] == 'lean':
                lean(I, t0, t1, sc['x'][a[2]] > sc['x'][a[1]])
            elif a[0] == 'press':
                if any(s['kind'] == 'door' and s['actor'] == a[1] for s in b.get('stage', [])):
                    continue
                others = [c for c in cast if c != a[1]]
                press(I, t0, t1, not others or sc['x'][a[1]] < WORLD_W / 2)
            elif a[0] == 'look_up':
                look_up(I, t0, t1)
            elif a[0] == 'ding':
                for k in range(a[1]):
                    sfx.append(('chime', t0 + 0.15 + k * (t1 - t0) / a[1], 1.0))
        if b.get('emo', {}).get(subj) == 'khoc':
            cry(inst(sc, subj), t0, t1)
        if speaker and not b.get('_visual_only'):
            if not any(a[0] in ('tremble', 'angry') and a[1] == speaker for a in acts):
                talk(inst(sc, speaker), t0, t1)
            lipsync(inst(sc, speaker), b['file'], t0)
            if not CUES:
                sfx.append(('click', t0, 0.9))
        # camera: rules, never the same shot twice in a row
        strong = b.get('emo', {}).get(subj) in STRONG or any(a[0] in BIG_ACTS for a in acts)
        kind = 'wide' if j == 0 else 'close' if strong else 'medium'
        posed = poses.get(subj, ('stand', None))[0] != 'stand'
        if posed and kind == 'close' and not strong:
            kind = 'medium'                                # show the whole pose, not a face
        if (kind, subj) == prev:
            kind = ('wide' if kind == 'medium' else 'medium') if posed else ('close' if kind == 'medium' else 'medium')
        walking = [a for a in acts if a[0] == 'walk_in']
        if walking and kind != 'wide':
            kind, subj = 'wide', subj
        if CUES:
            # Contact and prop continuity need both bodies in view.
            kind = 'wide' if len(cast) > 1 else 'medium'
        end = b['react'][0] if b.get('react') else (sc['beats'][j + 1]['start'] if j + 1 < len(sc['beats']) else sc['end'])
        sc['cam_drop'] = {cid: CAM_DROP.get(kind_, 0) for cid, (kind_, _) in poses.items()}
        if CUES:
            # A connected, oversized meme head extends below the lying torso.
            # Reframe the landing so the head stays inside the story window.
            sc['cam_drop'] = {cid: 100 if kind_ in ('lie_back', 'lie_front', 'fall') else 0
                              for cid, (kind_, _) in poses.items()}
        shot(sc, t0 if j else sc['start'], end, kind, subj)
        prev = (kind, subj)
        if any(a[0] in ('shock', 'tremble') for a in acts):
            shake(sc, t0 + 0.05)
        if b.get('_cue'):
            direct_cue(sc, b, poses)
        b['_staging_poses'] = dict(poses)
        b['_staging_offsets'] = dict(sc.get('_offsets', {}))
        if b.get('react'):
            r0, r1 = b['react']
            who = b['punch']['who']
            face(inst(sc, who), b['punch']['face'], r0)
            rend = sc['beats'][j + 1]['start'] if j + 1 < len(sc['beats']) else sc['end']
            shot(sc, r0, rend, 'close', who)
            prev = ('close', who)
            sfx.append(('whoosh', r0, 0.6))
            if b['punch']['face'] == 'khoc':
                cry(inst(sc, who), r0, r1)
    sc['_exit_poses'] = dict(poses)


def staging_stand(sc, actor, old, t):
    has_legs = not CATALOG[SCRIPT['cast'][actor]['costume']]['hides_legs']
    apply_pose(sc, actor, pose_values(sc, actor, *old), pose_values(sc, actor, 'stand', None), t, has_legs)
    apply_sprite(sc, actor, old, ('stand', None), t, has_legs)


try:
    render_staging(SCRIPT, SCENE_ORDER, BEATS, PROP_LIB, copy, js, POSE_SPRITES, S, HIP_Y, GROUND_UNITS,
                   stand_actor=staging_stand)
except ValueError as error:
    fail(str(error))

# ------------------------------------------------------------------ page
sets = []
for sc in SCENE_ORDER:
    spec = SCRIPT['scenes'][sc['scene']]
    bg = copy(BACKGROUNDS / f"{sc['background']}.png", f"{sc['background']}.png")
    sc['engineBg'] = bg
    chars = ''.join(character(sc, cid) for cid in spec['cast'])
    objects=prop_layer(SCRIPT.get('props',{}),sc,PROP_LIB,copy,sizes=PROP_SIZES,
                       stage={'ground_y': HIP_Y + GROUND_UNITS * S, 'unit': S, 'body_half': 40 * S, 'center': WORLD_W / 2, 'world_w': WORLD_W}, record_boxes=CUES)
    if CUES:
        for b in sc['beats']:
            if not any(a[0]=='ding' for a in b.get('act', [])): continue
            for pid, (left, top, width, height) in b.get('_prop_boxes', {}).items():
                rid = f'{sc["id"]}_ring_{b["i"]}_{pid}'
                rw, rh = max(130,width*1.5), max(110,height*1.25)
                objects += f'<div id="{rid}" style="position:absolute;left:{left+width/2-rw/2:.3f}px;top:{top+height/2-rh/2:.3f}px;width:{rw:.3f}px;height:{rh:.3f}px;border-left:7px solid #ed6500;border-right:7px solid #ed6500;border-radius:50%;opacity:0"></div>'
                js.append(f'tl.fromTo("#{rid}", {{ opacity: 1, scale: .8 }}, {{ opacity: .2, scale: 1.15, duration: .3, repeat: 2, {L} }}, {t_(b["start"]+.15)}); tl.set("#{rid}", {{ opacity: 0 }}, {t_(b["start"]+1.05)});')
    objects += ''.join(f'<div id="{mid}" style="position:absolute;left:{x-20:.3f}px;top:{y-30:.3f}px;width:40px;height:60px;background:rgba(38,201,255,.85);border-radius:5px;opacity:0"></div>' for mid,x,y in sc.get('_contacts', []))
    sets.append(f'''
      <div id="{sc['id']}_set" class="set clip" data-start="{sc['start']:.3f}" data-duration="{sc['end'] - sc['start']:.3f}">
        <div id="{sc['id']}_shake" class="joint"><div id="{sc['id']}_world" class="world">
          <img class="bg" src="{bg}" alt="" />{''.join(sc.get('_stage_world', []))}{chars}{objects}
        </div></div>
      </div>''')
caps, audio = [], []
for b in BEATS:
    end = (b['react'][1] if b.get('react') else b['end'] + GAP)
    caps.append(f'<div id="cap{b["i"]}" class="cap clip" data-start="{b["start"]:.3f}" data-duration="{end - b["start"]:.3f}">'
                  f'<span>{escape(b.get("caption", b["text"]))}</span></div>')
    audio.append(f'<audio id="v{b["i"]}" src="{b["file"]}" data-start="{b["start"]:.3f}" data-duration="{b["dur"]:.3f}" data-volume="1"></audio>')
if SCRIPT.get('sfx_enabled', True):
    audio.append(f'<audio id="sfx" src="assets/sfx.wav" data-start="0" data-duration="{D}" data-volume="1"></audio>')
if not SCRIPT.get('captions_enabled', True):
    caps = []
def _band_font_size(lines):
    for size in range(76, 33, -2):
        font = ImageFont.truetype(str(A / 'arialbd.ttf'), size)
        if all(font.getlength(line) + len(line) <= 940 for line in lines):
            return size
    return 34

shutil.copyfile(MS / 'node_modules' / 'gsap' / 'dist' / 'gsap.min.js', A / 'gsap.min.js')   # gsap 3.13.0, local
shutil.copyfile(Path('C:/Windows/Fonts/arialbd.ttf'), A / 'arialbd.ttf')                              # Vietnamese glyphs
t1, t2 = map(escape, SCRIPT['title'])
p1, p2 = map(escape, SCRIPT['payoff'])
t_size = _band_font_size(SCRIPT['title'])
p_size = _band_font_size(SCRIPT['payoff'])
html = f'''<!doctype html>
<html lang="vi" data-resolution="portrait">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1080, height=1920" />
    <script src="assets/gsap.min.js"></script>
    <style>
      @font-face {{ font-family: "Bold"; src: url("assets/arialbd.ttf"); font-weight: 700; }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: #f3ead6; }}
      #root {{ position: relative; width: 1080px; height: 1920px; overflow: hidden; font-family: "Bold", Arial, sans-serif; background: #f3ead6; }}
      .deco {{ position: absolute; }}
      .band {{ position: absolute; left: 40px; width: 1000px; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; z-index: 5; overflow: hidden; }}
      .band b {{ display: block; max-width: 100%; padding: 0 12px; line-height: 1.16; color: #2b1a0e; letter-spacing: 1px; overflow-wrap: anywhere;
                 text-shadow: -4px -4px 0 #fff, 4px -4px 0 #fff, -4px 4px 0 #fff, 4px 4px 0 #fff, 0 7px 0 #e9b44c; }}
      #win {{ position: absolute; left: {WIN_X}px; top: {WIN_Y}px; width: {WIN_W}px; height: {WIN_H}px; overflow: hidden; background: #ddd; z-index: 2;
              border-top: 8px solid #2b1a0e; border-bottom: 8px solid #2b1a0e; }}
      .set {{ position: absolute; left: 0; top: 0; width: {WIN_W}px; height: {WIN_H}px; overflow: hidden; }}
      .world {{ position: absolute; left: 0; top: 0; width: {WORLD_W}px; height: {WORLD_H}px; transform-origin: 0 0; }}
      .bg {{ position: absolute; left: 0; top: -1227px; width: {WORLD_W}px; height: 2844px; }}
      .joint {{ position: absolute; left: 0; top: 0; width: 0; height: 0; }}
      .joint > img, .flip > img, .limb > img {{ position: absolute; display: block; }}
      .flip {{ position: absolute; left: 0; top: 0; width: 0; height: 0; transform: scaleX(-1); transform-origin: 0 0; }}
      .limb {{ position: absolute; left: 0; top: 0; width: 0; height: 0; transform-origin: 0 0; }}
      .unit {{ transform: scale({S}); transform-origin: 0 0; }}
      .legsize {{ transform: scale(0.72); }}
      .armsize {{ transform: scale(0.66); }}
      .headsize {{ transform: scale({HEAD_SCALE}); }}
      .cap {{ position: absolute; left: 40px; top: {WIN_Y + WIN_H - 128}px; width: 1000px; height: 110px; z-index: 6;
              display: flex; align-items: center; justify-content: center; text-align: center;
              font-size: 46px; line-height: 1.15; color: #fff;
              text-shadow: -3px -3px 0 #000, 3px -3px 0 #000, -3px 3px 0 #000, 3px 3px 0 #000, 0 4px 6px rgba(0,0,0,.6); }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{D}" data-width="1080" data-height="1920">
      <div id="decoTop" class="deco clip" data-start="0" data-duration="{D}" style="left:0;top:0;width:1080px;height:{WIN_Y}px">
        <div style="position:absolute;left:-80px;top:225px;width:270px;height:66px;background:#e98a3a;transform:rotate(-12deg)"></div>
        <div style="position:absolute;right:-85px;top:-55px;width:200px;height:200px;background:#3fbf9f;transform:rotate(30deg)"></div>
      </div>
      <div id="decoBottom" class="deco clip" data-start="0" data-duration="{D}" style="left:0;top:{WIN_Y + WIN_H}px;width:1080px;height:{1920 - WIN_Y - WIN_H}px">
        <div style="position:absolute;left:-80px;top:420px;width:520px;height:160px;background:#e98a3a;transform:rotate(14deg)"></div>
        <div style="position:absolute;right:-90px;top:80px;width:260px;height:260px;background:#3fbf9f;transform:rotate(-24deg)"></div>
      </div>
      <div id="title" class="band clip" data-start="0" data-duration="{D}" style="top:32px;height:230px;font-size:{t_size}px"><b>{t1}</b><b>{t2}</b></div>
      <div id="payoff" class="band clip" data-start="{payoff_start:.3f}" data-duration="{D - payoff_start:.3f}" style="top:1310px;height:285px;font-size:{p_size}px"><b>{p1}</b><b>{p2}</b></div>
      <div id="win" class="clip" data-start="0" data-duration="{D}">{''.join(sets)}
      </div>
      {''.join(caps)}
      {''.join(audio)}
    </div>
    <script>
      const tl = gsap.timeline({{ paused: true }});
      const later = {{ immediateRender: false }};
      {chr(10).join('      ' + x for x in js).strip()}
      window.__timelines = window.__timelines || {{}};
      window.__timelines["main"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
'''
(HERE / 'index.html').write_text(html, encoding='utf-8')
for name, body in (('hyperframes.json', {'paths': {'assets': 'assets'}}), ('meta.json', {'id': HERE.name, 'name': HERE.name})):
    if not (HERE / name).is_file():                # HyperFrames project files, once per episode
        (HERE / name).write_text(json.dumps(body, indent=1), encoding='utf-8')
(HERE / 'sfx.json').write_text(json.dumps({'duration': D, 'events': [
    {'asset': a, 't': round(t, 3), 'gain': g} for a, t, g in sorted(sfx, key=lambda e: e[1])]}, indent=1), encoding='utf-8')
(HERE / 'staging.json').write_text(json.dumps({'duration': D, 'scenes': [
    {'id': s['id'], 'start': round(s['start'], 2), 'end': round(s['end'], 2), 'marks': s['x'],
     'scene': s['scene'], 'location': s['location'], 'engineBg': s['engineBg']} for s in SCENE_ORDER],
    'camera': CAM, 'beats': [{'index': b['i'], 'start': b['start'], 'end': b['end'], 'duration': b['dur']} for b in BEATS],
    **({'compiler_version': CUE_VERSION, 'visual_beats': [{k:v for k,v in b.items() if k != '_seats' and not k.startswith('_staging_')} for b in VISUAL_BEATS]} if CUES else {})}, ensure_ascii=False, indent=1), encoding='utf-8')
print(f'{len(BEATS)} beats, {len(SCENE_ORDER)} scenes, {D:.1f} s, {len(CAM)} shots, {len(sfx)} sfx, {len(js)} timeline calls')
