import json
import tempfile
import unittest
import hashlib
from types import SimpleNamespace
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from videostudio import assistant_auth, assistant_daemon, assistant_store
from videostudio.core import Store


class AssistantDaemonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.outputs = self.root / "outputs"
        self.outputs.mkdir(parents=True, exist_ok=True)
        self.vs_store = Store(self.root / "jobs.sqlite3", self.outputs)
        self.ast_store = assistant_store.AssistantStore(
            self.root / "assistant.sqlite3",
            allowed_media_roots=[self.outputs, self.root],
        )
        self.auth = assistant_auth.AssistantAuth(data_dir=self.root)
        self.fake_agy = self.root / "agy.exe"
        self.fake_agy.write_bytes(b"fake-agy")

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_agy_models_output(self):
        sample = (
            "Fetching available models...\n"
            "gemini-4-neon-high\tGemini 4 Neon (High)\n"
            "gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)\n"
            "gemini-4-carbon-high\tGemini 4 Carbon (High)\n"
            "claude-sonnet-5-5-high\tClaude Sonnet 5.5 (High)\n"
        )
        models = assistant_daemon.parse_agy_models_output(sample)
        ids = [m["id"] for m in models]
        self.assertEqual(
            ids,
            [
                "gemini-4-neon-high",
                "gemini-4-neon-xhigh",
                "gemini-4-carbon-high",
                "claude-sonnet-5-5-high",
            ],
        )

    def test_scene_context_supplies_real_image_snapshot_inside_workspace(self):
        source = self.outputs / 'scene.png'
        Image.new('RGB', (80, 50), 'purple').save(source)
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        art = self.ast_store.register_artifact(source, 'scene_image', 'image/png', job_id='job-1')
        qa = {'job_id':'job-1','scene_index':17,'image_version_sha256':sha,'artifacts':{'image_artifact_id':art['id']}}
        mcp = SimpleNamespace(list_jobs=lambda **kw:{'jobs':[]}, get_scene_qa=lambda **kw:dict(qa))
        engine = assistant_daemon.AgyCliEngine(self.root,self.ast_store,agy_path=self.fake_agy,vs_mcp=mcp)
        ws,_ = engine.prepare_invocation('vision-test','look')
        prompt,_ = engine._build_verified_context_bundle('vision-test','look',{'job_id':'job-1','scene_index':17},'job-1',ws)
        saved = json.loads((ws/'videostudio_scene_qa.json').read_text(encoding='utf8'))
        snapshot = saved['ai_image_inputs'][0]
        target = Path(snapshot['workspace_path'])
        self.assertTrue(target.resolve().is_relative_to(ws.resolve()))
        self.assertEqual(source.read_bytes(),target.read_bytes())
        self.assertEqual(snapshot['sha256'],sha)
        self.assertIn(json.dumps(str(target)),prompt)
        self.assertIn('read_file',prompt)

    def test_changed_source_is_not_presented_as_verified_pixels(self):
        source = self.outputs/'changed.png';Image.new('RGB',(80,50),'red').save(source)
        art = self.ast_store.register_artifact(source,'scene_image','image/png',job_id='job-1')
        qa = {'job_id':'job-1','scene_index':17,'image_version_sha256':'stale-hash','artifacts':{'image_artifact_id':art['id']}}
        mcp = SimpleNamespace(list_jobs=lambda **kw:{'jobs':[]},get_scene_qa=lambda **kw:dict(qa))
        engine = assistant_daemon.AgyCliEngine(self.root,self.ast_store,agy_path=self.fake_agy,vs_mcp=mcp)
        ws,_ = engine.prepare_invocation('stale-test','look')
        prompt,_ = engine._build_verified_context_bundle('stale-test','look',{'job_id':'job-1','scene_index':17},'job-1',ws)
        self.assertIn('changed',prompt.lower())
        self.assertFalse((ws/'videostudio_scene_qa.json').exists())

    def test_command_builder_enforces_sandbox_and_never_skips_permissions(self):
        engine = assistant_daemon.AgyCliEngine(
            data_dir=self.root,
            ast_store=self.ast_store,
            agy_path=self.fake_agy,
            daemon_url="http://127.0.0.1:8880",
            ipc_token="secret-ipc",
        )
        ws, cmd = engine.prepare_invocation(
            conversation_id="conv1",
            prompt="Phân tích cảnh 21",
            external_conversation_id="ext-123",
            model="gemini-4-carbon-high",
            scoped_job_id="job-1",
        )
        self.assertIn("--sandbox", cmd)
        self.assertIn("--output-format", cmd)
        self.assertIn("stream-json", cmd)
        self.assertNotIn("--dangerously-skip-permissions", cmd)
        self.assertIn("--conversation", cmd)
        self.assertIn("ext-123", cmd)

        ws_settings = json.loads((ws / ".gemini" / "settings.json").read_text(encoding="utf-8"))
        denied = ws_settings["permissions"]["deny"]
        self.assertIn("run_command", denied)
        self.assertIn("write_to_file", denied)
        self.assertIn("replace_file_content", denied)
        mcp=json.loads((ws/'.agents/mcp_config.json').read_text(encoding='utf8'))
        self.assertEqual(mcp['mcpServers']['videostudio_readonly']['serverUrl'],'http://127.0.0.1:8880/mcp/readonly')
        self.assertFalse((ws/'.gemini/mcp_config.json').exists())

    def test_exit_code_zero_without_success_result_marks_blocked_or_failed(self):
        # Simulated stream where exit_code == 0, but result.status is PERMISSION_DENIED
        lines = [
            json.dumps({"event": "init", "conversation_id": "ext-99", "init": {}}),
            json.dumps({"event": "result", "result": {"conversation_id": "ext-99", "status": "PERMISSION_DENIED", "response": ""}}),
        ]
        engine = assistant_daemon.AgyCliEngine(
            data_dir=self.root,
            ast_store=self.ast_store,
            agy_path=self.fake_agy,
            daemon_url="http://127.0.0.1:8880",
            ipc_token="secret-ipc",
            stream_runner=lambda cmd, cwd, env, cancel_ev: (0, iter(lines)),
        )
        conv = self.ast_store.create_conversation(title="Blocked test")
        turn, _ = self.ast_store.create_or_get_turn(conv["id"], "ct-1", "Try blocked")
        engine.execute_turn(conv["id"], turn["id"], "Try blocked")
        saved = self.ast_store.get_turn(turn["id"])
        self.assertEqual(saved["status"], "blocked")

    def test_quota_exhausted_fails_fast_without_retry(self):
        attempts = []

        def quota_runner(cmd, cwd, env, cancel_ev):
            attempts.append(1)
            lines = [
                json.dumps({"event": "init", "conversation_id": "ext-q", "init": {}}),
                json.dumps(
                    {
                        "event": "result",
                        "result": {
                            "conversation_id": "ext-q",
                            "status": "ERROR",
                            "error": "RESOURCE_EXHAUSTED: Quota exceeded for model",
                        },
                    }
                ),
            ]
            return 1, iter(lines)

        engine = assistant_daemon.AgyCliEngine(
            data_dir=self.root,
            ast_store=self.ast_store,
            agy_path=self.fake_agy,
            daemon_url="http://127.0.0.1:8880",
            ipc_token="secret-ipc",
            stream_runner=quota_runner,
        )
        conv = self.ast_store.create_conversation(title="Quota test")
        turn, _ = self.ast_store.create_or_get_turn(conv["id"], "ct-q", "Ask")
        engine.execute_turn(conv["id"], turn["id"], "Ask")
        self.assertEqual(len(attempts), 1)  # Zero retry!
        self.assertEqual(self.ast_store.get_turn(turn["id"])["status"], "quota_exceeded")

    def test_daemon_http_rejects_missing_or_wrong_ipc_token(self):
        app = assistant_daemon.create_daemon_app(
            data_dir=self.root,
            vs_store=self.vs_store,
            ast_store=self.ast_store,
            auth=self.auth,
            agy_path=self.fake_agy,
            sandbox_probe_runner=lambda ws, cf: {"exit_code": 0, "status": "SUCCESS"},
        )
        client = TestClient(app)
        r_no = client.get("/internal/status")
        self.assertEqual(r_no.status_code, 401)

        r_ok = client.get("/internal/status", headers={"X-Assistant-IPC-Token": self.auth.ensure_ipc_secret()})
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.json()["mode"], "readonly")


if __name__ == "__main__":
    unittest.main()
