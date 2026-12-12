"""Catalog-grounded contract for the reusable MemeStudio HyperFrames engine.

This module performs no generation, speech, rendering, or network work. The same
validated script can be previewed manually or handed to the automatic pipeline.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from pathlib import Path

from .meme_contract import MUSIC_PROMPT, MemeScriptError

ACTIONS = {'walk_in': 1, 'gesture': 1, 'angry': 1, 'shock': 1, 'tremble': 1,
           'press': 1, 'look_up': 1, 'point': 2, 'lean': 2, 'ding': 0}
IDENTIFIER = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,63}$', re.ASCII)
SPEED = 1.15
# Body poses of the memestudio engine (docs/huong-dan-video-hoat-hinh.md 4.3a). Poses drawn per costume fall back to
# the closest rig pose when that costume has no drawing yet, so an automatic job never stops on a missing sheet.
POSES = ('stand', 'sit', 'sit_ground', 'kneel', 'lie_back', 'lie_front', 'bend', 'butt', 'crawl', 'pick', 'fall', 'run')
SPRITE_FALLBACK = {'butt': 'bend', 'crawl': 'kneel', 'pick': 'bend', 'fall': 'lie_back', 'run': 'stand'}
POSE_SPRITES_FILE = Path(__file__).resolve().parents[1] / 'memestudio' / 'assets' / 'rig' / 'poses' / 'poses.json'


def drawn_poses():
    try:
        import json
        return {(i['costume'], i['pose']) for i in json.loads(POSE_SPRITES_FILE.read_text(encoding='utf-8'))['items']}
    except (OSError, ValueError, KeyError):
        return set()


def clean_pose(spec, actor, here, props, costume, drawn):
    """Validated (kind, arg) for one actor, or None; drawn-only poses degrade when the costume lacks a drawing."""
    kind, arg = (spec, None) if isinstance(spec, str) else (tuple((spec + [None])[:2]) if isinstance(spec, list) and 1 <= len(spec) <= 2 else (None, None))
    if kind not in POSES:
        return None
    if kind == 'sit':
        arg = arg if arg in props else None
    elif kind in ('bend', 'butt', 'crawl', 'pick', 'run', 'kneel'):
        arg = arg if (arg in here and arg != actor) or arg in ('left', 'right') else None
    elif kind in ('lie_back', 'lie_front', 'fall'):
        arg = arg if arg in ('left', 'right') else None
    else:
        arg = None
    if kind in SPRITE_FALLBACK and (costume, kind) not in drawn:
        kind = SPRITE_FALLBACK[kind]
        if kind in ('stand', 'lie_back'):
            arg = None
    return [kind, arg] if arg is not None else kind
PACING = {'start': .15, 'gap': .12, 'react': .45, 'tail': .6}


def _identifier(value):
    return isinstance(value, str) and bool(IDENTIFIER.fullmatch(value))


def _known(value, options):
    return isinstance(value, str) and value in options


def _text(value):
    return ' '.join(value.split()) if isinstance(value, str) else ''


def beat_range(seconds):
    try:
        value = float(seconds)
    except (TypeError, ValueError, OverflowError) as error:
        raise MemeScriptError('duration_seconds must be a positive finite number') from error
    if not math.isfinite(value) or value <= 0:
        raise MemeScriptError('duration_seconds must be a positive finite number')
    target = max(4, round(value / 2.5))
    return max(2, math.floor(target * .75)), max(4, math.ceil(target * 1.25)), target


class AnimationCatalog:
    """Read the engine's actual wardrobe, face and background catalogs.

    ``root`` accepts the repository root or its ``memestudio`` directory.
    ``assets`` maps absolute paths to content SHA256 hashes; ``fingerprint``
    refreshes these hashes, including the reusable engine's source files.
    """
    def __init__(self, root=None):
        root = Path(root) if root is not None else Path(__file__).resolve().parents[1]
        self.root = (root if (root / 'assets/rig').is_dir() else root / 'memestudio').resolve()
        pack = self.root / 'assets'
        try:
            wardrobe = json.loads((pack / 'rig/wardrobe/wardrobe.json').read_text(encoding='utf-8'))
            faces = json.loads((pack / 'rig/faces/faces.json').read_text(encoding='utf-8'))
            items = wardrobe['items']
            self.costumes = {i['id']: i for i in items if i['kind'] == 'costume' and _identifier(i['id'])}
            self.accessories = {i['id']: i for i in items if i['kind'] != 'costume' and _identifier(i['id'])}
            self.faces = {k: v for k, v in faces['faces'].items() if _identifier(k)}
            self.backgrounds = {p.stem: p.resolve() for p in sorted((pack / 'backgrounds').glob('*.png'))
                                if _identifier(p.stem)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise MemeScriptError(f'Cannot load animation catalog: {error}') from error
        if not self.costumes or not self.faces or not self.backgrounds:
            raise MemeScriptError('Animation catalog needs costumes, faces and backgrounds')
        self.props = {}
        self.effects = {}
        from memestudio.engine.prop_layer import load_sizes
        self.prop_sizes = load_sizes(pack / 'prop_sizes.json')
        try:
            self.sprites = {(i['costume'], i['pose']): i for i in
                            json.loads((pack / 'rig/poses/poses.json').read_text(encoding='utf-8'))['items']}
        except (OSError, ValueError, KeyError, TypeError):
            self.sprites = {}
        library = self.root.parent/'assets/Meme_Animation_Asset_Pack/catalog/library.json'
        if library.is_file():
            for item in json.loads(library.read_text(encoding='utf8')).get('items',[]):
                if item.get('kind')=='fx' and _identifier(item.get('id','')):
                    fx_path=(library.parent/item['file']).resolve()
                    if fx_path.is_relative_to(library.parent.resolve()) and fx_path.is_file():self.effects[item['id']]=fx_path
                if item.get('kind')=='prop' and _identifier(item.get('id','')):
                    path=(library.parent/item['file']).resolve()
                    if path.is_relative_to(library.parent.resolve()) and path.is_file():self.props[item['id']]=path
        for path in (pack/'props').glob('*.png'):
            if _identifier(path.stem):self.props.setdefault(path.stem,path.resolve())
        self.assets = {}
        self._refresh_assets()

    def _refresh_assets(self):
        paths = [p for section in ('rig', 'backgrounds', 'sfx')
                 for p in (self.root / 'assets' / section).rglob('*') if p.is_file()]
        paths += list((self.root / 'engine').glob('*.py'))
        paths += [self.root / name for name in ('package.json', 'package-lock.json')
                  if (self.root / name).is_file()]
        try:
            self.assets = {p.resolve(): hashlib.sha256(p.read_bytes()).hexdigest()
                           for p in sorted(set(paths))}
        except OSError as error:
            raise MemeScriptError(f'Cannot fingerprint animation catalog: {error}') from error

    def fingerprint(self):
        self._refresh_assets()
        payload = [(p.relative_to(self.root).as_posix(), digest) for p, digest in self.assets.items()]
        payload += [('prop:'+key,hashlib.sha256(path.read_bytes()).hexdigest()) for key,path in sorted(self.props.items())]
        payload += [('fx:'+key,hashlib.sha256(path.read_bytes()).hexdigest()) for key,path in sorted(self.effects.items())]
        return hashlib.sha256(json.dumps(payload, separators=(',', ':')).encode()).hexdigest()

    def describe_for_prompt(self, *, include_cues=False):
        """Describe legacy capabilities; cue guidance is an explicit caller opt-in.

        Automatic story generation keeps the default until cue pilots are reviewed.
        """
        description = {'costumes': sorted(self.costumes), 'accessories': sorted(self.accessories),
                       'faces': sorted(self.faces), 'backgrounds': sorted(self.backgrounds),
                       'actions_actor_arity': ACTIONS, 'props': sorted(self.props),
                       'effects': {'assets':sorted(self.effects), 'beat_field':'fx',
                                   'example':{'kind':'flames','actor':'actor_id','anchor':'hips','at':.25},
                                   'anchors':['hips','mouth','head','ground','background']}}
        if include_cues:
            from memestudio.engine.action_cues import VERSION
            description['cue_contract'] = {
                'compiler_version': VERSION,
                'actions': ['press', 'fall', 'transfer'],
                'poses': list(POSES), 'sprite_required': sorted(SPRITE_FALLBACK),
                'cue': {'at': 'number 0..1', 'actor_id': 'optional if focus/who identifies one actor',
                        'act': 'optional: press|fall|transfer', 'target_prop': 'existing prop ID for an action',
                        'pose': 'optional {actor_id: pose spec}', 'emo': 'optional {actor_id: face ID}',
                        'props': 'optional PATCH {prop_id: state}'},
                'sprites': [{'costume': costume, 'pose': pose, 'hand_r': item.get('hand_r')}
                            for (costume, pose), item in sorted(self.sprites.items())],
                'guidance': (
                    'Explicit opt-in only: set top-level compiler_version; do not enable for automatic jobs '
                    'until pilots are reviewed. Legacy beat fields describe setup; optional cue describes '
                    'one timed change. cue.props is a PATCH: omitted props retain their state. '
                    'Use only catalog poses and faces; unsupported sprites and held poses without hand_r '
                    'are errors, never substitute stand. press only supports a renderable smartphone held '
                    'by a different standing partner; table targets, self-held targets and invented speaker '
                    'buttons are unsupported. At press contact, keep the target held by the same owner '
                    'and both partners standing; do not hide, move or hand off the phone in that cue. '
                    'Its emotion reaction occurs 0.24s after contact. '
                    'transfer needs one renderable target_prop already held by the donor, with cue.props '
                    'changing its owner to the receiver; actor_id must be donor or receiver. Both contact '
                    'partners must already use rig stand before anticipation; cue.pose stand at contact '
                    'cannot repair a nonstanding setup. The receiver approaches during the 0.28s before '
                    'contact. fall must start from standing, with target_prop identifying its physical cause and a landing pose '
                    'lie_back/lie_front/fall; stand is not a landing. Reject unsupported staging before render.'),
            }
        return json.dumps(description, ensure_ascii=False)




def validate(data, catalog, request, lenient=False, *, metadata_only=False, enforce_beat_count=True, planning=False):
    """Return a plain engine script, applying deterministic bounded local repair.

    Strict mode reports invalid structures/references together as MemeScriptError.
    Missing emotions and duplicate visual identities are filled locally in either
    mode. Lenient mode drops invalid actions and uses stable catalog defaults;
    it never fabricates narrative text or makes another model call.
    """
    if not isinstance(data, dict):
        raise MemeScriptError('JSON object required')
    beats = data.get('beats')
    cue_requested = 'compiler_version' in data or (isinstance(beats, list) and any(
        isinstance(beat, dict) and 'cue' in beat for beat in beats))
    compiler_meta = {}
    if cue_requested:
        from memestudio.engine.action_cues import VERSION, validate_cues
        if data.get('compiler_version') != VERSION:
            raise MemeScriptError(f'compiler_version must be {VERSION!r} for cues')
        compiler_meta = {'compiler_version': VERSION}
    if not metadata_only and (not isinstance(beats, list) or not beats):
        raise MemeScriptError('beats must be a non-empty list')
    problems = []
    def bad(message):
        problems.append(message)

    low, high, _ = beat_range(request.get('duration_seconds', 60))
    if not metadata_only and enforce_beat_count and not low <= len(beats) <= high:
        bad(f'need {low}-{high} beats, got {len(beats)}')
    voice = _text(request.get('voice_id'))
    if not voice:
        raise MemeScriptError('request.voice_id is required')
    costume_ids = sorted(catalog.costumes)
    face_default = 'noi' if 'noi' in catalog.faces else sorted(catalog.faces)[0]
    bg_default = 'bg_living_room' if 'bg_living_room' in catalog.backgrounds else sorted(catalog.backgrounds)[0]
    def _clean_band_line(text_val: str, default_val: str = '') -> str:
        s = _text(text_val).strip()
        if not s:
            s = default_val
        return s.upper().rstrip('.,:;!?-')

    bands = {}
    for field in ('title', 'payoff'):
        value = data.get(field)
        if not (isinstance(value, list) and len(value) == 2 and all(_text(v) for v in value)):
            bad(f'{field} must contain exactly two nonempty strings')
            if isinstance(value, list):
                lines = [_text(v) for v in value if _text(v)]
            else:
                lines = [_text(value)] if _text(value) else []
            if not lines:
                lines = [_text(request.get('idea')) or 'CHUYỆN GẤU TRÚC']
            if len(lines) == 1:
                words = lines[0].split()
                middle = max(1, len(words) // 2)
                lines = [' '.join(words[:middle]), ' '.join(words[middle:]) or 'CÁI KẾT BẤT NGỜ']
            value = lines[:2]
        bands[field] = [_clean_band_line(v, 'MEME' if field == 'title' else 'CÁI KẾT') for v in value]

    raw_cast = data.get('cast')
    if not isinstance(raw_cast, dict) or not raw_cast:
        bad('cast must be a non-empty object')
        raw_cast = {'toi': {}}
    cast, identities = {}, set()
    for cid, card in raw_cast.items():
        if not _identifier(cid) or cid == 'N':
            bad(f'unsafe cast ID: {cid!r}')
            continue
        if not isinstance(card, dict):
            bad(f'cast.{cid} must be an object')
            card = {}
        costume = card.get('costume')
        if not _known(costume, catalog.costumes):
            bad(f'cast.{cid}: unknown costume')
            costume = costume_ids[len(cast) % len(costume_ids)]
        acc = card.get('acc', [])
        if not isinstance(acc, list):
            bad(f'cast.{cid}.acc must be a list')
            acc = []
        clean_acc = []
        for a in acc:
            aid = a.get('id') if isinstance(a, dict) else a
            if isinstance(aid, str) and _known(aid, catalog.accessories):
                clean_acc.append(a)
            else:
                bad(f'cast.{cid}: unknown accessory')
        acc = clean_acc
        face = card.get('face', face_default)
        if not _known(face, catalog.faces):
            bad(f'cast.{cid}: unknown face')
            face = face_default
        acc_ids = tuple(sorted((a.get('id') if isinstance(a, dict) else a) or '' for a in acc))
        identity = (costume, acc_ids)
        if identity in identities:
            for replacement in costume_ids:
                identity = (replacement, acc_ids)
                if identity not in identities:
                    costume = replacement
                    break
            else:
                for accessory in sorted(catalog.accessories):
                    candidate = sorted(set(list(acc_ids) + [accessory]))
                    identity = (costume, tuple(candidate))
                    if identity not in identities:
                        acc = list(acc) + [accessory]
                        break
                else:
                    raise MemeScriptError('Not enough catalog assets to distinguish cast')
        identities.add(identity)
        entry = {'name': _text(card.get('name')) or cid, 'costume': costume,
                 'acc': acc, 'face': face, 'voice': voice}
        if 'costume_offset' in card:
            entry['costume_offset'] = card['costume_offset']
        if 'acc_offsets' in card:
            entry['acc_offsets'] = card['acc_offsets']
        cast[cid] = entry
    if not cast:
        cast['toi'] = {'name': 'Tôi', 'costume': costume_ids[0], 'acc': [], 'face': face_default, 'voice': voice}

    raw_scenes = data.get('scenes')
    if not isinstance(raw_scenes, dict) or not raw_scenes:
        bad('scenes must be a non-empty object')
        raw_scenes = {'canh_1': {}}
    scenes = {}
    for sid, scene in raw_scenes.items():
        if not _identifier(sid):
            bad(f'unsafe scene ID: {sid!r}')
            continue
        if not isinstance(scene, dict):
            bad(f'scenes.{sid} must be an object')
            scene = {}
        bg = scene.get('bg')
        if not _known(bg, catalog.backgrounds):
            bad(f'scenes.{sid}: unknown background')
            bg = bg_default
        here = scene.get('cast')
        if not isinstance(here, list):
            bad(f'scenes.{sid}.cast must be a list')
            here = []
        if not 1 <= len(here) <= 3 or any(not _known(c, cast) for c in here):
            bad(f'scenes.{sid}.cast needs 1-3 known actors')
        here = list(dict.fromkeys(c for c in here if _known(c, cast)))[:3]
        scenes[sid] = {'bg': bg, 'cast': here or list(cast)[:3]}
    if not scenes:
        scenes['canh_1'] = {'bg': bg_default, 'cast': list(cast)[:3]}

    props={}
    raw_props=data.get('props',{})
    if not isinstance(raw_props,dict):raise MemeScriptError('props must be an object')
    for pid,card in raw_props.items():
        if not _identifier(pid) or not isinstance(card,dict):raise MemeScriptError('Invalid prop ID/definition')
        aid=card.get('asset');label=_text(card.get('label'))
        if aid is not None and not _known(aid,catalog.props):raise MemeScriptError('Unknown prop asset')
        if not label:raise MemeScriptError('A prop needs a display label')
        props[pid]={'asset':aid,'label':label[:64]}
        if 'layout' in card or 'layout_preset' in card:
            from memestudio.engine.prop_layer import prop_layout
            prop_layout(pid,card)
            if 'layout' in card:props[pid]['layout']=copy.deepcopy(card['layout'])
            if 'layout_preset' in card:
                if not isinstance(card['layout_preset'],str):raise MemeScriptError('Invalid prop layout preset')
                props[pid]['layout_preset']=card['layout_preset']
    prop_meta={'props':props} if 'props' in data else {}

    if metadata_only:
        if problems and not lenient:
            raise MemeScriptError('; '.join(problems[:40]))
        return {**bands, **PACING, **prop_meta, **compiler_meta, 'speed': SPEED, 'narrator_voice': voice,
                'cast': cast, 'scenes': scenes, 'adaptation_note': _text(data.get('adaptation_note'))}

    normalized = []
    drawn = drawn_poses()
    for index, beat in enumerate(beats[:high] if lenient and enforce_beat_count else beats):
        where = f'beats[{index}]'
        if not isinstance(beat, dict):
            bad(f'{where} must be an object')
            continue
        text = _text(beat.get('text'))
        if not text:
            bad(f'{where}.text must be nonempty text')
            continue
        scene = beat.get('scene')
        if not _known(scene, scenes):
            bad(f'{where}: unknown scene')
            scene = next(iter(scenes))
        here = scenes[scene]['cast']
        who = beat.get('who')
        if who != 'N' and not _known(who, here):
            bad(f'{where}: who must be N or an actor in scene')
            who = 'N'
        focus = beat.get('focus', who if who != 'N' else here[0])
        if not _known(focus, here):
            bad(f'{where}: focus must be an actor in scene')
            focus = who if who != 'N' else here[0]
        raw_emo = beat.get('emo', {})
        if not isinstance(raw_emo, dict):
            bad(f'{where}.emo must be an object')
            raw_emo = {}
        if any(not _known(cid, here) or not _known(face, catalog.faces) for cid, face in raw_emo.items()):
            bad(f'{where}: invalid emotion actor or face')
        emo = {cid: raw_emo[cid] if _known(raw_emo.get(cid), catalog.faces) else cast[cid]['face'] for cid in here}
        raw_act = beat.get('act', [])
        if not isinstance(raw_act, list):
            bad(f'{where}.act must be a list')
            raw_act = []
        act = []
        for action in raw_act:
            valid = isinstance(action, list) and bool(action) and _known(action[0], ACTIONS)
            if valid:
                if action[0] == 'ding':
                    valid = len(action) == 2 and type(action[1]) is int and 1 <= action[1] <= 6
                else:
                    valid = len(action) == ACTIONS[action[0]] + 1 and all(_known(c, here) for c in action[1:])
            if valid:
                act.append(list(action))
            else:
                bad(f'{where}: invalid action or arity {action!r}')
        punch = beat.get('punch')
        if isinstance(punch,dict) and 'actor' in punch:
            if 'who' in punch and punch['who']!=punch['actor']:
                raise MemeScriptError('Reaction actor and who conflict')
            punch={**punch,'who':punch['actor']}
        if punch is not None:
            if not (isinstance(punch, dict) and _known(punch.get('who'), here)
                    and _known(punch.get('face'), catalog.faces)):
                bad(f'{where}: invalid punch actor or face')
                punch = None
            else:
                punch = {'who': punch['who'], 'face': punch['face']}
        normalized.append({'scene': scene, 'who': who, 'focus': focus, 'text': text,
                           'emo': emo, 'act': act, 'punch': punch})
        if 'cue' in beat:
            normalized[-1]['cue'] = copy.deepcopy(beat['cue'])
        if 'fx' in beat:
            normalized[-1]['fx'] = copy.deepcopy(beat['fx'])
        if 'stage' in beat:
            normalized[-1]['stage'] = copy.deepcopy(beat['stage'])
        if 'background' in beat:
            if not _known(beat['background'],catalog.backgrounds):raise MemeScriptError('Unknown beat background')
            normalized[-1]['background']=beat['background']
        for field in ('pause_before','pause_after','reaction_seconds'):
            if field in beat:
                value=beat[field]
                if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=2:raise MemeScriptError('Comic pause must be finite, 0–2 seconds')
                normalized[-1][field]=value
        if 'props' in beat:
            values=beat['props']
            if not isinstance(values,dict):raise MemeScriptError('Beat props must be an object')
            clean={}
            for pid,value in values.items():
                if pid not in props or not isinstance(value,dict) or value.get('placement') not in ('held','table','hidden'):raise MemeScriptError('Invalid prop placement')
                owner=value.get('owner')
                if value['placement']=='held' and not _known(owner,here):raise MemeScriptError('Held prop requires an actor in the current scene')
                if owner is not None and not _known(owner,cast):raise MemeScriptError('Unknown prop actor')
                clean[pid]={'placement':value['placement'],'owner':owner}
                if value.get('near') is not None:
                    if not _known(value['near'],here):raise MemeScriptError('Prop near: actor must be in the current scene')
                    clean[pid]['near']=value['near']
            normalized[-1]['props']=clean
        if 'pose' in beat:
            values=beat['pose']
            if not isinstance(values,dict):raise MemeScriptError('Beat pose must be an object of actor: pose')
            poses={}
            for cid,spec in values.items():
                if cue_requested:
                    # The engine validates exact setup specs, including sprite support.
                    poses[cid] = copy.deepcopy(spec)
                    continue
                if not _known(cid,here):
                    bad(f'{where}: pose for an actor not in the scene: {cid}');continue
                value=clean_pose(spec,cid,here,props,cast[cid].get('costume'),drawn)
                if value is None:bad(f'{where}: unknown pose {spec!r}')
                else:poses[cid]=value
            if poses:normalized[-1]['pose']=poses
        if 'notes' in beat:
            notes=beat['notes']
            if not isinstance(notes,list):raise MemeScriptError('State notes must be a list')
            clean_notes=[]
            for note in notes:
                if not isinstance(note,dict) or not _known(note.get('prop'),props) or not _text(note.get('text')):raise MemeScriptError('State note requires a known prop and text')
                clean_notes.append({'prop':note['prop'],'text':_text(note['text'])[:120]})
            normalized[-1]['notes']=clean_notes
    if problems and not lenient:
        raise MemeScriptError('; '.join(problems[:40]))
    if len(normalized) < 2:
        raise MemeScriptError('Script has fewer than two usable beats; narrative text cannot be repaired locally')
    script = {**bands, **PACING, **prop_meta, **compiler_meta, 'speed': SPEED, 'narrator_voice': voice,
              'cast': cast, 'scenes': scenes, 'beats': normalized,
              'adaptation_note': _text(data.get('adaptation_note'))}
    if cue_requested:
        # Check original setup too: normalization must not erase invalid fields/references.
        cue_problems = validate_cues(data, catalog.faces, catalog.sprites, catalog.prop_sizes, allow_pending=planning)
        if not cue_problems:
            cue_problems = validate_cues(script, catalog.faces, catalog.sprites, catalog.prop_sizes, allow_pending=planning)
        if cue_problems:
            raise MemeScriptError('; '.join(cue_problems[:40]))
    if any('fx' in b for b in normalized):
        from memestudio.engine.scene_fx import validate_effects
        fx_problems=validate_effects(script,catalog.effects)
        if fx_problems:raise MemeScriptError('; '.join(fx_problems[:40]))
    if any('stage' in b for b in normalized):
        from memestudio.engine.scene_staging import validate_staging
        stage_problems=validate_staging(script)
        if stage_problems:raise MemeScriptError('; '.join(stage_problems[:40]))
    return script


def to_checkpoint(script, catalog_fingerprint):
    """Expose engine beats as ordinary storyboard narration for existing stages."""
    scenes = [{'scene_id': f'meme-{index:04}', 'narration': beat['text'], 'narration_lines': [beat['text']],
               'animation_beat': index} for index, beat in enumerate(script['beats'])]
    return {'title': ' '.join(script['title']), 'narration': ' '.join(b['text'] for b in script['beats']),
            'scenes': scenes, 'animation_script': script, 'meme_engine': 'hyperframes',
            'meme': {'version': 2, 'engine': 'hyperframes', 'catalog': catalog_fingerprint,
                     'hook': ' '.join(script['title']), 'payoff': ' '.join(script['payoff']),
                     'music_prompt': MUSIC_PROMPT, 'adaptation_note': script.get('adaptation_note', '')}}

