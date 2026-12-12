"""Optional, versioned contact cues for the existing beat renderer.

One cue splits visual state only. Narration, captions and measured WAVs remain
one original beat. No inference from narration and no silent pose substitutions.
"""
from copy import deepcopy
import math

VERSION = 'meme-cues-v1'
SPRITE_ONLY = {'butt', 'crawl', 'pick', 'fall', 'run'}
POSES = {'stand', 'sit', 'sit_ground', 'kneel', 'lie_back', 'lie_front', 'bend'} | SPRITE_ONLY


def validate_cues(script, faces, sprites, prop_sizes=None, *, allow_pending=False):
    errors = []
    version = script.get('compiler_version')
    beats = script.get('beats', [])
    if version is None:
        return ['cue requires compiler_version=' + VERSION] if any('cue' in b for b in beats) else []
    if version != VERSION:
        return ['Unsupported compiler_version']
    definitions = script.get('props', {})
    states, poses, previous = {}, {}, None
    for i, beat in enumerate(beats):
        here = script.get('scenes', {}).get(beat.get('scene'), {}).get('cast', [])
        if beat.get('scene') != previous:
            states = {p: s for p, s in states.items() if s.get('placement') == 'table'}
            poses = {c: 'stand' for c in here}
            previous = beat.get('scene')

        def update(change):
            if not isinstance(change, dict):
                errors.append(f'beats[{i}]: invalid prop patch'); return
            for pid, state in change.items():
                if isinstance(state, dict) and set(state) - {'placement', 'owner', 'near'}:
                    errors.append(f'beats[{i}]: unknown prop state field')
                if pid not in definitions or not isinstance(state, dict) or state.get('placement') not in ('held', 'table', 'hidden'):
                    errors.append(f'beats[{i}]: PLANNING_MISSING_PROP {pid}'); continue
                if state['placement'] == 'held' and state.get('owner') not in here:
                    errors.append(f'beats[{i}]: invalid owner for {pid}')
                    continue
                asset = definitions[pid].get('asset')
                if state['placement'] == 'held' and (prop_sizes or {}).get(asset, (0, ''))[1] == 'ground':
                    errors.append(f'beats[{i}]: UNSUPPORTED_HOLD {pid} needs a carrying pose, not floor placement')
                if state.get('near') is not None and state['near'] not in here:
                    errors.append(f'beats[{i}]: invalid near for {pid}')
                states[pid] = dict(state)

        def posture(change):
            if not isinstance(change, dict):
                errors.append(f'beats[{i}]: invalid pose'); return
            for cid, spec in change.items():
                kind = spec if isinstance(spec, str) else spec[0] if isinstance(spec, list) and spec else None
                if cid not in here or not isinstance(kind, str) or kind not in POSES:
                    errors.append(f'beats[{i}]: UNSUPPORTED_POSE {cid}'); continue
                arg = spec[1] if isinstance(spec, list) and len(spec) == 2 else None
                if arg is not None and not isinstance(arg, str):
                    errors.append(f'beats[{i}]: invalid pose argument'); continue
                if isinstance(spec, list) and not 1 <= len(spec) <= 2:
                    errors.append(f'beats[{i}]: invalid pose arguments')
                if ((kind == 'sit' and arg is not None and arg not in definitions)
                        or (kind in ('stand', 'sit_ground') and arg is not None)
                        or (kind in ('lie_back', 'lie_front', 'fall') and arg not in (None, 'left', 'right'))
                        or (kind in ('bend', 'butt', 'crawl', 'pick', 'run', 'kneel') and arg is not None and arg not in here and arg not in ('left', 'right'))):
                    errors.append(f'beats[{i}]: invalid pose argument')
                key = (script['cast'][cid]['costume'], kind)
                if kind in SPRITE_ONLY and key not in sprites:
                    errors.append(f'beats[{i}]: UNSUPPORTED_POSE {cid}/{kind}')
                poses[cid] = kind
            held = {}
            for pid, state in states.items():
                if state.get('placement') != 'held': continue
                cid = state.get('owner')
                if cid in held:
                    errors.append(f'beats[{i}]: one hand cannot hold both {held[cid]} and {pid}')
                held[cid] = pid
                kind = poses.get(cid, 'stand')
                item = sprites.get((script.get('cast', {}).get(cid, {}).get('costume'), kind))
                if item is not None and not item.get('hand_r'):
                    errors.append(f'beats[{i}]: MISSING_ATTACHMENT {cid}/{kind}/{pid}')

        update(beat.get('props', {})); posture(beat.get('pose', {}))
        cue = beat.get('cue')
        if cue is None and 'cue' not in beat: continue
        if not isinstance(cue, dict):
            errors.append(f'beats[{i}]: invalid cue'); continue
        if set(cue) - {'at', 'actor_id', 'act', 'target_prop', 'pose', 'emo', 'props'}:
            errors.append(f'beats[{i}]: unknown cue field')
        at = cue.get('at')
        if type(at) not in (float, int) or not math.isfinite(at) or not 0 <= at <= 1:
            errors.append(f'beats[{i}]: invalid cue.at')
        actor = cue.get('actor_id', beat.get('focus') if beat.get('who') == 'N' else beat.get('who'))
        if not isinstance(actor, str) or actor not in here:
            errors.append(f'beats[{i}]: cue actor absent'); continue
        act = cue.get('act')
        if act is not None and act not in ('press', 'fall', 'transfer'):
            errors.append(f'beats[{i}]: unsupported cue action')
        target = cue.get('target_prop')
        old = states.get(target, {}) if isinstance(target, str) else {}
        if act and (not isinstance(target, str) or target not in definitions or old.get('placement') not in ('table', 'held')):
            errors.append(f'beats[{i}]: PLANNING_MISSING_PROP target {target}')
            continue
        if act and not isinstance(definitions[target].get('asset'), str) and not (allow_pending and act=='transfer'):
            errors.append(f'beats[{i}]: PLANNING_MISSING_PROP target has no image')
        emotions = cue.get('emo', {})
        if not isinstance(emotions, dict) or any(c not in here or not isinstance(f, str) or f not in faces for c, f in emotions.items()):
            errors.append(f'beats[{i}]: invalid cue emotion')
        patches = cue.get('props', {})
        if act == 'press':
            if definitions[target].get('asset') != 'smartphone' or old.get('placement') != 'held' or old.get('owner') == actor or any(poses.get(c) != 'stand' for c in (actor, old.get('owner'))):
                errors.append(f'beats[{i}]: UNSUPPORTED_CONTACT press needs a standing partner holding the target')
            if isinstance(patches, dict) and target in patches and patches[target] != old:
                errors.append(f'beats[{i}]: UNSUPPORTED_CONTACT pressed target must stay in its holder\'s hand')
        if act == 'transfer':
            new = patches.get(target, {}) if isinstance(patches, dict) else {}
            if not isinstance(new, dict) or old.get('placement') != 'held' or new.get('placement') != 'held' or new.get('owner') == old.get('owner'):
                errors.append(f'beats[{i}]: transfer needs distinct donor and receiver')
            elif any(not isinstance(c, str) or poses.get(c) != 'stand' for c in (old.get('owner'), new.get('owner'))):
                errors.append(f'beats[{i}]: UNSUPPORTED_CONTACT transfer needs standing partners')
            elif actor not in (old.get('owner'), new.get('owner')):
                errors.append(f'beats[{i}]: transfer actor must be donor or receiver')
        landing = cue.get('pose', {})
        if act == 'fall':
            spec = landing.get(actor) if isinstance(landing, dict) else None
            kind = spec if isinstance(spec, str) else spec[0] if isinstance(spec, list) and spec else None
            if kind not in ('lie_back', 'lie_front', 'fall'):
                errors.append(f'beats[{i}]: fall needs supported landing pose')
            if poses.get(actor) != 'stand':
                errors.append(f'beats[{i}]: UNSUPPORTED_CONTACT fall starts from standing')
        update(cue.get('props', {})); posture(cue.get('pose', {}))
        if act in ('press', 'transfer'):
            participants = (old.get('owner'), actor if act == 'press' else states.get(target, {}).get('owner'))
            if any(not isinstance(c, str) or poses.get(c) != 'stand' for c in participants):
                errors.append(f'beats[{i}]: UNSUPPORTED_CONTACT partners must remain standing through contact')
    return errors


def expand_beats(beats, enabled=False):
    result = []
    for original in beats:
        beat = deepcopy(original)
        cue = beat.get('cue') if enabled else None
        if not cue:
            result.append(beat); continue
        contact = beat['start'] + beat['dur'] * cue['at']
        anticipation = .5 if cue.get('act') == 'fall' else .28
        if contact - beat['start'] < anticipation or beat['display_end'] - contact < .55:
            raise ValueError('CUE_TIMING: contact needs anticipation (0.5s fall / 0.28s other) and 0.55s recovery')
        beat['_has_cue'] = True
        beat['end'] = beat['display_end'] = contact
        beat.pop('punch', None); beat.pop('react', None)
        result.append(beat)
        after = {**deepcopy(original), 'i': str(original['i']) + '_cue', 'start': contact,
                 '_visual_only': True, '_has_cue': True, '_cue': deepcopy(cue),
                 '_source_start': original['start'],
                 '_reaction_time': contact + (.24 if cue.get('act') == 'press' else 0),
                 '_before_props': deepcopy(beat.get('_prop_states', {})),
                 'props': deepcopy(cue.get('props', {})), 'pose': deepcopy(cue.get('pose', {})),
                 'emo': deepcopy(cue.get('emo', {})), 'act': []}
        result.append(after)
    return result
