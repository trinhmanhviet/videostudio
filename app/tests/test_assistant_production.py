import json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from PIL import Image

from test_scene_editor import ready_job
from videostudio.assistant_auth import AssistantAuth
from videostudio.assistant_store import AssistantStore
from videostudio.scene_editor import SceneEditor
from videostudio.scene_images import SceneImageJobs
from videostudio.scene_motion import SceneMotionJobs
from videostudio.content_factory import ContentFactory
from videostudio import assistant_production as production


class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.store,self.job=ready_job(self.root)
        self.ast=AssistantStore(self.root/'assistant.sqlite3',allowed_media_roots=[self.root])
        self.auth=AssistantAuth(self.root);self.editor=SceneEditor(self.store)
        self.images=SceneImageJobs(self.store,self.editor);self.motion=SceneMotionJobs(self.store,self.editor)
        self.factory=ContentFactory(self.store,lambda *args:None)
        self.service=production.ProductionService(self.store,self.ast,self.auth,self.editor,self.images,self.motion,self.factory,sandbox_check=lambda:True)
        self.conv=self.ast.create_conversation(mode='production',scoped_job_id=self.job['id'])
        self.turn,_=self.ast.create_or_get_turn(self.conv['id'],'turn-1','Sửa cảnh này');self.ast.update_turn(self.turn['id'],status='running')
        self.token=production.issue_capability(self.auth,self.conv,self.turn,self.job['id'])
        self.view=self.editor.view(self.job['id']);self.row=self.view['scenes'][0]
        self.args={'job_id':self.job['id'],'scene_id':self.row['scene_id'],'editor_version':self.view['version'],'expected_image_sha256':self.row['image_sha256']}
    def call(self,name,**args):return self.service.execute(self.token,name,args)

    def test_production_is_explicit_and_unknown_modes_are_rejected(self):
        self.assertEqual(self.conv['mode'],'production')
        self.assertEqual(self.ast.create_conversation()['mode'],'readonly')
        with self.assertRaises(ValueError):self.ast.create_conversation(mode='development')

    def test_draft_and_redraw_use_normal_queue_and_retries_do_not_duplicate(self):
        before=self.store.get(self.job['id'])['checkpoints']
        self.call('vs_update_scene_prompt',**self.args,prompt='The man sits on the scooter with hands on handlebars.')
        first=self.call('vs_queue_scene_redraw',**self.args,provider='comfy')
        second=self.call('vs_queue_scene_redraw',**self.args,provider='comfy')
        self.assertEqual(first['task_id'],second['task_id'])
        task=self.images.get(first['task_id']);self.assertEqual(task['state'],'queued');self.assertIn('scooter',task['prompt'])
        self.assertEqual(self.store.get(self.job['id'])['checkpoints'],before)
        self.assertEqual(len(self.images.list(self.job['id'],self.row['scene_id'])),1)

    def test_stale_version_wrong_scope_and_unknown_fields_never_queue(self):
        for change in ({'editor_version':99},{'expected_image_sha256':'0'*64},{'job_id':'another-job'},{'path':'C:/secret'}):
            with self.subTest(change=change),self.assertRaises((ValueError,PermissionError)):
                self.call('vs_queue_scene_redraw',**dict(self.args,**change),prompt='A valid corrected scene.')
        self.assertEqual(self.images.list(self.job['id'],self.row['scene_id']),[])

    def test_readonly_or_revoked_or_unverified_sessions_cannot_write(self):
        self.ast.update_conversation(self.conv['id'],mode='readonly')
        with self.assertRaises(PermissionError):self.call('vs_queue_scene_redraw',**self.args,prompt='A new scene.')
        self.ast.update_conversation(self.conv['id'],mode='production');self.service.sandbox_check=lambda:False
        with self.assertRaises(PermissionError):self.call('vs_queue_scene_redraw',**self.args,prompt='A new scene.')

    def test_capability_cannot_be_forged_or_reused_after_turn_finishes(self):
        with self.assertRaises(PermissionError):self.service.execute(self.token+'x','vs_get_production_state',{'job_id':self.job['id']})
        self.ast.update_turn(self.turn['id'],status='succeeded')
        with self.assertRaises(PermissionError):self.call('vs_update_scene_prompt',**self.args,prompt='A new scene.')

    def test_status_returns_current_editor_identity_and_tasks(self):
        data=self.call('vs_get_production_state',job_id=self.job['id'])
        self.assertEqual(data['editor_version'],self.view['version'])
        self.assertEqual(data['scenes'][0]['image_sha256'],self.row['image_sha256'])
        self.assertNotIn('image_path',data['scenes'][0])

    def test_candidate_can_be_viewed_and_applied_without_touching_parent_assets(self):
        from videostudio.core import digest
        before=Path(self.row['original_path']).read_bytes()
        queued=self.call('vs_queue_scene_redraw',**self.args,prompt='Corrected scene.')
        path=self.images.candidate_root/(queued['task_id']+'.png');path.parent.mkdir(exist_ok=True)
        Image.new('RGB',(1024,576),'green').save(path)
        with self.store.db() as c:c.execute("UPDATE scene_image_tasks SET state='completed',result=? WHERE id=?",(json.dumps({'candidate_path':str(path),'candidate_sha256':digest(path),'request_id':'test-result'}),queued['task_id']))
        candidate=self.call('vs_get_scene_candidate',job_id=self.job['id'],scene_id=self.row['scene_id'],task_id=queued['task_id'])
        self.assertEqual(candidate['candidate_sha256'],digest(path));self.assertTrue(candidate['image_artifact_id'])
        chosen=self.call('vs_apply_scene_image',**self.args,task_id=queued['task_id'],expected_candidate_sha256=candidate['candidate_sha256'])
        self.assertEqual(chosen['status'],'applied');self.assertGreater(chosen['editor_version'],self.view['version'])
        self.assertEqual(Path(self.row['original_path']).read_bytes(),before)

    def test_export_waits_for_queued_image_and_motion_is_queued_with_source_binding(self):
        self.call('vs_queue_scene_redraw',**self.args,prompt='Corrected scene.')
        with self.assertRaisesRegex(ValueError,'đang'):self.call('vs_export_revision',job_id=self.job['id'],editor_version=self.view['version'])
        with self.store.db() as c:c.execute('UPDATE jobs SET request=? WHERE id=?',(json.dumps(dict(self.job['request'],motion_mode='h3')),self.job['id']))
        result=self.call('vs_queue_scene_motion',**self.args,prompt='The person turns slightly toward the screen.')
        task=self.motion.get(result['task_id']);self.assertEqual(task['state'],'queued')
        self.assertEqual(task['source_image_sha256'],self.row['image_sha256'])

    def test_export_preserves_parent_and_copies_title_draft_to_child(self):
        before=self.store.get(self.job['id'])['checkpoints']
        self.call('vs_update_portrait_title',job_id=self.job['id'],editor_version=self.view['version'],title='Tiêu đề mới')
        result=self.call('vs_export_revision',job_id=self.job['id'],editor_version=self.view['version'])
        child=self.store.get(result['job_id'])
        self.assertNotEqual(child['id'],self.job['id']);self.assertEqual(child['state'],'queued')
        self.assertEqual(child['checkpoints']['images']['portrait_title'],'Tiêu đề mới')
        self.assertEqual(self.store.get(self.job['id'])['checkpoints'],before)

    def test_scoped_chat_cannot_submit_an_unrelated_factory_item(self):
        with self.assertRaises(PermissionError):self.call('vs_submit_factory_item',project='New',content='Một kịch bản mới đầy đủ.',voice_id='fixture')

    def test_global_production_chat_can_submit_one_idempotent_factory_item(self):
        self.ast.update_conversation(self.conv['id'],scoped_job_id=None)
        self.token=production.issue_capability(self.auth,self.ast.get_conversation(self.conv['id']),self.turn,None)
        args={'project':'Video mới','content':'Một kịch bản mới đầy đủ để đưa vào hàng đợi.','voice_id':'fixture'}
        a=self.call('vs_submit_factory_item',**args);b=self.call('vs_submit_factory_item',**args)
        self.assertEqual(a['batch_id'],b['batch_id']);self.assertEqual(len(self.factory.list_batches()),1)
