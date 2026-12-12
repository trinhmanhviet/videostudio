"""Narrow, version-bound production tools. All work goes through existing VideoStudio queues."""
from __future__ import annotations
import hashlib,json,time
from pathlib import Path
from typing import Literal
import jwt
from pydantic import BaseModel,ConfigDict,Field,StrictInt,StrictStr,ValidationError
from . import assistant_sandbox
from .assistant_store import sanitize_payload


class Args(BaseModel):
    model_config=ConfigDict(extra='forbid')
class JobArgs(Args):
    job_id: StrictStr=Field(min_length=1,max_length=100)
class EditorArgs(JobArgs):
    editor_version: StrictInt=Field(ge=0)
class SceneArgs(EditorArgs):
    scene_id: StrictStr=Field(min_length=1,max_length=150)
    expected_image_sha256: StrictStr=Field(pattern=r'^[a-fA-F0-9]{64}$')
class PromptArgs(SceneArgs):
    prompt: StrictStr=Field(min_length=1,max_length=12000)
class ImageArgs(SceneArgs):
    prompt: StrictStr|None=Field(default=None,min_length=1,max_length=12000)
    provider: Literal['comfy','flow','chatgpt','meta']|None=None
class ApplyArgs(SceneArgs):
    task_id: StrictStr=Field(min_length=1,max_length=100)
    expected_candidate_sha256: StrictStr=Field(pattern=r'^[a-fA-F0-9]{64}$')
class MotionArgs(SceneArgs):
    prompt: StrictStr|None=Field(default=None,min_length=1,max_length=4000)
class TitleArgs(EditorArgs):
    title: StrictStr=Field(min_length=1,max_length=45)
class AttachedImageArg(Args):
    artifact_id: StrictStr=Field(min_length=6,max_length=120)
    description: StrictStr=Field(default='Ảnh tư liệu',max_length=300)
    usage: Literal['direct','reference']='direct'
class FactoryArgs(Args):
    project: StrictStr=Field(min_length=1,max_length=200)
    content: StrictStr=Field(min_length=1,max_length=1_000_000)
    voice_id: StrictStr=Field(min_length=1,max_length=150)
    style: Literal['news','case','meme']='news'
    image_provider: Literal['comfy','flow','chatgpt','meta','pool']='comfy'
    motion_mode: Literal['still','h3']='still'
    duration_seconds: StrictInt=Field(default=60,ge=8,le=3600)
    attached_images: list[AttachedImageArg]=Field(default_factory=list,max_length=20)
class ReplaceImageArgs(SceneArgs):
    image_artifact_id: StrictStr=Field(min_length=6,max_length=120)
    fit: Literal['cover','contain']='cover'
class FetchRefImageArgs(Args):
    url: StrictStr=Field(min_length=10,max_length=2000)
    description: StrictStr=Field(default='Ảnh tư liệu',max_length=300)
class StateArgs(Args):
    job_id: StrictStr|None=None
    scene_id: StrictStr|None=None
class CandidateArgs(JobArgs):
    scene_id: StrictStr=Field(min_length=1,max_length=150)
    task_id: StrictStr=Field(min_length=1,max_length=100)


MODELS={'vs_update_scene_prompt':PromptArgs,'vs_queue_scene_redraw':ImageArgs,
        'vs_apply_scene_image':ApplyArgs,'vs_replace_scene_image':ReplaceImageArgs,
        'vs_queue_scene_motion':MotionArgs,'vs_export_revision':EditorArgs,
        'vs_update_portrait_title':TitleArgs,'vs_submit_factory_item':FactoryArgs,
        'vs_fetch_reference_image':FetchRefImageArgs,
        'vs_get_production_state':StateArgs,'vs_get_scene_candidate':CandidateArgs}
READ_TOOLS={'vs_get_production_state','vs_get_scene_candidate'}
DESCRIPTIONS={
 'vs_update_scene_prompt':'Lưu prompt sửa cảnh cho cuộc trò chuyện này; chưa vẽ và chưa đổi ảnh gốc.',
 'vs_queue_scene_redraw':'Xếp tạo ảnh đề xuất vào hàng đợi chuẩn, dùng prompt đã lưu nếu không truyền prompt. Chưa áp dụng ảnh.',
 'vs_get_scene_candidate':'Kiểm tra task tạo ảnh. Khi xong, lấy artifact và ảnh để xem trước khi chọn.',
 'vs_apply_scene_image':'Chọn ảnh đề xuất đã xem, kiểm tra SHA ảnh nguồn, candidate và phiên bản editor. Giữ nguyên ảnh/video gốc.',
 'vs_replace_scene_image':'Thay trực tiếp ảnh thật/ảnh tư liệu (theo image_artifact_id đã upload hoặc tải về) vào một cảnh cụ thể qua SceneEditor; giữ nguyên ảnh gốc và tăng editor_version.',
 'vs_queue_scene_motion':'Xếp làm lại clip H3 của ảnh đang chọn qua hàng đợi GPU tuần tự.',
 'vs_export_revision':'Xuất một video con từ ảnh đang chọn và tiêu đề dọc đã lưu; giữ âm thanh/thời gian và video cha.',
 'vs_update_portrait_title':'Lưu tiêu đề dọc mới (tối đa 45 ký tự), chỉ áp dụng khi xuất revision tiếp theo.',
 'vs_submit_factory_item':'Thêm một kịch bản vào ContentFactory, có thể đính kèm ảnh thật/ảnh tư liệu qua attached_images ([{artifact_id, description, usage: "direct"|"reference"}]). Dùng usage="direct" để ghép nguyên ảnh tư liệu thật vào cảnh tương ứng không bị AI bịa, hoặc "reference" làm ảnh mẫu cho ComfyUI; image_provider="pool" cần tối thiểu 3 ảnh thật. Chỉ dùng trong cuộc trò chuyện không giới hạn job.',
 'vs_fetch_reference_image':'Tải một ảnh tư liệu công khai từ URL https:// (ví dụ Wikipedia/Wikimedia) có chống SSRF, kiểm tra pixel và trả về image_artifact_id + workspace_path để xem bằng read_file trước khi gắn vào job hoặc thay ảnh cảnh.',
 'vs_get_production_state':'Đọc editor_version, scene_id, SHA ảnh hiện hành, hàng đợi và draft; dùng trước khi sửa. Bỏ job_id để xem giọng đọc/cấu hình.',
}

def tool_definitions():
    return [{'name':name,'description':DESCRIPTIONS[name],'inputSchema':model.model_json_schema()} for name,model in MODELS.items()]

def issue_capability(auth,conv,turn,scope,ttl=1800):
    return jwt.encode({'iss':'videostudio','aud':'assistant-mcp','exp':int(time.time())+ttl,
        'cid':conv['id'],'tid':turn['id'],'mode':conv.get('mode','readonly'),'scope':scope or ''},auth._signing_secret(),algorithm='HS256')

def verified_context(auth,ast_store,token,production=False):
    try:
        cap=jwt.decode(token,auth._signing_secret(),algorithms=['HS256'],issuer='videostudio',audience='assistant-mcp',
                       options={'require':['exp','cid','tid','mode','scope']})
    except (jwt.PyJWTError,TypeError,ValueError) as exc:
        raise PermissionError('Capability của lượt trợ lý không hợp lệ hoặc hết hạn') from exc
    conv=ast_store.get_conversation(cap['cid']);turn=ast_store.get_turn(cap['tid'])
    if not conv or not turn or turn['conversation_id']!=conv['id'] or turn['status']!='running':
        raise PermissionError('Lượt trợ lý đã kết thúc hoặc không thuộc cuộc trò chuyện này')
    context=json.loads(turn.get('context_json') or 'null') or {}
    scope=conv.get('scoped_job_id') or context.get('job_id') or None
    if cap['scope']!=(scope or '') or cap['mode']!=conv['mode']:
        raise PermissionError('Phạm vi hoặc chế độ đã thay đổi; cần một lượt mới')
    if production and conv['mode']!='production':
        raise PermissionError('Cuộc trò chuyện đang chỉ đọc')
    return conv,turn,scope

def sandbox_receipt_current(data_dir):
    """Check existing proof without launching an AI probe during a business action."""
    try:
        data=json.loads((Path(data_dir)/'assistant-sandbox-receipt.json').read_text(encoding='utf8'))
        info=assistant_sandbox.detect_os_info();agy=assistant_sandbox.default_agy_path()
        fingerprint=f"{info.get('platform')}:{info.get('build')}:{info.get('ubr')}:{assistant_sandbox._file_sha256(agy)}"
        return data.get('enforced') is True and data.get('probe_status')=='SUCCESS' and data.get('policy_version')==assistant_sandbox.RECEIPT_POLICY_VERSION and data.get('fingerprint')==fingerprint
    except (OSError,ValueError,TypeError):return False


class ProductionService:
    def __init__(self,store,ast_store,auth,editor,images,motion,factory,voices=None,sandbox_check=None,pool_root=None,reference_fetcher=None):
        self.store,self.ast,self.auth=store,ast_store,auth
        self.editor,self.images,self.motion,self.factory,self.voices=editor,images,motion,factory,voices
        self.sandbox_check=sandbox_check or (lambda:sandbox_receipt_current(ast_store.db_path.parent))
        self.pool_root=pool_root
        self.reference_fetcher=reference_fetcher
        with self.ast.db() as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS assistant_production_actions(
              id TEXT PRIMARY KEY,conversation_id TEXT NOT NULL,turn_id TEXT NOT NULL,operation TEXT NOT NULL,
              arguments TEXT NOT NULL,status TEXT NOT NULL,result TEXT,error TEXT,created REAL NOT NULL);
              CREATE TABLE IF NOT EXISTS assistant_production_drafts(
              conversation_id TEXT NOT NULL,job_id TEXT NOT NULL,kind TEXT NOT NULL,scene_id TEXT NOT NULL,
              value TEXT NOT NULL,source_sha256 TEXT,editor_version INTEGER NOT NULL,updated REAL NOT NULL,
              PRIMARY KEY(conversation_id,job_id,kind,scene_id));''')

    def execute(self,token,operation,arguments):
        conv,turn,scope=verified_context(self.auth,self.ast,token,production=True)
        if not self.sandbox_check():raise PermissionError('Sandbox chưa có kiểm định hợp lệ; trợ lý chỉ được đọc')
        if operation not in MODELS:raise PermissionError('Công cụ không được phép')
        try:args=MODELS[operation].model_validate(arguments).model_dump(exclude_none=True)
        except ValidationError as exc:raise ValueError(str(exc)) from exc
        jid=args.get('job_id')
        if scope and (operation=='vs_submit_factory_item' or (operation!='vs_fetch_reference_image' and jid!=scope)):
            raise PermissionError('Thao tác nằm ngoài video được cấp cho cuộc trò chuyện')
        if operation in READ_TOOLS:return self._dispatch(conv,operation,args,None)
        draft_binding=None
        if operation=='vs_export_revision':draft_binding=self._draft(conv['id'],jid,'portrait_title')
        if operation=='vs_queue_scene_redraw' and not args.get('prompt'):draft_binding=self._draft(conv['id'],jid,'scene_prompt',args['scene_id'])
        identity=hashlib.sha256(json.dumps([turn['id'],operation,args,draft_binding],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        with self.ast.db() as c:
            inserted=c.execute('INSERT OR IGNORE INTO assistant_production_actions VALUES(?,?,?,?,?,\'running\',NULL,NULL,?)',
                (identity,conv['id'],turn['id'],operation,json.dumps(args,ensure_ascii=False),time.time())).rowcount
            old=c.execute('SELECT * FROM assistant_production_actions WHERE id=?',(identity,)).fetchone()
        if not inserted:
            if old['status']=='completed':return json.loads(old['result'])
            if old['status']=='failed':raise ValueError(old['error'])
            return {'status':'uncertain','action_id':identity,'message':'Đã nhận yêu cầu; kiểm tra hàng đợi, không gửi lặp.'}
        try:
            result=sanitize_payload(self._dispatch(conv,operation,args,'assistant-'+identity))
            if result.get('job_id'):
                result['project']=self.store.get(result['job_id'])['request'].get('project','')
            with self.ast.db() as c:c.execute("UPDATE assistant_production_actions SET status='completed',result=? WHERE id=?",(json.dumps(result,ensure_ascii=False),identity))
            self.ast.append_event(conv['id'],turn['id'],'production_action',{'operation':operation,'result':result})
            return result
        except Exception as exc:
            with self.ast.db() as c:c.execute("UPDATE assistant_production_actions SET status='failed',error=? WHERE id=?",(str(exc)[:1500],identity))
            raise

    def _view(self,args,scene=False):
        view=self.editor.view(args['job_id'])
        if not view['editable']:raise ValueError('Video đang chạy hoặc chưa sẵn sàng sửa cảnh')
        if args.get('editor_version')!=view['version']:raise ValueError('Stale editor_version: cảnh đã thay đổi, hãy đọc trạng thái mới')
        row=None
        if scene:
            row=self.editor._scene(view,args['scene_id'])
            from .core import digest
            if row['image_sha256']!=args['expected_image_sha256'].lower() or digest(row['image_path'])!=row['image_sha256']:
                raise ValueError('Stale image SHA: ảnh nguồn đã thay đổi')
        return view,row

    def _draft(self,cid,jid,kind,scene=''):
        with self.ast.db() as c:r=c.execute('SELECT * FROM assistant_production_drafts WHERE conversation_id=? AND job_id=? AND kind=? AND scene_id=?',(cid,jid,kind,scene)).fetchone()
        return dict(r) if r else None

    def _save_draft(self,conv,args,kind,value):
        view,row=self._view(args,kind=='scene_prompt')
        if not value.strip() or '\x00' in value or (kind=='portrait_title' and any(c in value for c in '\r\n')):raise ValueError('Nội dung không hợp lệ')
        with self.ast.db() as c:c.execute('INSERT OR REPLACE INTO assistant_production_drafts VALUES(?,?,?,?,?,?,?,?)',
            (conv['id'],args['job_id'],kind,args.get('scene_id',''),value.strip(),row['image_sha256'] if row else None,view['version'],time.time()))
        return {'status':'draft','value':value.strip(),'editor_version':view['version'],'applies_on_export':kind=='portrait_title'}

    def _dispatch(self,conv,operation,args,key):
        cid=conv['id'];jid=args.get('job_id')
        if operation=='vs_update_scene_prompt':return self._save_draft(conv,args,'scene_prompt',args['prompt'])
        if operation=='vs_update_portrait_title':return self._save_draft(conv,args,'portrait_title',args['title'])
        if operation=='vs_queue_scene_redraw':
            view,row=self._view(args,True);draft=self._draft(cid,jid,'scene_prompt',args['scene_id'])
            if not args.get('prompt') and draft and draft['source_sha256']!=row['image_sha256']:raise ValueError('Prompt draft thuộc ảnh nguồn cũ')
            prompt=args.get('prompt') or (draft or {}).get('value') or row['visual_prompt']
            provider=args.get('provider') or self.store.get(jid)['request'].get('image_provider','comfy')
            task=self.images.start(jid,args['scene_id'],prompt,provider,key,view['version'])
            return {'status':task['state'],'task_id':task['id'],'job_id':jid,'scene_id':args['scene_id']}
        if operation=='vs_apply_scene_image':
            view,row=self._view(args,True);task=self.images.scoped(jid,args['scene_id'],args['task_id'])
            if task['source_image_sha256']!=row['image_sha256']:raise ValueError('Candidate thuộc ảnh nguồn cũ')
            candidate=self.images.candidate(jid,args['scene_id'],args['task_id'])
            from .core import digest
            if digest(candidate)!=args['expected_candidate_sha256'].lower():raise ValueError('Candidate SHA đã thay đổi')
            updated=self.images.apply(jid,args['scene_id'],args['task_id'],view['version'],'cover')
            chosen=self.editor._scene(updated,args['scene_id'])
            artifact=self.ast.register_artifact(Path(chosen['image_path']),'scene_image','image/png',conversation_id=cid,job_id=jid,scene_id=args['scene_id'])
            with self.ast.db() as c:c.execute("UPDATE assistant_production_drafts SET source_sha256=?,editor_version=? WHERE conversation_id=? AND job_id=? AND kind='scene_prompt' AND scene_id=?",(chosen['image_sha256'],updated['version'],cid,jid,args['scene_id']))
            return {'status':'applied','editor_version':updated['version'],'image_sha256':chosen['image_sha256'],'job_id':jid,'scene_id':args['scene_id'],'image_artifact_id':artifact['id'],'markdown':f'![Ảnh đang chọn](artifact://{artifact["id"]})'}
        if operation=='vs_replace_scene_image':
            view,row=self._view(args,True)
            art=self.ast.resolve_artifact(args['image_artifact_id'])
            if not str(art.get('mime') or '').startswith('image/'):
                raise ValueError('Tài nguyên đính kèm không phải là ảnh hợp lệ')
            raw_bytes=Path(art['real_path']).read_bytes()
            updated=self.editor.replace(jid,args['scene_id'],raw_bytes,args['fit'],view['version'])
            chosen=self.editor._scene(updated,args['scene_id'])
            new_art=self.ast.register_artifact(Path(chosen['image_path']),'scene_image','image/png',conversation_id=cid,job_id=jid,scene_id=args['scene_id'])
            with self.ast.db() as c:c.execute("UPDATE assistant_production_drafts SET source_sha256=?,editor_version=? WHERE conversation_id=? AND job_id=? AND kind='scene_prompt' AND scene_id=?",(chosen['image_sha256'],updated['version'],cid,jid,args['scene_id']))
            return {'status':'applied','editor_version':updated['version'],'image_sha256':chosen['image_sha256'],'job_id':jid,'scene_id':args['scene_id'],'image_artifact_id':new_art['id'],'markdown':f'![Ảnh tư liệu đã gắn](artifact://{new_art["id"]})'}
        if operation=='vs_fetch_reference_image':
            from . import assistant_uploads
            fetcher=self.reference_fetcher or assistant_uploads.fetch_public_reference_image
            saved=fetcher(self.ast,self.ast.db_path.parent,args['url'],description=args.get('description') or 'Ảnh tư liệu',conversation_id=cid)
            return {'status':'ready','artifact_id':saved['artifact_id'],'image_artifact_id':saved['artifact_id'],'sha256':saved['sha256'],'label':saved['label'],'width':saved['width'],'height':saved['height'],'source_url':saved.get('source_url',args['url']),'markdown':saved['markdown']}
        if operation=='vs_queue_scene_motion':
            view,row=self._view(args,True)
            task=self.motion.start(jid,row['index'],args.get('prompt'),expected_image_sha256=row['image_sha256'],editor_version=view['version'])
            return {'status':task['state'],'task_id':task['id'],'job_id':jid,'scene_id':row['scene_id']}
        if operation=='vs_export_revision':
            view,_=self._view(args)
            with self.store.db() as c:
                pending=c.execute("SELECT COUNT(*) FROM scene_image_tasks WHERE job=? AND state IN ('queued','running')",(jid,)).fetchone()[0]
                pending+=c.execute("SELECT COUNT(*) FROM scene_motion_tasks WHERE job=? AND state IN ('queued','running')",(jid,)).fetchone()[0]
            if pending:raise ValueError('Còn ảnh/clip đang chờ hoặc đang tạo; chưa xuất revision')
            title=self._draft(cid,jid,'portrait_title')
            child=self.editor.export(jid,view['version'],key,confirm_all=True,portrait_title=title['value'] if title else None)
            return {'status':child['state'],'job_id':child['id'],'parent_job_id':jid,'stage':child['stage'],'message':'Đã xếp bản xuất mới; chưa hoàn tất video.'}
        if operation=='vs_submit_factory_item':
            if not self.factory:raise ValueError('ContentFactory chưa sẵn sàng')
            defaults={k:args[k] for k in ('voice_id','image_provider','motion_mode','duration_seconds')}
            attached=args.get('attached_images') or []
            pool_id=None
            pool_entries=[]
            if attached:
                from . import image_pool
                pool_seed=hashlib.sha256(json.dumps([key,attached],sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:32]
                pool_id=pool_seed
                for num,item in enumerate(attached,1):
                    art=self.ast.resolve_artifact(item['artifact_id'])
                    if not str(art.get('mime') or '').startswith('image/'):
                        raise ValueError(f"Tài nguyên {item['artifact_id']} không phải tệp ảnh hợp lệ")
                    raw_bytes=Path(art['real_path']).read_bytes()
                    entry=image_pool.add_picture(
                        pool_id,
                        raw_bytes,
                        item.get('description') or 'Ảnh tư liệu',
                        f"artifact://{item['artifact_id']}",
                        'ref',
                        num,
                        root=self.pool_root,
                        usage=item.get('usage','direct'),
                    )
                    if not entry:
                        raise ValueError(f"Ảnh {item['artifact_id']} quá nhỏ (<300px) hoặc tỷ lệ vượt giới hạn 4:1")
                    pool_entries.append(entry)
                image_pool.save_pool(pool_id,pool_entries,root=self.pool_root)
                if defaults['image_provider']=='pool':
                    if len(pool_entries)<image_pool.MIN_POOL:
                        raise ValueError(f"Chế độ image_provider='pool' cần tối thiểu {image_pool.MIN_POOL} ảnh thật; với 1–2 ảnh hãy dùng image_provider='comfy' cùng attached_images.")
                    defaults['image_pool']=pool_id
                else:
                    defaults['reference_pool']=pool_id
            elif defaults['image_provider']=='pool':
                raise ValueError("Chế độ image_provider='pool' bắt buộc phải truyền ít nhất 3 ảnh trong attached_images.")
            batch=self.factory.create_batch({'project':args['project'],'style':args['style'],'input_mode':'script','defaults':defaults,'items':[{'content':args['content']}]},key)
            msg=(f"Đã thêm kịch bản kèm {len(pool_entries)} ảnh tư liệu vào hàng đợi, chưa tạo xong video." if pool_entries else 'Đã thêm kịch bản vào hàng đợi, chưa tạo xong video.')
            out={'status':'queued','batch_id':batch['id'],'attached_images_count':len(pool_entries),'message':msg}
            if pool_id:
                out['image_pool' if defaults['image_provider']=='pool' else 'reference_pool']=pool_id
            return out
        if operation=='vs_get_production_state':return self._state(conv,args)
        if operation=='vs_get_scene_candidate':return self._candidate(conv,args)
        raise PermissionError('Công cụ không được phép')

    def _state(self,conv,args):
        jid=args.get('job_id')
        if not jid:
            catalog=self.voices.catalog() if self.voices else {'voices':[]}
            return {'voices':[{'id':v.get('id'),'name':v.get('name')} for v in catalog.get('voices',[])],
                    'image_providers':['comfy','flow','chatgpt','meta'],'motion_modes':['still','h3']}
        view=self.editor.view(jid)
        rows=[r for r in view['scenes'] if not args.get('scene_id') or r['scene_id']==args['scene_id']]
        if args.get('scene_id') and not rows:raise ValueError('Không có cảnh này')
        with self.store.db() as c:
            images=[dict(r) for r in c.execute('SELECT id AS task_id,scene,state,error FROM scene_image_tasks WHERE job=? ORDER BY created DESC LIMIT 20',(jid,))]
            motions=[dict(r) for r in c.execute('SELECT id AS task_id,scene_index,state,error FROM scene_motion_tasks WHERE job=? ORDER BY created DESC LIMIT 20',(jid,))]
        with self.ast.db() as c:
            drafts=[dict(r) for r in c.execute('SELECT kind,scene_id,value,source_sha256 FROM assistant_production_drafts WHERE conversation_id=? AND job_id=?',(conv['id'],jid))]
            exports=[json.loads(r['result']) for r in c.execute("SELECT result FROM assistant_production_actions WHERE conversation_id=? AND operation='vs_export_revision' AND status='completed' ORDER BY created DESC LIMIT 10",(conv['id'],))]
        revisions=[]
        for result in exports:
            if result.get('parent_job_id')==jid:
                child=self.store.get(result['job_id']);revisions.append({'job_id':child['id'],'state':child['state'],'stage':child['stage'],'error':child.get('error')})
        return {'job_id':jid,'editor_version':view['version'],'editable':view['editable'],'can_export':view['can_export'],
                'scenes':[{k:r[k] for k in ('scene_id','index','image_sha256')} for r in rows],
                'image_tasks':images,'motion_tasks':motions,'drafts':drafts,'revisions':revisions}

    def _candidate(self,conv,args):
        task=self.images.scoped(args['job_id'],args['scene_id'],args['task_id'])
        result={'task_id':task['id'],'status':task['state'],'error':task.get('error'),'job_id':args['job_id'],'scene_id':args['scene_id']}
        if task['state'] not in ('completed','applied'):return result
        path=self.images.candidate(args['job_id'],args['scene_id'],args['task_id'])
        from .core import digest
        sha=digest(path);artifact=self.ast.register_artifact(path,'scene_image','image/png',conversation_id=conv['id'],job_id=args['job_id'],scene_id=args['scene_id'])
        result.update(candidate_sha256=sha,image_artifact_id=artifact['id'],markdown=f'![Ảnh đề xuất]('+'artifact://'+artifact['id']+')')
        return result
