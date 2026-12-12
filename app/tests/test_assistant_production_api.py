import json,tempfile,time,unittest
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_scene_editor import ready_job
from videostudio.assistant_auth import AssistantAuth
from videostudio.assistant_store import AssistantStore
from videostudio.assistant_api import register_assistant_routes
from videostudio.assistant_daemon import create_daemon_app
from videostudio.assistant_production import issue_capability
from videostudio.scene_editor import SceneEditor
from videostudio.scene_images import SceneImageJobs
from videostudio.scene_motion import SceneMotionJobs
from videostudio.content_factory import ContentFactory


class ProductionApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);root=Path(self.tmp.name)
        self.store,self.job=ready_job(root);self.editor=SceneEditor(self.store);self.images=SceneImageJobs(self.store,self.editor);self.motion=SceneMotionJobs(self.store,self.editor)
        self.ast=AssistantStore(root/'assistant.sqlite3',allowed_media_roots=[root]);self.auth=AssistantAuth(root)
        self.factory=ContentFactory(self.store,lambda *a:None)
        agy=root/'agy.exe';agy.write_bytes(b'no-real-model')
        self.daemon_app=create_daemon_app(root,vs_store=self.store,ast_store=self.ast,auth=self.auth,agy_path=agy,
            sandbox_probe_runner=lambda *a:{'exit_code':0,'status':'SUCCESS'},production_dispatch=self.dispatch,stream_runner=self.stream)
        self.daemon=TestClient(self.daemon_app)
        main=FastAPI();register_assistant_routes(main,self.store,data_dir=root,auth=self.auth,ast_store=self.ast,daemon_transport=self.daemon,
            production_services={'editor':self.editor,'images':self.images,'motion':self.motion,'factory':self.factory,'sandbox_check':lambda:True})
        self.client=TestClient(main)
        r=self.client.post('/api/assistant/auth/local',json={'owner_key':self.auth.read_owner_key()});r.raise_for_status()
        self.client.headers.update({'X-Assistant-CSRF':r.json()['csrf_token'],'Origin':'http://testserver'})
        view=self.editor.view(self.job['id']);row=view['scenes'][0]
        self.args={'job_id':self.job['id'],'scene_id':row['scene_id'],'editor_version':view['version'],'expected_image_sha256':row['image_sha256'],'prompt':'A physically correct new scene.'}

    def dispatch(self,operation,args,ticket):
        r=self.client.post('/api/assistant/internal/production',headers={'X-Assistant-IPC-Token':self.auth.ensure_ipc_secret(),'X-Assistant-Capability':ticket},json={'operation':operation,'arguments':args})
        if r.status_code!=200:raise ValueError(r.json())
        return r.json()['result']

    def stream(self,cmd,cwd,env,cancel):
        config=json.loads((cwd/'.agents/mcp_config.json').read_text(encoding='utf8'));server=config['mcpServers']['videostudio_production']
        self.assertTrue(server['serverUrl'].endswith('/mcp/production'))
        r=self.daemon.post('/mcp/production',headers=server['headers'],json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'vs_queue_scene_redraw','arguments':self.args}})
        self.assertEqual(r.status_code,200,r.text);self.assertFalse(r.json()['result']['isError'],r.text)
        return 0,iter([json.dumps({'event':'result','result':{'status':'SUCCESS','response':'Đã xếp ảnh đề xuất vào hàng đợi.'}})])

    def test_full_owner_proxy_cli_mcp_and_standard_queue_path(self):
        r=self.client.post('/api/assistant/conversations',json={'mode':'production','scoped_job_id':self.job['id']});self.assertEqual(r.status_code,201,r.text);cid=r.json()['conversation']['id']
        body={'client_turn_id':'one-request','prompt':'Vẽ lại cảnh này','context':{'job_id':self.job['id']}}
        r=self.client.post('/api/assistant/conversations/'+cid+'/messages',json=body);self.assertEqual(r.status_code,200,r.text);tid=r.json()['turn']['id']
        for _ in range(300):
            if self.ast.get_turn(tid)['status'] not in ('queued','running'):break
            time.sleep(.01)
        self.assertEqual(self.ast.get_turn(tid)['status'],'succeeded',self.ast.get_turn(tid))
        self.assertEqual(len(self.images.list(self.job['id'],self.args['scene_id'])),1)
        r=self.client.post('/api/assistant/conversations/'+cid+'/messages',json=body)
        self.assertFalse(r.json()['created']);self.assertEqual(len(self.images.list(self.job['id'],self.args['scene_id'])),1)

    def test_ipc_and_capability_are_both_required(self):
        body={'operation':'vs_queue_scene_redraw','arguments':self.args}
        self.assertEqual(self.client.post('/api/assistant/internal/production',json=body).status_code,401)
        self.assertEqual(self.client.post('/api/assistant/internal/production',headers={'X-Assistant-IPC-Token':self.auth.ensure_ipc_secret()},json=body).status_code,403)

    def test_readonly_ticket_cannot_list_or_call_production_tools(self):
        conv=self.ast.create_conversation();turn,_=self.ast.create_or_get_turn(conv['id'],'readonly','Read');self.ast.update_turn(turn['id'],status='running')
        headers={'X-Assistant-IPC-Token':self.auth.ensure_ipc_secret(),'X-Assistant-Capability':issue_capability(self.auth,conv,turn,None)}
        r=self.daemon.post('/mcp/production',headers=headers,json={'jsonrpc':'2.0','id':1,'method':'tools/list'})
        self.assertEqual(r.status_code,403)
        r=self.daemon.post('/mcp/readonly',headers=headers,json={'jsonrpc':'2.0','id':1,'method':'tools/list'})
        self.assertEqual(len(r.json()['result']['tools']),4)

    def test_failed_sandbox_prevents_enabling_production(self):
        self.daemon_app.state.sandbox_state['enforced']=False
        self.assertEqual(self.client.post('/api/assistant/conversations',json={'mode':'production'}).status_code,403)
