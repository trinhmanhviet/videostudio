from __future__ import annotations

from .paths import DATA_ROOT
import hashlib, json, os, re, sqlite3, time, uuid, unicodedata

from pathlib import Path

from datetime import datetime

from contextlib import contextmanager



STAGES = ('plan','research','script','speech','images','subtitles','music','render','verify')

class Cancelled(Exception): pass

class AwaitingVisualReview(Exception): pass

class AwaitingFlowAccount(Exception): pass

class PermanentError(Exception): pass

def reject_retired_idempotency(connection,key):
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='publication_history'").fetchone() and connection.execute('SELECT 1 FROM publication_history WHERE source_idem=?',(key,)).fetchone():
        raise ValueError('Video đã đăng và dọn; không tạo lại bằng khóa yêu cầu cũ')



def available_flow_batch_sizes():

    """Cohort sizes proven safe on this installation; Flow's per-prompt count stays x1."""

    enabled = os.getenv('VS_FLOW_BATCH_ENABLED')

    if enabled is not None:

        if enabled.strip() != '1':

            return [1]

        selected = {int(value) for value in os.getenv('VS_FLOW_BATCH_VALIDATED_SIZES', '').split(',') if value.strip().isdigit()}

        return [1] + [size for size in (3, 5, 10) if size in selected]

    acceptance = DATA_ROOT/'flow-batch-acceptance.json'

    if acceptance.is_file():

        try:

            record = json.loads(acceptance.read_text(encoding='utf-8'))

            if record.get('schema_version') == 1 and record.get('passed') is True and record.get('verified_images') == 10:

                validated = record.get('validated_sizes', [])

                if isinstance(validated, list):

                    return [1] + [size for size in (3, 5, 10) if size in validated]

        except Exception:

            pass

    return [1]



def digest(path):

    h=hashlib.sha256()

    with open(path,'rb') as f:

        for b in iter(lambda:f.read(1024*1024), b''): h.update(b)

    return h.hexdigest()



def output_slug(text):

    """Readable ASCII slug for generated output folder names."""

    text=text.replace('đ','d').replace('Đ','D')

    text=''.join(ch for ch in unicodedata.normalize('NFD',text) if not unicodedata.combining(ch))

    return re.sub(r'[^a-z0-9]+','-',text.lower()).strip('-')[:60].rstrip('-') or 'video'



from .plain_text import is_user_script, strip_markdown


def validate_request(data):

    required={'idea','voice_id','duration_seconds'}

    allowed={'idea','voice_id','duration_seconds','project','music_volume','pitch','quality_mode','image_provider','image_pool','reference_pool','workflow_mode','meme_engine','meme_input_mode','content_style','flow_batch_size','meta_batch_size','speech_batch_size','text_provider','workflow','edit_preset','references_enabled','captions_enabled','music_enabled','sfx_enabled','speech_engine','khanh_steps','speech_rhythm','speech_speed','speech_reference_text','story_snapshot','motion_mode'}

    if not isinstance(data,dict) or not required.issubset(set(data)) or not set(data).issubset(allowed):

        raise ValueError('Exactly idea, voice_id, duration_seconds required')

    if not isinstance(data['idea'],str) or not 1<=len(data['idea'].strip())<=100000: raise ValueError('Invalid idea')

    if not isinstance(data['voice_id'],str) or not 1<=len(data['voice_id'])<=200: raise ValueError('Invalid voice')

    d=data['duration_seconds']

    if isinstance(d,bool) or not isinstance(d,(int,float)) or not 8<=d<=7200: raise ValueError('Duration must be 8–7200 seconds')

    provider=data.get('image_provider','flow')

    if provider not in ('flow','chatgpt','comfy','meta','pool'):raise ValueError('image_provider must be flow, chatgpt, comfy, meta or pool')
    # 'pool': real pictures found for the video (image_pool.py), named by image_pool
    if (provider=='pool')!=('image_pool' in data):raise ValueError('image_pool goes with image_provider pool')
    if 'image_pool' in data and (not isinstance(data['image_pool'],str) or not re.fullmatch(r'[0-9a-f]{32}',data['image_pool'])):raise ValueError('Invalid image_pool')
    if 'reference_pool' in data and (not isinstance(data['reference_pool'],str) or not re.fullmatch(r'[0-9a-f]{32}',data['reference_pool'])):raise ValueError('Invalid reference_pool')

    mode=data.get('workflow_mode')

    if 'content_style' in data and (not isinstance(data['content_style'],str) or data['content_style'] not in ('news','case','meme','story')):
        raise ValueError('content_style must be news, case, meme or story')

    if 'workflow_mode' in data and mode not in ('research','provided_narration','meme','story_narration'):raise ValueError('workflow_mode must be research, provided_narration, meme or story_narration')
    # Story narration reads a frozen server-side snapshot (by hash), never the idea text.
    if (mode=='story_narration')!=('story_snapshot' in data):raise ValueError('story_narration needs story_snapshot, and only it may carry one')
    if mode=='story_narration' and (not isinstance(data['story_snapshot'],str) or not re.fullmatch(r'[0-9a-f]{64}',data['story_snapshot'])):raise ValueError('Invalid story_snapshot')

    if mode=='meme' and not 15<=d<=600:raise ValueError('Video meme dài 15–600 giây')

    # Chuyển động thật (motion_clips.py): 'still' is the usual pan/zoom; 'h3' turns each scene picture into an H3 clip.
    # Only scene-picture videos (news/case); omitted means 'still', so older payloads stay identical.
    if 'motion_mode' in data:
        if data['motion_mode'] not in ('still','h3'):raise ValueError('motion_mode must be still or h3')
        if data['motion_mode']=='h3' and mode in ('story_narration','meme'):raise ValueError('Chuyển động thật chỉ dùng cho video tin tức/vụ án')

    if 'meme_input_mode' in data and (mode!='meme' or not isinstance(data['meme_input_mode'],str) or data['meme_input_mode'] not in ('script','idea')):
        raise ValueError('meme_input_mode requires meme mode and must be script or idea')

    if 'meme_engine' in data and (mode!='meme' or not isinstance(data['meme_engine'],str) or data['meme_engine'] not in ('pillow','hyperframes')):
        raise ValueError('meme_engine requires meme mode and must be pillow or hyperframes')

    if is_user_script(data):
        data=dict(data,idea=strip_markdown(data['idea']))
        if not data['idea']:raise ValueError('Kịch bản không còn chữ nào sau khi bỏ ký tự Markdown')

    if mode=='provided_narration' and not any(line.strip() for line in data['idea'].splitlines()):raise ValueError('Provide at least one non-empty narration line')

    batch_size=data.get('flow_batch_size',1)

    if type(batch_size) is not int or batch_size not in (1,3,5,10):

        raise ValueError('flow_batch_size must be one of 1, 3, 5, 10')

    if provider!='flow' and batch_size!=1:

        raise ValueError('flow_batch_size above 1 requires Google Flow')

    # Meta draws up to 8 scenes per prompt with character portraits attached; 1 keeps one scene per prompt.
    meta_batch=data.get('meta_batch_size',8 if provider=='meta' else 1)

    if type(meta_batch) is not int or meta_batch not in (1,8):

        raise ValueError('meta_batch_size must be 1 or 8')

    if provider!='meta' and meta_batch!=1:

        raise ValueError('meta_batch_size above 1 requires Meta AI')

    # Keep omission intact so old idempotency payloads remain identical.
    from .speech_engine import speech_options
    speech_options(data)
    if 'speech_batch_size' in data:
        from .speech_worker import MAX_SPEECH_BATCH_SIZE
        size=data['speech_batch_size']
        if type(size) is not int or not 1<=size<=MAX_SPEECH_BATCH_SIZE:
            raise ValueError(f'speech_batch_size must be an integer from 1 to {MAX_SPEECH_BATCH_SIZE}')

    text_provider=data.get('text_provider','chatgpt')

    if text_provider not in ('chatgpt','gemini'):raise ValueError('text_provider must be chatgpt or gemini')

    res=dict(data,idea=data['idea'].strip(),image_provider=provider,flow_batch_size=batch_size,meta_batch_size=meta_batch,text_provider=text_provider)

    if mode is not None:res['workflow_mode']=mode
    if mode=='meme':res['meme_engine']='hyperframes'

    # Revalidation must preserve explicit scalar edits (derived voice jobs and
    # editor exports). Workflow compilation happens only at API submission.
    if 'workflow' in data:
        from .workflow import validate_workflow
        res['workflow']=validate_workflow(data['workflow'])
    if 'edit_preset' in data and data['edit_preset'] not in ('documentary','science','everyday'):
        raise ValueError('edit_preset must be documentary, science, or everyday')
    for field in ('references_enabled','captions_enabled','music_enabled','sfx_enabled'):
        if field in data and type(data[field]) is not bool:
            raise ValueError(field+' must be boolean')

    if 'quality_mode' in data and data['quality_mode'] not in ('quick','careful'):raise ValueError('quality_mode must be quick or careful')

    if 'project' in data:

        if not isinstance(data['project'],str) or not 1<=len(data['project'].strip())<=200:raise ValueError('Invalid project name')

        res['project']=data['project'].strip()

    if 'music_volume' in data:

        mv=data['music_volume']

        import math

        if isinstance(mv,bool) or not isinstance(mv,(int,float)) or not math.isfinite(mv) or not 0<=mv<=1:raise ValueError('Music volume must be finite 0–1')

        res['music_volume']=float(mv)

    if 'pitch' in data:

        p=data['pitch']

        import math

        if isinstance(p,bool) or not isinstance(p,(int,float)) or not math.isfinite(p) or not -12<=p<=12:

            raise ValueError('Pitch must be finite number between -12 and 12 semitones')

        res['pitch']=round(float(p),1)

    return res



class Store:

    def output_roots(self):
        """Every folder that holds this tool's videos: the current one (Settings), earlier ones, and each project's parent.
        A list page checks every video against these, so the answer is reused for 2 seconds (it reads the database
        and resolves each folder on disk)."""
        cached=getattr(self,'_roots_cache',None)
        if cached and time.time()-cached[0]<2 and cached[1]==str(self.outputs):return list(cached[2])
        result=self._output_roots()
        self._roots_cache=(time.time(),str(self.outputs),result)
        return list(result)

    def _output_roots(self):
        roots=[Path(self.outputs)]
        try:
            from .output_settings import previous_roots
            roots+=previous_roots()
        except Exception:pass
        try:
            with self.db() as c:
                for table in ('project_output_roots','project_output_history'):
                    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                        roots+=[Path(r['path']).parent for r in c.execute(f'SELECT path FROM {table}')]
        except Exception:pass
        seen,result=set(),[]
        for root in roots:
            resolved=root.resolve()
            if resolved not in seen and resolved.parent!=resolved:seen.add(resolved);result.append(resolved)
        return result

    def root_containing(self,path):
        """The owned output root that contains `path` (deepest match), or None."""
        target=Path(path).resolve()
        found=[root for root in self.output_roots() if target==root or target.is_relative_to(root)]
        if not found:  # a folder added in the last 2 seconds: ask again without the reused answer
            self._roots_cache=None
            found=[root for root in self.output_roots() if target==root or target.is_relative_to(root)]
        return max(found,key=lambda r:len(r.parts)) if found else None

    def __init__(self,path,outputs):

        self.path=Path(path); self.outputs=Path(outputs)

        self.path.parent.mkdir(parents=True,exist_ok=True)

        with self.db() as c:

            c.executescript('''PRAGMA journal_mode=WAL;

            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, idem TEXT UNIQUE NOT NULL, request TEXT NOT NULL, state TEXT NOT NULL, stage TEXT, output TEXT NOT NULL, error TEXT, cancel INTEGER DEFAULT 0, next_at REAL DEFAULT 0, created REAL NOT NULL, updated REAL NOT NULL);

            CREATE TABLE IF NOT EXISTS checkpoints(job TEXT, stage TEXT, value TEXT NOT NULL, PRIMARY KEY(job,stage));

            CREATE TABLE IF NOT EXISTS attempts(job TEXT, stage TEXT, count INTEGER NOT NULL, PRIMARY KEY(job,stage));

            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT, at REAL, stage TEXT, event TEXT, detail TEXT);

            CREATE TABLE IF NOT EXISTS worker_lock(id INTEGER PRIMARY KEY CHECK(id=1), owner TEXT, expires REAL);

            CREATE TABLE IF NOT EXISTS recovery_grants(job TEXT,stage TEXT,attempt_limit INTEGER NOT NULL,reason TEXT NOT NULL,created REAL NOT NULL,PRIMARY KEY(job,stage));

            CREATE TABLE IF NOT EXISTS projects(name TEXT PRIMARY KEY, created REAL NOT NULL);

            CREATE TABLE IF NOT EXISTS flow_account_changes(job TEXT PRIMARY KEY,phase TEXT NOT NULL,data TEXT NOT NULL DEFAULT '{}',updated REAL NOT NULL);''')

    @contextmanager

    def db(self):

        c=sqlite3.connect(self.path,timeout=10); c.row_factory=sqlite3.Row

        try: yield c; c.commit()

        except: c.rollback(); raise

        finally: c.close()

    def event(self,c,j,s,e,detail=''):

        c.execute('INSERT INTO events(job,at,stage,event,detail) VALUES(?,?,?,?,?)',(j,time.time(),s,e,detail))

    def log(self,j,s,detail=''):

        with self.db() as c:

            self.event(c,j,s,'progress',detail)

            c.execute('UPDATE jobs SET updated=? WHERE id=?',(time.time(),j))

    def create(self,data,key,connector_scope=None,connector_bridge=None):

        data=validate_request(data)

        if not key or len(key)>200: raise ValueError('Idempotency-Key required (max 200 characters)')

        raw=json.dumps(data,sort_keys=True,ensure_ascii=False)

        with self.db() as c:

            c.execute('BEGIN IMMEDIATE')

            reject_retired_idempotency(c,key)

            if connector_bridge:

                root=c.execute('SELECT id FROM connector_scopes WHERE id=? AND NOT EXISTS (SELECT 1 FROM connector_bridge_memberships WHERE scope=?)',(connector_bridge,connector_bridge)).fetchone()

                if not root:raise ValueError('Unknown connector bridge root')

            row=c.execute('SELECT * FROM jobs WHERE idem=?',(key,)).fetchone()

            if row:

                stored=json.loads(row['request'])

                # Old requests predate this optional field; a replay with the same

                # default must not allocate a second job or change its receipt.

                stored.setdefault('flow_batch_size',1)

                stored.setdefault('meta_batch_size',data.get('meta_batch_size',1))

                stored.setdefault('text_provider','chatgpt')

                if stored.get('workflow_mode')=='meme':stored['meme_engine']='hyperframes'

                if stored!=data: raise ValueError('Idempotency key already used for a different request')

                if connector_bridge:

                    owner=c.execute('SELECT s.id FROM connector_scopes s LEFT JOIN connector_bridge_memberships m ON m.scope=s.id WHERE s.job=? AND (s.id=? OR m.bridge=?)',(row['id'],connector_bridge,connector_bridge)).fetchone()

                    if not owner:raise ValueError('Idempotency key already used by another connector bridge')

                return self.get(row['id']),False

            from .project_lifecycle import reject_deleted_project

            reject_retired_idempotency(c,key)

            reject_deleted_project(c,data.get('project') or 'Dự án mặc định')

            if connector_scope:

                available=c.execute('SELECT id FROM connector_scopes WHERE id=? AND job IS NULL',(connector_scope,)).fetchone()

                if not available:raise ValueError('Connector scope is unavailable')

            if connector_bridge:

                connector_scope=str(uuid.uuid4())

                c.execute('INSERT INTO connector_scopes(id,created) VALUES(?,?)',(connector_scope,time.time()))

                c.execute('INSERT INTO connector_bridge_memberships(scope,bridge) VALUES(?,?)',(connector_scope,connector_bridge))

            j=str(uuid.uuid4()); self.outputs.mkdir(parents=True,exist_ok=True)

            from .output_layout import allocate_output
            output=allocate_output(self,c,data,j)

            (output/'brief.json').write_text(json.dumps({'job_id':j,**data},ensure_ascii=False,indent=2),encoding='utf8')

            now=time.time()

            c.execute('INSERT OR IGNORE INTO projects VALUES(?,?)',(data.get('project','Dự án mặc định'),now))

            c.execute('INSERT INTO jobs(id,idem,request,state,output,created,updated) VALUES(?,?,?,?,?,?,?)',(j,key,raw,'queued',str(output),now,now))

            if connector_scope:

                bound=c.execute('UPDATE connector_scopes SET job=? WHERE id=? AND job IS NULL',(j,connector_scope))

                if bound.rowcount!=1:raise ValueError('Connector scope is unavailable')

            self.event(c,j,None,'created')

        return self.get(j),True

    def create_derived(self, parent_job_id, new_voice_id, key=None, pitch=0):

        parent=self.get(parent_job_id)

        if parent['state']!='completed':

            raise ValueError('Chỉ có thể đổi giọng cho video đã hoàn tất')

        data=dict(parent['request'], voice_id=new_voice_id, pitch=pitch)

        if not key:

            key=str(uuid.uuid4())

        data=validate_request(data)

        raw=json.dumps(data,sort_keys=True,ensure_ascii=False)

        with self.db() as c:

            c.execute('BEGIN IMMEDIATE')

            from .project_lifecycle import reject_deleted_project

            reject_deleted_project(c,data.get('project') or 'Dự án mặc định')

            from .project_lifecycle import reject_retired_job

            reject_retired_job(c,parent_job_id)
            reject_retired_idempotency(c,key)

            j=str(uuid.uuid4())

            self.outputs.mkdir(parents=True,exist_ok=True)

            from .output_layout import allocate_output
            output=allocate_output(self,c,data,j)

            (output/'brief.json').write_text(json.dumps({'job_id':j,**data,'parent_job':parent_job_id},ensure_ascii=False,indent=2),encoding='utf8')

            p_out=Path(parent['output'])

            if p_out.is_dir():

                import shutil

                for f in p_out.glob('images-*.*'):

                    shutil.copy2(f, output/f.name)

            now=time.time()

            c.execute('INSERT OR IGNORE INTO projects VALUES(?,?)',(data.get('project','Dự án mặc định'),now))

            for stage in ('plan', 'research', 'script', 'music'):

                if stage in parent['checkpoints']:

                    val=json.dumps(parent['checkpoints'][stage], ensure_ascii=False)

                    c.execute('INSERT OR REPLACE INTO checkpoints VALUES(?,?,?)', (j, stage, val))

            c.execute('INSERT INTO jobs(id,idem,request,state,stage,output,created,updated) VALUES(?,?,?,?,?,?,?,?)',(j,key,raw,'queued','speech',str(output),now,now))

            self.event(c, j, 'speech', 'voice_changed', f"Đổi giọng đọc từ video {parent_job_id} sang {new_voice_id}")

        return self.get(j)

    def reset_stage_images(self, job_id, image_provider=None, flow_batch_size=None):
        j = self.get(job_id)
        if j['state'] == 'running':
            raise ValueError('Kh\u00f4ng th\u1ec3 reset \u1ea3nh khi t\u00e1c v\u1ee5 \u0111ang ch\u1ea1y')
        checkpoints = j.get('checkpoints', {})
        if 'speech' not in checkpoints or 'script' not in checkpoints:
            raise ValueError('T\u00e1c v\u1ee5 ch\u01b0a ho\u00e0n th\u00e0nh k\u1ecbch b\u1ea3n v\u00e0 gi\u1ecdng \u0111\u1ecdc \u0111\u1ec3 c\u00f3 th\u1ec3 t\u1ea1o l\u1ea1i \u1ea3nh')
        provider = image_provider or j['request'].get('image_provider', 'flow')
        if provider not in ('flow', 'chatgpt', 'comfy', 'meta') and not (provider == 'pool' and j['request'].get('image_pool')):
            raise ValueError('image_provider ph\u1ea3i l\u00e0 flow, chatgpt ho\u1eb7c comfy')
        batch_size = 1 if provider != 'flow' else (flow_batch_size if flow_batch_size is not None else j['request'].get('flow_batch_size', 1))
        if type(batch_size) is not int or batch_size not in available_flow_batch_sizes():
            raise ValueError('flow_batch_size kh\u00f4ng h\u1ee3p l\u1ec7')
        if provider != 'flow' and batch_size != 1:
            raise ValueError('flow_batch_size l\u1edbn h\u01a1n 1 y\u00eau c\u1ea7u Google Flow')

        moves=[]
        try:
            with self.db() as c:
                c.execute('BEGIN IMMEDIATE')
                current=c.execute('SELECT state,output FROM jobs WHERE id=?',(job_id,)).fetchone()
                if not current or current['state']=='running':raise ValueError('Không thể reset ảnh khi tác vụ đang chạy')
                from .project_lifecycle import reject_retired_job, OutputRemoval, image_tasks_active
                reject_retired_job(c,job_id)
                if image_tasks_active(c,[job_id]) or self.flow_workers_blocked(c):raise ValueError('Hãy chờ tác vụ ảnh hoặc đổi tài khoản Flow hoàn tất trước khi reset')
                OutputRemoval(self,c,[j])  # Validate paths and references held by other exports before touching files.
                for kept_stage in ('speech','music','subtitles'):
                    row=c.execute('SELECT value FROM checkpoints WHERE job=? AND stage=?',(job_id,kept_stage)).fetchone()
                    if row:
                        for saved_asset in json.loads(row['value']).get('assets',[]):
                            path=Path(saved_asset['path'])
                            if not path.is_file() or digest(path)!=saved_asset['sha256']:raise ValueError('Không thể dùng lại '+kept_stage+': tệp không còn khớp checkpoint')
                out=Path(current['output']);backup=out/'.reset-backup'/uuid.uuid4().hex
                files=set()
                # Receipts too: a kept Comfy receipt makes the next run re-download the old picture instead of generating.
                for pattern in ('images-*.png','images-*.checkpoint.json','images-*.part*','images-*-receipt.json','images-*.conditioning.json','images-*.review.json'):
                    files.update(out.glob(pattern))
                files.update(out/name for name in ('flow-character-references.json','flow-character-references','video.mp4','images.json','render.json','verify.json'))
                for source in sorted(files):
                    if not source.exists():continue
                    backup.mkdir(parents=True,exist_ok=True)
                    destination=backup/source.name;source.rename(destination);moves.append((source,destination))
                c.execute("DELETE FROM checkpoints WHERE job=? AND stage IN ('images','render','verify')", (job_id,))
                c.execute("DELETE FROM attempts WHERE job=? AND stage IN ('images','render','verify')", (job_id,))
                req = dict(j['request']);req['image_provider']=provider;req['flow_batch_size']=batch_size
                if provider != 'pool':req.pop('image_pool', None)  # drawn pictures from now on
                c.execute("UPDATE jobs SET request=?, state='queued', stage='images', cancel=0, error=NULL, next_at=0, updated=? WHERE id=?",
                          (json.dumps(req, ensure_ascii=False), time.time(), job_id))
                self.event(c, job_id, 'images', 'reset_images', f'Reset images with {provider}; previous files retained in {backup.name}')
        except Exception:
            for source,destination in reversed(moves):destination.rename(source)
            raise
        return self.get(job_id)

    def get(self,j):

        with self.db() as c:

            r=c.execute('SELECT * FROM jobs WHERE id=?',(j,)).fetchone()

            if not r: raise KeyError(j)

            d=dict(r); d['request']=json.loads(d['request']); d.pop('idem')

            d['checkpoints']={r['stage']:json.loads(r['value']) for r in c.execute('SELECT * FROM checkpoints WHERE job=?',(j,))}

            d['attempts']={r['stage']:r['count'] for r in c.execute('SELECT * FROM attempts WHERE job=?',(j,))}

            d['events']=[dict(x) for x in c.execute('SELECT * FROM events WHERE job=? ORDER BY seq',(j,))]

            return d

    def get_light(self,j,stages):
        """A job for list pages: only the named checkpoint stages, no event log. A finished video's narration
        and scene data run to megabytes each, and Kho video lists every finished video."""
        with self.db() as c:
            r=c.execute('SELECT * FROM jobs WHERE id=?',(j,)).fetchone()
            if not r: raise KeyError(j)
            d=dict(r); d['request']=json.loads(d['request']); d.pop('idem')
            marks=','.join('?'*len(stages))
            d['checkpoints']={r['stage']:json.loads(r['value']) for r in c.execute(f'SELECT stage,value FROM checkpoints WHERE job=? AND stage IN ({marks})',(j,*stages))}
            d['attempts']={};d['events']=[]
            return d

    def list(self):

        with self.db() as c: ids=[r[0] for r in c.execute('SELECT id FROM jobs ORDER BY created DESC LIMIT 200')]

        result=[]
        for identifier in ids:
            try:result.append(self.get(identifier))
            except KeyError:pass # A concurrent explicit cleanup already removed it.
        return result

    def cancel(self,j):

        self.get(j)

        with self.db() as c:

            c.execute("UPDATE jobs SET cancel=1,state=CASE WHEN state IN ('queued','retrying','awaiting_visual_review','awaiting_flow_account') THEN 'cancelled' ELSE state END,updated=? WHERE id=?",(time.time(),j));self.event(c,j,None,'cancel_requested')

            c.execute("UPDATE flow_account_changes SET phase='error',updated=? WHERE job=? AND phase IN ('pausing','reconciling','ready')",(time.time(),j))

        return self.get(j)

    def attempt_limit(self,j,stage,base=3):

        with self.db() as c:r=c.execute('SELECT attempt_limit FROM recovery_grants WHERE job=? AND stage=?',(j,stage)).fetchone()

        return r['attempt_limit'] if r else base

    def resume(self,j,scope,base=3,actor='owner'):

        with self.db() as c:

            c.execute('BEGIN IMMEDIATE')

            row=c.execute('SELECT * FROM jobs WHERE id=?',(j,)).fetchone()

            if not row:raise KeyError(j)

            owner=c.execute('SELECT job FROM connector_scopes WHERE id=?',(scope,)).fetchone()

            if not owner or owner['job']!=j:raise ValueError('Connector scope does not own this job')

            from .project_lifecycle import reject_retired_job

            reject_retired_job(c,j)

            if row['state'] not in ('failed','cancelled'):raise ValueError('Only failed/cancelled job may be continued')

            connector_failure='Chrome connector response unavailable' in (row['error'] or '')

            comfy_recovery=False

            if row['stage']=='music':

                from .comfy_recovery import resolve_music_kind

                comfy_recovery=resolve_music_kind(row['output'])!='music'

            if actor not in ('owner','service_recovery'):raise ValueError('Invalid resume actor')

            if actor=='service_recovery' and (not comfy_recovery or row['state']!='failed' or row['cancel']):raise ValueError('Service recovery requires a failed job and attested crash journal; never resume explicit cancellation')

            if row['state']=='failed' and not connector_failure and not comfy_recovery:raise ValueError('Failure needs targeted repair, not a generic retry')

            checkpoints={r['stage'] for r in c.execute('SELECT stage FROM checkpoints WHERE job=?',(j,))}

            stage=next((s for s in STAGES if s not in checkpoints),None)

            if stage is None:raise ValueError('Job already has all checkpoints')

            attempts=c.execute('SELECT count FROM attempts WHERE job=? AND stage=?',(j,stage)).fetchone();count=attempts['count'] if attempts else 0

            grant=c.execute('SELECT attempt_limit FROM recovery_grants WHERE job=? AND stage=?',(j,stage)).fetchone()

            limit=grant['attempt_limit'] if grant else base

            if count>=limit:

                if row['stage']=='music' and (Path(row['output'])/'music.mp3').is_file() and 'Silent or clipped audio' in (row['error'] or ''):

                    limit=count+1

                    c.execute('INSERT OR REPLACE INTO recovery_grants VALUES(?,?,?,?,?)',(j,stage,limit,'music normalization applied after MP3 peak overshoot',time.time()))

                elif grant:raise ValueError('One-time recovery allowance exhausted; attempts are preserved')

                elif count!=base:raise ValueError('Unexpected attempt history; no recovery budget granted')

                else:

                    limit=base+1

                    c.execute('INSERT INTO recovery_grants VALUES(?,?,?,?,?)',(j,stage,limit,'confirmed Comfy native-crash recovery' if comfy_recovery else 'explicit owner continuation after connector repair',time.time()))

            c.execute("UPDATE jobs SET state='queued',cancel=0,error=NULL,next_at=0,updated=? WHERE id=?",(time.time(),j))

            self.event(c,j,stage,'service_crash_resume' if actor=='service_recovery' else 'owner_resume',f'Keep checkpoints and {count} prior attempts; effective limit {limit}; old receipts preserved')

        return self.get(j)

    def active(self,j):

        job=self.get(j)

        if job['cancel']: raise Cancelled()

        if job['stage']=='images' and self.flow_pause_requested(j):raise AwaitingFlowAccount('Chờ đổi tài khoản Flow; giữ nguyên các ảnh đã tạo.')

    def flow_pause_requested(self,j):

        with self.db() as c:

            row=c.execute('SELECT phase FROM flow_account_changes WHERE job=?',(j,)).fetchone()

            return bool(row and row['phase']=='pausing')

    def flow_workers_blocked(self,connection):

        return bool(connection.execute("SELECT 1 FROM flow_account_changes f JOIN jobs j ON j.id=f.job WHERE j.cancel=0 AND j.state NOT IN ('cancelled','completed') AND (f.phase IN ('pausing','reconciling','ready') OR json_extract(f.data,'$.needs_quiescence')=1) LIMIT 1").fetchone())

    def park_flow_account(self,j,stage,attempt_started=False):

        with self.db() as c:

            c.execute('BEGIN IMMEDIATE')

            row=c.execute('SELECT cancel FROM jobs WHERE id=?',(j,)).fetchone()

            if not row:raise KeyError(j)

            if attempt_started:c.execute('UPDATE attempts SET count=MAX(0,count-1) WHERE job=? AND stage=?',(j,stage))

            c.execute('UPDATE jobs SET state=?,error=NULL,next_at=0,updated=? WHERE id=?',('cancelled' if row['cancel'] else 'awaiting_flow_account',time.time(),j))

            self.event(c,j,stage,'awaiting_flow_account','Đã dừng ở điểm an toàn để giữ ảnh và đổi tài khoản Flow.')

    def lock(self,owner,ttl=30):

        with self.db() as c:

            c.execute('BEGIN IMMEDIATE'); r=c.execute('SELECT * FROM worker_lock WHERE id=1').fetchone()

            if r and r['owner']!=owner and r['expires']>time.time(): return False

            c.execute('INSERT OR REPLACE INTO worker_lock VALUES(1,?,?)',(owner,time.time()+ttl)); return True

    def release(self,owner):

        with self.db() as c: c.execute('DELETE FROM worker_lock WHERE owner=?',(owner,))



class Worker:

    """One local worker lease; heartbeated by service even during blocking stages."""

    def __init__(self,store,handlers,max_attempts=3,backoff=2):

        self.store=store;self.handlers=handlers;self.max_attempts=max_attempts;self.backoff=backoff;self.owner=str(uuid.uuid4())

    def step(self):

        s=self.store

        if not s.lock(self.owner): return False

        try:

            jobs=[j for j in s.list() if j['state'] in ('queued','running','retrying') and j['next_at']<=time.time()]

            if not jobs:return False

            j=jobs[-1]; jid=j['id']; stage=next((x for x in STAGES if x not in j['checkpoints']),None)

            if not stage: raise PermanentError('Missing verified completion transition')

            allowed_attempts=s.attempt_limit(jid,stage,self.max_attempts)

            attempt_started=False

            try:

                from .meme_migration import migrate_job
                j=migrate_job(s,jid,lease_owner=self.owner)
                stage=next((x for x in STAGES if x not in j['checkpoints']),None)
                allowed_attempts=s.attempt_limit(jid,stage,self.max_attempts)

                s.active(jid)

                # A checkpoint is trusted only if every attested file still matches.

                for cp in j['checkpoints'].values():

                    for a in cp.get('assets',[]):

                        if not Path(a['path']).is_file() or digest(a['path'])!=a['sha256']: raise PermanentError('Checkpoint asset missing or changed')

                with s.db() as c:

                    c.execute('BEGIN IMMEDIATE')

                    if s.flow_workers_blocked(c):return False

                    row=c.execute('SELECT count FROM attempts WHERE job=? AND stage=?',(jid,stage)).fetchone(); count=(row[0] if row else 0)+1

                    if count>allowed_attempts: raise PermanentError('Retry budget exhausted after restart')

                    c.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,?)',(jid,stage,count))

                    c.execute("UPDATE jobs SET state='running',stage=?,error=NULL,updated=? WHERE id=?",(stage,time.time(),jid));s.event(c,jid,stage,'started')

                    attempt_started=True

                value=self.handlers[stage](j,lambda:s.active(jid))

                s.active(jid)

                if not isinstance(value,dict):raise PermanentError('Stage returned invalid checkpoint')

                if stage=='verify' and value.get('verified') is not True:raise PermanentError('Verification did not pass')

                mirror=Path(j['output'])/(stage+'.json');temporary=mirror.with_suffix('.part.json')

                temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8');temporary.replace(mirror)

                with s.db() as c:

                    c.execute('INSERT OR REPLACE INTO checkpoints VALUES(?,?,?)',(jid,stage,json.dumps(value)))

                    c.execute('UPDATE jobs SET state=?,error=NULL,next_at=0,updated=? WHERE id=?',('completed' if stage=='verify' else 'queued',time.time(),jid));s.event(c,jid,stage,'completed')

            except AwaitingFlowAccount:

                s.park_flow_account(jid,stage,attempt_started)

            except AwaitingVisualReview as e:

                with s.db() as c:

                    c.execute('UPDATE attempts SET count=MAX(0,count-1) WHERE job=? AND stage=?',(jid,stage))

                    c.execute("UPDATE jobs SET state='awaiting_visual_review',error=NULL,next_at=0,updated=? WHERE id=?",(time.time(),jid))

                    s.event(c,jid,stage,'awaiting_visual_review',str(e)[:1000])

            except Cancelled:

                with s.db() as c:c.execute("UPDATE jobs SET state='cancelled',updated=? WHERE id=?",(time.time(),jid));s.event(c,jid,stage,'cancelled')

            except Exception as e:

                if s.flow_pause_requested(jid):

                    s.park_flow_account(jid,stage,attempt_started)

                    return True

                attempts=s.get(jid)['attempts'].get(stage,0)

                terminal=isinstance(e,PermanentError) or attempts>=allowed_attempts

                with s.db() as c:

                    c.execute('UPDATE jobs SET state=?,error=?,next_at=?,updated=? WHERE id=?',('failed' if terminal else 'retrying',str(e)[:2000],time.time()+self.backoff*2**max(0,attempts-1),time.time(),jid));s.event(c,jid,stage,'failed' if terminal else 'retry',str(e)[:2000])

            return True

        finally:s.release(self.owner)
