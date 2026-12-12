"""Resolve visible missing props after TTS, inside the existing images GPU stage.

Uses the existing image graph, Comfy receipt and registered PNG library only.
The caller owns stage scheduling and persistence of the returned script.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

from . import meme_editor, providers
from .core import Cancelled, PermanentError, digest
from .meme_pipeline import _log, _save
from .paths import DATA_ROOT

MAX_GENERATED_PROPS = 8
STYLE = 'meme-flat-2d-literal-v1'
BUILTINS = {'vat', 'door', 'straw'}
STAGES = BUILTINS | {'bed', 'heated_seat', 'drink', 'jump'}


def _visible_props(script):
    """Track placement patches; builtins consume their matching card per beat."""
    visible, states = set(), {}
    previous = None
    for beat in script.get('beats', []):
        if beat.get('scene') != previous:
            states = {k: v for k, v in states.items() if isinstance(v, dict) and v.get('placement') == 'table'}
            previous = beat.get('scene')
        stages = beat.get('stage', [])
        if not isinstance(stages, list):
            raise PermanentError('Auto props: beat.stage must be a list of recipes; repair the script.')
        consumed, required = set(), set()
        for stage in stages:
            if not isinstance(stage, dict) or stage.get('kind') not in STAGES:
                raise PermanentError(f'Auto props: unknown stage recipe {stage!r}; repair the script.')
            kind = stage['kind']
            fields = ('prop', 'seat', 'pot') if kind == 'heated_seat' else ('prop',)
            for field in fields:
                pid = stage.get(field)
                if pid is None:
                    continue
                if not isinstance(pid, str) or not pid:
                    raise PermanentError(f'Auto props: invalid stage.{field}; declare a prop ID.')
                if kind in BUILTINS:
                    consumed.add(pid)
                elif kind != 'jump':
                    required.add(pid)
        for patch in (beat.get('props', {}), beat.get('cue', {}).get('props', {})):
            if not isinstance(patch, dict):
                raise PermanentError('Auto props: props placement must be an object; repair the script.')
            states.update(patch)
            visible.update(pid for pid, state in states.items()
                           if isinstance(state, dict) and state.get('placement') in ('held', 'table')
                           and pid not in consumed)
        visible.update(required)
    return visible


def _normalized(label):
    return ' '.join(label.split()) if isinstance(label, str) else ''


def _prompt(label, pid):
    template = meme_editor.build_prop_prompt(label, pid)
    # The editor template guesses translations from ID substrings. Retain its
    # style constraints but put the literal Vietnamese subject back verbatim.
    return template['prompt_vi'].replace(
        '- Vật thể: ' + template['subject_vi'], '- Vật thể: ' + label, 1
    ).replace('512x512', '1024x1024', 1)


def _registered_path(item):
    """Resolve catalog data under the real library roots, never cache JSON paths."""
    if not isinstance(item, dict):
        return None
    relative = item.get('file')
    if not isinstance(relative, str) or Path(relative).is_absolute():
        return None
    if item.get('source') == 'catalog':
        path = (meme_editor.CATALOG_DIR / relative).resolve()
        root = meme_editor.LIBRARY_DIR.resolve()
    elif item.get('source') == 'memestudio':
        path = (meme_editor.MS_PROPS_DIR.parent / relative).resolve()
        root = meme_editor.MS_PROPS_DIR.resolve()
    else:
        return None
    if path.is_relative_to(root) and path.suffix.lower() == '.png' and path.is_file():
        return path
    return None


def _cached(record, key, library):
    if not isinstance(record, dict) or record.get('key') != key:
        return None
    aid = record.get('asset_id')
    if not isinstance(aid, str):
        return None
    item = library.get(aid)
    if not item or item.get('source') != 'catalog':
        return None
    path = _registered_path(item)
    if path and digest(path) == record.get('sha256'):
        return aid
    return None


def _read_cache(path):
    try:
        value = json.loads(path.read_text(encoding='utf8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def ensure_props(pipeline, job, script: dict, check) -> dict:
    """Return a deep copy with real asset IDs for visible null prop cards.

    At most eight distinct prompt/style keys may be submitted per job, including
    earlier attempts. Comfy's own per-kind receipt retains prompt IDs on resume.
    Cache files contain asset IDs and hashes; their paths are never trusted.
    Cancellation passes through unchanged. Other failures stop production with
    instructions instead of leaving invisible placeholders in a successful job.
    """
    check()
    result = copy.deepcopy(script)
    cards = result.get('props', {})
    if not isinstance(cards, dict):
        raise PermanentError('Auto props: script.props must be an object; repair the script.')
    missing = []
    for pid in sorted(_visible_props(result)):
        if pid not in cards or not isinstance(cards[pid], dict):
            raise PermanentError(f'Auto prop {pid}: unknown prop; declare it in script.props before retrying.')
        if cards[pid].get('asset') is not None:
            continue
        label = _normalized(cards[pid].get('label'))
        if not label:
            raise PermanentError(f'Auto prop {pid}: missing literal Vietnamese label; set its label before retrying.')
        prompt = _prompt(label, pid)
        key = hashlib.sha256((STYLE + '\n' + prompt).encode('utf8')).hexdigest()
        missing.append((pid, label, prompt, key))
    if not missing:
        return result

    output = Path(job['output'])
    receipt_path = output / 'auto-assets.json'
    cache_root = DATA_ROOT / 'meme-prop-cache'
    try:
        if receipt_path.exists():
            receipt = json.loads(receipt_path.read_text(encoding='utf8'))
            if (not isinstance(receipt, dict) or receipt.get('version') != 1
                    or receipt.get('job_id') != job['id']
                    or not isinstance(receipt.get('generated'), list)
                    or any(not isinstance(k, str) or not re.fullmatch(r'[0-9a-f]{64}', k)
                           for k in receipt['generated'])
                    or not isinstance(receipt.get('props'), dict)):
                raise ValueError('invalid receipt identity or fields')
        else:
            receipt = {'version': 1, 'job_id': job['id'], 'generated': [], 'props': {}}
        library = meme_editor.load_prop_library()
        planned, new_keys = [], set()
        for pid, label, prompt, key in missing:
            check()
            cached = _read_cache(cache_root / (key + '.json'))
            aid = _cached(cached, key, library)
            prior = [r for r in receipt['props'].values()
                     if isinstance(r, dict) and r.get('key') == key]
            if aid is None:
                aid = next((hit for r in prior if (hit := _cached(r, key, library))), None)
            if aid is None:
                # Do not let an exact-label lookup bypass a failed cache hash.
                rejected = [r.get('asset_id') for r in [cached, *prior]]
                matches = [entry_id for entry_id, item in library.items()
                           if entry_id not in rejected and _normalized(item.get('label')) == label]
                if len(matches) == 1 and _registered_path(library[matches[0]]):
                    aid = matches[0]
            if aid is None:
                new_keys.add(key)
            planned.append((pid, label, prompt, key, aid))
        if len(set(receipt['generated']) | new_keys) > MAX_GENERATED_PROPS:
            raise PermanentError(
                f'Auto props: generation limit is {MAX_GENERATED_PROPS} per job. '
                'Assign existing assets to missing props or reduce visible props before retrying.')

        output.mkdir(parents=True, exist_ok=True)
        cache_root.mkdir(parents=True, exist_ok=True)
        resolved = {}
        for pid, label, prompt, key, aid in planned:
            check()
            try:
                aid = resolved.get(key, aid)
                if aid is None:
                    if key not in receipt['generated']:
                        receipt['generated'].append(key)
                        _save(receipt_path, receipt)
                    kind = 'meme-prop-' + key
                    path = output / 'auto-props' / (key + '.png')
                    path.parent.mkdir(parents=True, exist_ok=True)
                    _log(pipeline, job, 'images', f'Auto prop {pid}: generating {label}')
                    graph = providers.image_graph(prompt, int(key[:8], 16), kind, size=(1024, 1024))
                    # Stable kind/path/graph allow comfy_asset to reattach to the
                    # original prompt_id, including after a cancelled poll.
                    pipeline.comfy_asset(job, kind, graph, path, check)
                    check()
                    if not path.is_file() or not path.stat().st_size:
                        raise ValueError('Comfy returned no PNG at the expected output path')
                    saved = meme_editor.save_prop_asset('auto_prop_' + key[:32], path.read_bytes(), label)
                    aid = saved['prop_id']
                    library = meme_editor.load_prop_library()
                registered = _registered_path(library.get(aid))
                if registered is None:
                    raise ValueError('asset is absent from the registered PNG library')
                record = {'key': key, 'asset_id': aid, 'sha256': digest(registered), 'style': STYLE}
                _save(cache_root / (key + '.json'), record)
                receipt['props'][pid] = record
                _save(receipt_path, receipt)
                cards[pid]['asset'] = aid
                resolved[key] = aid
                _log(pipeline, job, 'images', f'Auto prop {pid}: resolved asset {aid}')
            except Cancelled:
                raise
            except Exception as error:
                raise PermanentError(
                    f'Auto prop {pid} ({label}): {error}. '
                    'Check the local ComfyUI and registered library, then resume this job; '
                    'keep its meme-prop receipts to avoid duplicate submissions.') from error
    except (Cancelled, PermanentError):
        raise
    except Exception as error:
        raise PermanentError(f'Auto props: cannot read/write cache or receipt: {error}. '
                             'Repair the local files and resume; keep Comfy receipts.') from error
    return result


