"""Reusable library effects attached to a character, timed from measured beats."""
import math

ANCHORS = {'hips': (-26, -16, 58, 70), 'mouth': (7, -103, 50, 40),
           'head': (-32, -150, 65, 55), 'ground': (-62, 18, 125, 65),
           'background': (-90, -140, 180, 150)}
DEFAULTS = {'flames': ('hips', 'whoosh'), 'smoke_puff': ('mouth', None),
            'water_splash': ('ground', 'impact'), 'star_ring': ('hips', 'impact')}


def validate_effects(script, library):
    errors = []
    for i, beat in enumerate(script.get('beats', [])):
        effects = beat.get('fx', [])
        if not isinstance(effects, list) or len(effects) > 4:
            errors.append(f'beats[{i}]: fx needs up to four effects'); continue
        here = script.get('scenes', {}).get(beat.get('scene'), {}).get('cast', [])
        for fx in effects:
            if not isinstance(fx, dict):
                errors.append(f'beats[{i}]: invalid effect'); continue
            kind, actor = fx.get('kind'), fx.get('actor')
            if not isinstance(kind, str) or kind not in library or actor not in here:
                errors.append(f'beats[{i}]: unknown effect asset or actor'); continue
            anchor = fx.get('anchor', DEFAULTS.get(kind, ('head', None))[0])
            if not isinstance(anchor, str) or anchor not in ANCHORS:
                errors.append(f'beats[{i}]: invalid effect anchor')
            for key, default, lo, hi in (('at', 0, 0, 1), ('opacity', .85, .1, 1), ('scale', 1, .25, 2)):
                n = fx.get(key, default)
                if type(n) not in (float, int) or not math.isfinite(n) or not lo <= n <= hi:
                    errors.append(f'beats[{i}]: invalid effect {key}')
    return errors


def layer(scene, actor, original_beats, library, copy, js, sfx):
    html = []
    indices = {b['i'] for b in scene['beats'] if isinstance(b['i'], int)}
    for i in sorted(indices):
        beat = original_beats[i]
        for n, fx in enumerate(beat.get('fx', [])):
            if fx['actor'] != actor: continue
            kind = fx['kind'];anchor, sound = DEFAULTS.get(kind, ('head', None))
            x, y, w, h = ANCHORS[fx.get('anchor', anchor)]
            scale = fx.get('scale', 1);w *= scale;h *= scale
            start = beat['start'] + beat['dur'] * fx.get('at', 0)
            end = min(beat['display_end'], scene['end'])
            if end <= start: continue
            eid = f'{scene["id"]}_{actor}_fx_{i}_{n}'
            src = copy(library[kind], 'fx_' + kind + '.png')
            opacity = fx.get('opacity', .85)
            html.append(f'<div id="{eid}" class="clip" data-start="{start:.3f}" data-duration="{end-start:.3f}" '
                        f'style="position:absolute;left:{x:.2f}px;top:{y:.2f}px;width:{w:.2f}px;height:{h:.2f}px;z-index:20;opacity:{opacity}">'
                        f'<img src="{src}" alt="" style="width:100%;height:100%;object-fit:contain"></div>')
            # Absolute, seek-safe flicker; parent pose makes it follow running bodies.
            count = max(0, int((end-start)/.16)-1)
            js.append(f'tl.fromTo("#{eid}", {{ scaleY: .9 }}, {{ scaleY: 1.08, duration: .16, yoyo: true, repeat: {count}, ease: "sine.inOut", immediateRender: false }}, {start:.3f});')
            if sound: sfx.append((sound, start, .65))
    return ''.join(html)
