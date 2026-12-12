"""One constrained visual-directing pass over locked narration; reusable across jobs."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from .core import PermanentError, Cancelled, digest
from .meme_animation_script import AnimationCatalog, validate, MemeScriptError
from .meme_pipeline import _save, _log

VERSION='meme-director-v1'
FIELDS={'pose','props','act','emo','focus','fx','cue','stage','background'}


def _hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode('utf8')).hexdigest()


def apply_changes(source, raw, catalog, request):
    """No script/code/text/voice edits are accepted from the director or visual reviewer."""
    if not isinstance(raw,dict) or set(raw)-{'changes','props','notes'}:
        raise MemeScriptError('Director may return only changes, props, notes')
    changes=raw.get('changes')
    if not isinstance(changes,list):raise MemeScriptError('Director changes must be a list')
    candidate=copy.deepcopy(source);seen=set()
    additions=raw.get('props',{})
    if not isinstance(additions,dict):raise MemeScriptError('Director props must be an object')
    candidate.setdefault('props',{}).update(copy.deepcopy(additions))
    for row in changes:
        if not isinstance(row,dict) or set(row)-({'index'}|FIELDS):raise MemeScriptError('Director cannot change narration/identity/timing')
        i=row.get('index')
        if type(i) is not int or not 0<=i<len(candidate['beats']) or i in seen:
            raise MemeScriptError('Director index must identify one unique existing beat')
        seen.add(i)
        candidate['beats'][i].update(copy.deepcopy({k:v for k,v in row.items() if k!='index'}))
    candidate['compiler_version']='meme-cues-v1'
    # Normalization checks actual assets, poses, actors, cue contracts and recipes.
    result=validate(candidate,catalog,request,enforce_beat_count=False,planning=True)
    for key in ('cast','title','payoff','narrator_voice','speed','start','gap','react','tail','captions_enabled','sfx_enabled'):
        if key in source:result[key]=copy.deepcopy(source[key])
    for old,beat in zip(source['beats'],result['beats']):
        for key in ('text','who','scene','pause_before','pause_after','reaction_seconds','punch'):
            if key in old:beat[key]=copy.deepcopy(old[key])
    for i,b in enumerate(result['beats']):
        if any(a[0]=='press' for a in b.get('act',[])):
            raise MemeScriptError(f'beats[{i}]: use a physical cue for smartphone press or the door recipe; no targetless press loop')
    return result


def _check_measured(script, voices):
    if len(voices)!=len(script['beats']):raise MemeScriptError('Director voice count differs from narration')
    for i,(beat,voice) in enumerate(zip(script['beats'],voices)):
        cue=beat.get('cue')
        if not cue:continue
        duration=float(voice['duration']);at=cue['at']*duration
        anticipation=.5 if cue.get('act')=='fall' else .28
        recovery=duration-at+float(script.get('gap',.12))+float(beat.get('pause_after',0))
        if at<anticipation or recovery<.55:
            raise MemeScriptError(f'beats[{i}]: measured WAV={duration:.3f}s cannot fit cue anticipation/recovery; choose a clear pose cut or move contact within this WAV')


def _prompt(source,catalog,voices):
    from memestudio.engine.scene_staging import describe_staging
    rows=[{'index':i,**b,'wav_seconds':voices[i]['duration']} for i,b in enumerate(source['beats'])]
    return f'''[MEME_DIRECTOR {VERSION}]
Direct a complete, AUTOMATIC reusable animation. Narration has ALREADY been voiced.
Never return HTML, SVG, JavaScript, pixels, new narration, a different cast/voice, new scenes, or timing pauses.
Return JSON {{"changes":[{{"index":0,"pose":{{}},"act":[],"emo":{{}},"props":{{}},"cue":{{}},"fx":[],"stage":[]}}],"props":{{}},"notes":[]}}.
Omit fields you do not change. Empty changes is valid only if all actions already match the narration.
Use exact IDs, face enums, and JSON types from these REAL capabilities:
{catalog.describe_for_prompt(include_cues=True)}
Reusable staging recipes (use only these keys): {json.dumps(describe_staging(),ensure_ascii=False)}
Locked cast: {json.dumps(source['cast'],ensure_ascii=False)}
Scenes: {json.dumps(source['scenes'],ensure_ascii=False)}
Props: {json.dumps(source.get('props',{}),ensure_ascii=False)}
Measured beats: {json.dumps(rows,ensure_ascii=False)}
RULES:
- One picture = one logical physical state. Rider/user holds or uses the actual object.
- Use bed for lying on a bed, heated_seat for a pot directly beneath a seat, vat for submersion,
  straw for a buried head, and door closed/broken for a real barrier and directed blast.
  The renderer supplies these assets/geometry; never invent code or manually position every shot.
- Set the correct pose too. Poses persist until changed and reset on a scene change.
- Use only supported costume sprites. A held object needs a hand_r anchor for that sprite.
  When no such sprite exists, use an honest cut or fast walk_in with supported rig pose.
  Never silently substitute standing for a running/lying action.
- Props have placement held/table/hidden (not ground). near takes an ACTOR ID, never another prop ID.
  One held item per actor. Release other items before taking a bowl; hide/drop the bowl after drinking.
- To take and drink in one beat, cue transfer at about .3 of the WAV, then stage drink at about .65.
  Both partners must stand at contact; before cue the donor holds the item, after cue the receiver does.
  Use measured durations: contact needs >=.28s anticipation (.5s for fall), >=.55s recovery.
  A short exclamation is a reaction, not a place for a multi-phase contact: use a clear cut if needed.
- Never use legacy targetless press. Smartphone press has one physical contact/click. A lock uses door.
- Arm waving is sparse and cannot replace the actual pose or object interaction.
- Use catalog FX on the correct actor/anchor after their cause; keep faces and contact visible.
- A background may change via a beat's background ID, e.g. an available damaged-shop variant after a blast.
- Reuse real catalog assets. Props lacking a real image may keep asset:null with a precise label;
  the tool will generate them once and reuse them. Do not substitute an unrelated object.
- Repeat a stage declaration on beats where its support/door/container remains visible.
Choose clear readable staging with existing primitives. No physics/IK/new runtime/framework.
'''


def direct(pipeline,job,source,check,voices):
    catalog=AnimationCatalog();folder=Path(job['output'])/'director';folder.mkdir(exist_ok=True)
    identity=_hash({'version':VERSION,'source':source,
                    'staging':digest(catalog.root/'engine/scene_staging.py'),
                    'poses':digest(catalog.root/'assets/rig/poses/poses.json'),
                    'durations':[v['duration'] for v in voices]})
    saved=folder/'plan.json';receipt=folder/'plan.receipt.json'
    if saved.is_file() and receipt.is_file():
        record=json.loads(receipt.read_text(encoding='utf8'))
        if record.get('identity')==identity and record.get('sha256')==digest(saved):
            return json.loads(saved.read_text(encoding='utf8'))
    prompt=_prompt(source,catalog,voices);errors=[]
    for attempt in range(3):
        check();raw_file=folder/f'{identity[:16]}-raw-{attempt}.json'
        if raw_file.is_file():raw=json.loads(raw_file.read_text(encoding='utf8'))
        else:
            _log(pipeline,job,'images','Đạo diễn tự động: bố trí tư thế, đạo cụ và thời điểm tương tác...')
            raw=pipeline.llm_json(prompt+('\nRepair only these validation errors: '+'; '.join(errors[-4:]) if errors else ''),check)
            _save(raw_file,raw)
        try:
            candidate=apply_changes(source,raw,catalog,job['request']);_check_measured(candidate,voices)
        except (ValueError,TypeError,KeyError) as error:
            errors.append(str(error)[:1800]);continue
        _save(saved,candidate);_save(receipt,{'identity':identity,'sha256':digest(saved),'version':VERSION})
        return candidate
    raise PermanentError('Không hoàn tất dàn cảnh tự động: '+'; '.join(errors[-3:]))


def review(pipeline,job,script,check,voices):
    """Preview important actions, allow one constrained repair, and retain evidence."""
    from PIL import Image
    from .meme_animation import command, MS
    from .cdp_images import SCENE_REVIEW_ROOT
    import sys
    ep=Path(job['output'])/'episode';folder=Path(job['output'])/'director'
    identity=_hash({'version':VERSION,'script':script})
    receipt=folder/'visual-review.json';plan=folder/'reviewed-plan.json'
    if receipt.is_file() and plan.is_file():
        cached=json.loads(receipt.read_text(encoding='utf8'))
        if cached.get('identity')==identity and cached.get('sha256')==digest(plan):
            saved=json.loads(plan.read_text(encoding='utf8'))
            if saved!=script:
                _save(ep/'script.json',saved)
                command([sys.executable,'-I',MS/'engine/make_episode.py',ep],check,ep/'build.log')
            return saved,cached
    current=copy.deepcopy(script);status={'status':'checked','issues':[],'repaired':False}
    try:
        for round_no in range(2):
            staging=json.loads((ep/'staging.json').read_text(encoding='utf8'));points=[];seen=set()
            for i,(b,timing) in enumerate(zip(current['beats'],staging['beats'])):
                kinds=[(s['kind'],s.get('state'),len(current['scenes'][b['scene']]['cast'])) for s in b.get('stage',[])]
                if b.get('cue'):kinds.append(('cue',b['cue'].get('act'),0))
                if not any(k not in seen for k in kinds):continue
                seen.update(kinds);points.append((i,timing['start']+timing['duration']*.7))
                if len(points)==12:break
            if not points:
                points=[(0,staging['beats'][0]['start']+.15)]
            snapshots=ep/f'auto-preview-{round_no}'
            _log(pipeline,job,'images',f'Tự kiểm tra {len(points)} khung hình từ dàn cảnh đã dựng...')
            command([shutil_node(),MS/'node_modules/hyperframes/bin/hyperframes.mjs','snapshot',ep,
                     '--at',','.join(f'{t:.3f}' for _,t in points),'--no-end','--output',snapshots,'--json'],
                    check,ep/f'preview-{round_no}.log',timeout=240)
            frames=sorted(snapshots.glob('frame-*.png'));changes=[];issues=[]
            if len(frames)!=len(points):raise ValueError('Preview frame count mismatch')
            for batch in range(0,len(frames),4):
                copies=[]
                try:
                    root=SCENE_REVIEW_ROOT/('meme-'+_hash(job['id'])[:16]);root.mkdir(parents=True,exist_ok=True)
                    for n,path in enumerate(frames[batch:batch+4],batch):
                        target=root/f'{round_no}-{n}.jpg'
                        with Image.open(path) as picture:
                            picture=picture.convert('RGB');picture.thumbnail((900,1600));picture.save(target,quality=90)
                        copies.append(target)
                    rows=[{'index':points[n][0], 'text':current['beats'][points[n][0]]['text'],
                           'stage':current['beats'][points[n][0]].get('stage',[])} for n in range(batch,min(batch+4,len(frames)))]
                    prompt=f'''[MEME_PIXEL_REVIEW {VERSION}; round={round_no}]
Inspect ONLY the actual attached pixels, in order: {json.dumps(rows,ensure_ascii=False)}.
Look for detached body parts, wrong support/pose, invisible held props or clipped people.
Builtin vats/doors/straw are visible drawings even when their prop card has asset:null.
Do not infer missing objects from metadata. A bowl at the mouth is drinking; a vat hides legs.
If too small/occluded to tell, record uncertainty in notes, not a confirmed missing object.
Return JSON {{"changes":[{{"index":0,"pose":{{}},"stage":[],"fx":[]}}],"notes":[]}}.
Only objectively confirmed repairs. Never change words, cast, voice, scene or timing.
Valid recipes: {json.dumps(__import__('memestudio.engine.scene_staging',fromlist=['describe_staging']).describe_staging(),ensure_ascii=False)}
Scene actors and props: {json.dumps({'scenes':current['scenes'],'props':current.get('props',{})},ensure_ascii=False)}
No HTML/JS, no new assets or props. Empty changes is valid. This is not human acceptance.'''
                    raw=pipeline.llm_json(prompt,check,attachments=[str(p) for p in copies])
                    _save(folder/f'pixel-{round_no}-{batch}.json',raw)
                    if not isinstance(raw,dict) or set(raw)-{'changes','notes'} or not isinstance(raw.get('changes'),list):
                        raise ValueError('Invalid pixel review response')
                    allowed={i for i,_ in points[batch:batch+4]}
                    if any(not isinstance(r,dict) or r.get('index') not in allowed or set(r)-{'index','pose','stage','fx','emo','props','act'} for r in raw['changes']):
                        raise ValueError('Pixel review changed unreviewed data')
                    changes.extend(raw['changes']);issues.extend(raw.get('notes',[]))
                finally:
                    for p in copies:p.unlink(missing_ok=True)
            status['issues']=issues
            if not changes:break
            if round_no:
                status['status']='needs_review';break
            candidate=apply_changes(current,{'changes':changes},AnimationCatalog(),job['request'])
            _check_measured(candidate,voices);current=candidate;status['repaired']=True
            _save(ep/'script.json',current)
            command([sys.executable,'-I',MS/'engine/make_episode.py',ep],check,ep/'build.log')
    except Cancelled:
        raise
    except Exception as error:
        status.update(status='unavailable',reason=str(error)[:500])
        _log(pipeline,job,'images','Không hoàn tất kiểm tra ảnh tự động; giữ dàn cảnh và ghi cảnh báo để xem lại.')
    _save(plan,current);status.update(identity=identity,sha256=digest(plan),human_accepted=False)
    _save(receipt,status)
    return current,status


def shutil_node():
    import shutil
    return shutil.which('node') or 'node'
