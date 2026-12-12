"""Seven finite staging recipes. Declarations are data, never episode code.

Public planning contract: validate_staging(script), describe_staging(). Rendering
uses original measured beats, not the shorter visual segments made by cues.
"""
import json
import math
import re
from html import escape

VERSION = 'meme-cues-v1'
RECIPES = {
    'bed': {'required': [], 'optional': ['prop'], 'pose': 'lie_back or lie_front', 'asset': 'bed'},
    'heated_seat': {'required': ['seat', 'pot'], 'optional': [], 'pose': 'sit[seat]',
                    'assets': {'seat': 'plastic_stool', 'pot': 'cooking_pot'}},
    'vat': {'required': [], 'optional': ['prop'], 'pose': 'sit_ground', 'builtin': 'concrete_vat'},
    'door': {'required': ['prop', 'state'], 'optional': ['at'],
             'states': ['closed', 'open', 'broken'], 'builtin': 'shutter_lock'},
    'straw': {'required': [], 'optional': ['prop'], 'pose': 'lie_front', 'builtin': 'straw_pile'},
    'drink': {'required': ['prop'], 'optional': ['at'], 'pose': 'stand; prop held by actor at at'},
    'jump': {'required': [], 'optional': ['prop', 'at'], 'pose': 'stand or sit'},
}


def describe_staging() -> dict:
    """JSON-serializable contract for the normalizer/director (fresh copy)."""
    return json.loads(json.dumps({
        'compiler_version': VERSION, 'beat_field': 'stage', 'max_entries': 3,
        'common_required': ['kind', 'actor'], 'recipes': RECIPES,
        'at': {'default': 0, 'min': 0, 'max': 1, 'basis': 'original measured beat WAV duration'},
        'background': 'optional known background image ID; canonical scene location stays unchanged',
        'persistence': 'Repeat stage each beat. Door condition/location persists by prop and canonical location.',
        'builtin_props': {'bed': {'prop': 'bed'},
                          'heated_seat': {'seat': 'plastic_stool', 'pot': 'cooking_pot'},
                          'vat': {'prop': 'concrete_vat'}, 'door': {'prop': 'shutter_lock'},
                          'straw': {'prop': 'straw_pile'}},
    }))


def _pose(spec):
    if isinstance(spec, str):
        return spec, None
    if isinstance(spec, list) and 1 <= len(spec) <= 2:
        return spec[0], spec[1] if len(spec) == 2 else None
    return None, None


def _fraction(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1


def validate_staging(script) -> list[str]:
    """Validate raw script declarations without resolving images or touching assets.

    Prop cards may have source/asset=None; referenced IDs must still be declared.
    The normalizer validates background IDs against its actual image catalog;
    make_episode also checks its local PNG catalog before compiling.
    """
    errors = []
    beats = script.get('beats') or []
    props = script.get('props') or {}
    scenes = script.get('scenes') or {}
    cast = script.get('cast') or {}
    if not isinstance(props, dict):
        props = {}
    if any(isinstance(b, dict) and ('stage' in b or 'background' in b) for b in beats):
        if script.get('compiler_version') != VERSION:
            errors.append('stage/background requires compiler_version=' + VERSION)
    poses, states, previous = {}, {}, None
    for i, beat in enumerate(beats):
        if not isinstance(beat, dict):
            continue
        scene = scenes.get(beat.get('scene')) or {}
        here = scene.get('cast') or []
        if beat.get('scene') != previous:
            poses = {c: ('stand', None) for c in here}
            states = {p: s for p, s in states.items() if s.get('placement') == 'table'}
            previous = beat.get('scene')
        for cid, spec in (beat.get('pose') or {}).items():
            poses[cid] = _pose(spec)
        for pid, state in (beat.get('props') or {}).items():
            if isinstance(state, dict):
                states[pid] = state
        cue = beat.get('cue') or {}
        if not isinstance(cue, dict):
            cue = {}
        stages = beat.get('stage', [])
        where = f'beats[{i}].stage'
        if not isinstance(stages, list) or len(stages) > 3:
            errors.append(f'{where}: expected a list of at most 3 entries')
            stages = []
        if 'background' in beat and (not isinstance(beat['background'], str)
                or not re.fullmatch(r'[A-Za-z0-9_-]+', beat['background'])):
            errors.append(f'beats[{i}].background: expected an image ID')
        seen, supports, doors = set(), set(), set()
        for n, stage in enumerate(stages):
            path = f'{where}[{n}]'
            if not isinstance(stage, dict):
                errors.append(f'{path}: expected an object'); continue
            kind, actor = stage.get('kind'), stage.get('actor')
            if not isinstance(kind, str) or kind not in RECIPES:
                errors.append(f'{path}: unknown kind'); continue
            spec = RECIPES[kind]
            allowed = {'kind', 'actor', *spec['required'], *spec['optional']}
            if set(stage) - allowed:
                errors.append(f'{path}: unknown keys: {sorted(set(stage) - allowed)}')
            if any(k not in stage for k in spec['required']):
                errors.append(f'{path}: missing required fields {spec["required"]}')
            if not isinstance(actor, str) or actor not in here or actor not in cast:
                errors.append(f'{path}: actor must exist in the beat scene'); continue
            if (kind, actor) in seen:
                errors.append(f'{path}: duplicate recipe for actor')
            seen.add((kind, actor))
            if kind in ('bed', 'heated_seat', 'vat', 'straw'):
                if actor in supports:
                    errors.append(f'{path}: conflicting physical supports')
                supports.add(actor)
            for key in ('prop', 'seat', 'pot'):
                if key in stage and (not isinstance(stage[key], str) or stage[key] not in props):
                    errors.append(f'{path}.{key}: unknown prop reference')
            at = stage.get('at', 0)
            if not _fraction(at):
                errors.append(f'{path}.at: expected a finite number from 0 to 1')
                at = 0
            current_poses, current_states = dict(poses), dict(states)
            if _fraction(cue.get('at')) and cue['at'] <= at:
                current_poses.update({c: _pose(p) for c, p in (cue.get('pose') or {}).items()})
                current_states.update(cue.get('props') or {})
            posture, arg = current_poses.get(actor, ('stand', None))
            valid = (kind == 'door'
                     or kind == 'bed' and posture in ('lie_back', 'lie_front')
                     or kind == 'heated_seat' and posture == 'sit' and arg == stage.get('seat')
                     or kind == 'vat' and posture == 'sit_ground'
                     or kind == 'straw' and posture == 'lie_front'
                     or kind == 'drink' and posture == 'stand'
                     or kind == 'jump' and posture in ('stand', 'sit'))
            if not valid:
                errors.append(f'{path}: incompatible posture {posture}; requires {spec.get("pose")}')
            if kind == 'heated_seat' and stage.get('seat') == stage.get('pot'):
                errors.append(f'{path}: seat and pot must be distinct props')
            if kind == 'door':
                if stage.get('state') not in ('closed', 'open', 'broken'):
                    errors.append(f'{path}.state: expected closed, open or broken')
                pid = stage.get('prop')
                if isinstance(pid, str):
                    if pid in doors:
                        errors.append(f'{path}: duplicate door condition')
                    doors.add(pid)
            if kind == 'drink':
                pid = stage.get('prop')
                state = current_states.get(pid, {}) if isinstance(pid, str) else {}
                if state.get('placement') != 'held' or state.get('owner') != actor:
                    errors.append(f'{path}: drink prop must be held by actor at at (transfer first)')
        poses.update({c: _pose(p) for c, p in (cue.get('pose') or {}).items()})
        states.update(cue.get('props') or {})
    return errors


def _clip(eid, body, start, end, x, y, w, h, z=0, extra=''):
    return (f'<div id="{eid}" class="clip" data-start="{start:.3f}" data-duration="{end-start:.3f}" '
            f'style="position:absolute;left:{x:.3f}px;top:{y:.3f}px;width:{w:.3f}px;height:{h:.3f}px;'
            f'z-index:{z};{extra}">{body}</div>')


def _svg(body, w=300, h=160):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="100%" height="100%">{body}</svg>'


def _shape(kind):
    if kind == 'vat':
        return _svg('<ellipse cx="150" cy="42" rx="142" ry="33" fill="#ded9c6" stroke="#625a48" stroke-width="5"/>'
                    '<path d="M8 42 L24 126 Q150 165 276 126 L292 42 Q150 104 8 42" fill="#b5ad98" stroke="#625a48" stroke-width="5"/>')
    if kind == 'straw':
        return _svg('<path d="M8 150 Q20 77 65 65 Q90 8 143 30 Q190 4 213 60 Q278 68 292 150 Z" fill="#bea366" stroke="#685235" stroke-width="5"/>'
                    + ''.join(f'<path d="M{30+k*14} 143 L{65+k*9} {66+k%4*14}" stroke="#8c7249" stroke-width="3"/>' for k in range(17)))
    if kind == 'door':
        return _svg('<rect x="3" y="3" width="154" height="644" rx="3" fill="#a19c8d" stroke="#4e493e" stroke-width="6"/>'
                    + ''.join(f'<path d="M8 {y} H152" stroke="#6e695d" stroke-width="3"/>' for y in range(25, 630, 25))
                    + '<g data-part="lock"><path d="M65 400 V383 A15 15 0 0 1 95 383 V400" fill="none" stroke="#332b20" stroke-width="6"/>'
                    '<rect x="58" y="397" width="44" height="38" rx="4" fill="#c6a45b" stroke="#332b20" stroke-width="4"/></g>', 160, 650)
    return _svg('<path d="M2 80 Q35 55 65 65 Q80 20 120 40 Q150 0 180 42 Q230 17 255 60 Q290 90 250 125 Q222 165 185 132 Q140 170 105 130 Q65 147 50 108 Q20 100 2 80 Z" fill="#c6b89a" stroke="#7c6849" stroke-width="4"/>', 280, 160)


def _image(script, pid, default, library, copy):
    card = (script.get('props') or {}).get(pid) or {}
    asset = card.get('asset') or default
    if asset not in library:
        raise ValueError(f'STAGING_ASSET: missing {asset}')
    src = copy(library[asset], 'prop_' + asset + '.png')
    return f'<img src="{escape(src)}" alt="" style="width:100%;height:100%">', library[asset]


def _fit_image(script, pid, default, library, copy, cx, bottom, width=None, height=None):
    # Alpha-aware fit, the same visible bounds used by the compiler's seat_html.
    from PIL import Image
    body, path = _image(script, pid, default, library, copy)
    with Image.open(path) as image:
        w, h = image.size
        left, top, right, low = image.convert('RGBA').getchannel('A').point(lambda v: 255 if v > 16 else 0).getbbox() or (0, 0, w, h)
    k = height / (low-top) if height is not None else width / (right-left)
    return body, (cx-(left+right)*k/2, bottom-low*k, w*k, h*k)


def _geometry(script, sprites, actor, pose, marks, ground):
    kind, arg = pose
    item = sprites.get((script['cast'][actor]['costume'], kind))
    side = (-1 if arg == 'right' else 1) if kind == 'lie_back' else (-1 if arg == 'left' else 1) if kind == 'lie_front' else (
        -1 if arg == 'left' else 1 if arg == 'right' else 1 if marks[actor] < 800 else -1)
    if item:
        k = item['scale']
        nx = (item['neck'][0]-item['size'][0]/2)*k*side
        ny = ground-(item['ground']-item['neck'][1])*k
        seat = item.get('seat')
        sx = (seat[0]-item['size'][0]/2)*k*side if seat else 0
        sy = ground-(item['ground']-seat[1])*k if seat else 0
        return nx, ny, sx, sy
    if kind in ('lie_back', 'lie_front'):
        # Exact fallback pose transform from make_episode.pose_values.
        d = -1 if arg == 'right' else 1
        return -2*d, 7, 0, 0
    return 3, -52, 0, ground*.55 if kind == 'sit' else 0


def render_staging(script, scenes, beats, library, copy, js, sprites, unit, hip_y, ground, stand_actor):
    """Attach finite recipe layers to scene bookkeeping, append seek-safe motion.

    _stage_back/_stage_front are actor-unit siblings of _stage_pose (never
    children of a rotated pose). Fixed supports and doors live in the world.
    """
    if not any(b.get('stage') for b in beats):
        return
    consumed = {s[key] for b in beats for s in b.get('stage', []) if s['kind'] != 'drink'
                for key in ('prop', 'seat', 'pot') if key in s}
    door_cache = {}
    for sc in scenes:
        sc['_stage_back'], sc['_stage_front'], sc['_stage_world'] = {}, {}, []
        originals = [b for b in beats if any(str(v['i']).split('_')[0] == str(b['i']) for v in sc['beats'])]
        supports = {}
        jumped = {}
        for b in originals:
            start, end = max(b['start'], sc['start']), min(b['display_end'], sc['end'])
            if end <= start:
                continue
            entries = b.get('stage') or []
            # No implicit persistence for recipes other than explicit door conditions.
            for actor in sc['x']:
                I = f'{sc["id"]}_{actor}'
                bed = any(s['kind'] == 'bed' and s['actor'] == actor for s in entries)
                scale = (.5 if len(sc['x']) == 3 else .75) if bed else 1
                js.append(f'tl.set("#{I}", {{ scale: {scale} }}, {start:.3f});')
                js.append(f'tl.set("#{I}_stage_pose", {{ y: {16-ground if bed else 0:.3f} }}, {start:.3f});')
                js.append(f'tl.set("#{I}_headpos", {{ opacity: 1 }}, {start:.3f});')
                js.append(f'tl.set("#{I}_shadow", {{ opacity: {0 if bed else .35} }}, {start:.3f});')
            suppressed = set(consumed)
            explicit_doors = set()
            # Support is fixed before a jump regardless of declaration order.
            for n, stage in sorted(enumerate(entries), key=lambda pair: pair[1]['kind'] == 'jump'):
                kind, actor = stage['kind'], stage['actor']
                I = f'{sc["id"]}_{actor}'
                eid = f'{I}_stage_{b["i"]}_{n}_{kind}'
                at = b['start'] + b['dur']*stage.get('at', 0)
                active = next((v for v in reversed(sc['beats']) if v['start'] <= at), sc['beats'][0])
                pose = active.get('_staging_poses', {}).get(actor, ('stand', None))
                nx, ny, sx, sy = _geometry(script, sprites, actor, pose, sc['x'], ground)
                offset = active.get('_staging_offsets', {}).get(actor, 0)
                for key in ('prop', 'seat', 'pot'):
                    if key in stage and kind != 'drink':
                        suppressed.add(stage[key])
                if kind == 'bed':
                    body, _ = _image(script, stage.get('prop'), 'bed', library, copy)
                    sc['_stage_back'].setdefault(actor, []).append(_clip(eid, body, start, end, -135, -75, 270, 270*181/272, -1))
                elif kind == 'heated_seat':
                    # Repeated heated_seat after a jump keeps the physical support
                    # at the launch point, independent of the moving actor root.
                    key = (actor, stage['seat'], stage['pot'])
                    if key not in supports:
                        sit = _geometry(script, sprites, actor, ('sit', stage['seat']), sc['x'], ground)
                        supports[key] = (sc['x'][actor]+sit[2]*unit+offset, hip_y+sit[3]*unit)
                    cx, top = supports[key]
                    floor = hip_y+ground*unit
                    stool, box = _fit_image(script, stage['seat'], 'plastic_stool', library, copy, cx, floor, height=floor-top)
                    pot, pbox = _fit_image(script, stage['pot'], 'cooking_pot', library, copy, cx, floor, width=42*unit)
                    sc['_stage_world'].append(_clip(eid+'_seat', stool, start, end, *box, z=0))
                    sc['_stage_world'].append(_clip(eid+'_pot', pot, start, end, *pbox, z=1))
                    hole = _svg('<ellipse cx="40" cy="12" rx="28" ry="7" fill="#38291f"/>', 80, 24)
                    sc['_stage_world'].append(_clip(eid+'_hole', hole, start, end, cx-30*unit, top-4*unit, 60*unit, 18*unit, 2))
                    for v in sc['beats']:
                        if start <= v['start'] < end:
                            js.append(f'tl.set("#{I}_seat_{stage["seat"]}", {{ opacity: 0 }}, {v["start"]:.3f});')
                    if actor in jumped:
                        js.append(f'tl.set("#{I}", {{ x: {jumped[actor]:.3f}, y: 0 }}, {start:.3f});')
                        stand_actor(sc, actor, pose, start)
                elif kind == 'vat':
                    # Front lip stays below the chin; the front occludes legs only.
                    y = max(ny+12, ground-42)
                    sc['_stage_front'].setdefault(actor, []).append(_clip(eid, _shape('vat'), start, end, -77, y, 154, ground-y+8, 25))
                elif kind == 'straw':
                    js.append(f'tl.set("#{I}_headpos", {{ opacity: 0 }}, {start:.3f});')
                    # Upright in the unit frame, planted at the measured head x.
                    head_center = nx + (-1 if pose[1] == 'left' else 1)*41.737
                    sc['_stage_front'].setdefault(actor, []).append(_clip(eid, _shape('straw'), start, end, head_center-66, ground-94, 132, 94, 30))
                elif kind == 'drink':
                    finish = min(end, at+max(.35, b['dur']*.3))
                    duration = min(.27, max(.01, (finish-at)/2))
                    js.append(f'tl.set("#{I}_body", {{ scaleX: 1 }}, {at:.3f});')
                    js.append(f'tl.set(["#{I}_armR_hang", "#{I}_armR_point"], {{ opacity: 0 }}, {at:.3f});')
                    js.append(f'tl.set("#{I}_armR_palm", {{ opacity: 1 }}, {at:.3f});')
                    js.append(f'tl.set("#{I}_grip", {{ left: 42, top: 23 }}, {at:.3f});')
                    js.append(f'tl.set("#{I}_armR", {{ zIndex: 10 }}, {at:.3f});')
                    js.append(f'tl.fromTo("#{I}_armR", {{ rotation: 0 }}, {{ rotation: -135, duration: {duration:.3f}, ease: "power1.inOut", immediateRender: false }}, {at:.3f});')
                    js.append(f'tl.to("#{I}_armR", {{ rotation: 0, duration: {duration:.3f} }}, {max(at+duration,finish-duration):.3f});')
                    js.append(f'tl.set("#{I}_armR", {{ zIndex: 0 }}, {finish:.3f});')
                    js.append(f'tl.set("#{I}_armR_palm", {{ opacity: 0 }}, {finish:.3f});')
                    js.append(f'tl.set("#{I}_armR_hang", {{ opacity: 1 }}, {finish:.3f});')
                    js.append(f'tl.set("#{I}_grip", {{ left: 2, top: 49 }}, {finish:.3f});')
                elif kind == 'jump':
                    stand_actor(sc, actor, pose, at)
                    x0 = jumped.get(actor, offset)
                    direction = 1 if sc['x'][actor] < 800 else -1
                    x1 = x0+direction*120
                    jumped[actor] = x1
                    up = min(.16, max(.01, (end-at)*.4))
                    down = min(.22, max(.01, (end-at)*.6))
                    js.append(f'tl.fromTo("#{I}", {{ x: {x0:.3f}, y: 0 }}, {{ x: {x1:.3f}, y: -60, duration: {up:.3f}, ease: "power2.out", immediateRender: false }}, {at:.3f});')
                    js.append(f'tl.fromTo("#{I}", {{ y: -60 }}, {{ y: 0, duration: {down:.3f}, ease: "power2.in", immediateRender: false }}, {at+up:.3f});')
                    if stage.get('prop') and not any(s['kind'] == 'heated_seat' and s['seat'] == stage['prop'] for s in entries):
                        body, box = _fit_image(script, stage['prop'], 'plastic_stool', library, copy, sc['x'][actor]+sx*unit, hip_y+ground*unit, height=max(25, (ground-sy)*unit))
                        sc['_stage_world'].append(_clip(eid+'_support', body, start, end, *box))
                elif kind == 'door':
                    pid = stage['prop']
                    key = (sc['location'], pid)
                    old = door_cache.get(key)
                    if old is None:
                        # One physical position per prop/location, regardless of cast/cuts.
                        cx = sc['x'][actor]+(240 if sc['x'][actor] < 800 else -240)
                        old = {'state': 'open', 'x': min(1390, max(50, cx-80)), 'y': hip_y+ground*unit-650}
                    condition = {**old, 'state': stage['state']}
                    if old['state'] != stage['state'] and at > start:
                        _door(sc, eid+'_before', old, start, min(at, end))
                    transition = old['state'] != 'broken' and stage['state'] == 'broken'
                    _door(sc, eid, condition, max(start, at), end, transition)
                    if transition and at < end:
                        dx = condition['x']+80-(sc['x'][actor]+offset)
                        gas = eid+'_gas'
                        sc['_stage_front'].setdefault(actor, []).append(_clip(gas, _shape('gas'), at, min(end,at+.75), 0, -16, 100, 58, 22, 'transform-origin:0 50%;'))
                        js.append(f'tl.fromTo("#{gas}", {{ x: 0, scaleX: {-.2 if dx<0 else .2}, opacity: .9 }}, {{ x: {dx/unit:.3f}, scaleX: {-1.4 if dx<0 else 1.4}, opacity: 0, duration: .7, immediateRender: false }}, {at:.3f});')
                        js.append(f'tl.fromTo("#{eid}", {{ x: 0, y: 0, rotation: 0, opacity: 1 }}, {{ x: {380 if dx>0 else -380}, y: 60, rotation: {18 if dx>0 else -18}, opacity: 0, duration: .6, ease: "power2.in", immediateRender: false }}, {at:.3f});')
                    door_cache[key] = condition
                    explicit_doors.add(pid)
            for (location, pid), condition in door_cache.items():
                if location == sc['location']:
                    suppressed.add(pid)
                    if pid not in explicit_doors:
                        _door(sc, f'{sc["id"]}_stage_{b["i"]}_cached_door_{pid}', condition, start, end)
            for v in sc['beats']:
                if str(v['i']).split('_')[0] == str(b['i']):
                    v['_staging_props'] = sorted(suppressed)


def _door(sc, eid, condition, start, end, transition=False):
    if end <= start:
        return
    body = _shape('door')
    state = condition['state']
    if state == 'open':
        body = body.replace('<g data-part="lock">', '<g data-part="lock" opacity="0">')
    extra = ('transform:scaleX(.18);transform-origin:0 50%;' if state == 'open' else
             'opacity:0;' if state == 'broken' and not transition else '')
    sc['_stage_world'].append(_clip(eid, body, start, end, condition['x'], condition['y'], 160, 650, 0, extra))
