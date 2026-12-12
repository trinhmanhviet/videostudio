import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image

from videostudio import assistant_readonly_mcp, assistant_store
from videostudio.core import Store


class AssistantReadonlyMcpTests(unittest.TestCase):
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

        # Create a completed fixture job with 2 scenes, Image QA review, and motion QA receipt
        req = {
            "project": "Test Video QA",
            "idea": "Test idea narration content that is long enough to validate.",
            "content_style": "news",
            "duration_seconds": 60,
            "image_provider": "comfy",
            "text_provider": "chatgpt",
            "voice_id": "Thiện Minh",
        }
        job, _ = self.vs_store.create(req, "idem-mcp-test-1")
        self.job_id = job["id"]
        job_out = Path(job["output"])
        job_out.mkdir(parents=True, exist_ok=True)

        img0 = job_out / "images-0000.png"
        Image.new("RGB", (640, 360), (40, 60, 80)).save(img0)
        img0.with_suffix(".review.json").write_text(
            json.dumps(
                {
                    "qa_status": "fail",
                    "problems": ["Character looks at camera instead of monitor."],
                    "shows": "Man sitting at desk looking toward viewer.",
                    "observed_attention": [{"character_id": "char_001", "observed_target_id": "camera"}],
                }
            ),
            encoding="utf-8",
        )
        motion_dir = job_out / "motion"
        motion_dir.mkdir(exist_ok=True)
        clip0 = motion_dir / "scene-0000-abcdef123456.mp4"
        clip0.write_bytes(b"\x00\x00\x00\x18ftypmp42fakeclip")
        clip0.with_suffix(".sheet.jpg").write_bytes(b"\xff\xd8\xff\xe0fakesheet")
        clip0.with_suffix(".qa.json").write_text(
            json.dumps({"qa_approved": True, "severity": "minor", "problems": ["Subtle lean."]}),
            encoding="utf-8",
        )

        with self.vs_store.db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO checkpoints VALUES(?,?,?)",
                (
                    self.job_id,
                    "script",
                    json.dumps(
                        {
                            "title": "Test Video QA",
                            "scenes": [
                                {"scene_id": "s1", "narration": "Câu dẫn cảnh 1.", "visual_prompt": "Investigator at monitor."}
                            ],
                        }
                    ),
                ),
            )
            conn.execute(
                "INSERT OR REPLACE INTO checkpoints VALUES(?,?,?)",
                (
                    self.job_id,
                    "images",
                    json.dumps(
                        {
                            "scenes": [
                                {
                                    "scene_id": "s1",
                                    "path": str(img0),
                                    "duration": 5.2,
                                    "motion_clip": str(clip0),
                                }
                            ]
                        }
                    ),
                ),
            )
        self.mcp = assistant_readonly_mcp.ReadonlyVideoStudioMcp(self.vs_store, self.ast_store)

    def tearDown(self):
        self.tmp.cleanup()

    def test_only_readonly_tools_are_exposed_in_mvp1(self):
        resp = self.mcp.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        tools = resp["result"]["tools"]
        names = {t["name"] for t in tools}
        self.assertEqual(
            names,
            {"vs_list_jobs", "vs_get_job_detail", "vs_get_scene_qa", "vs_get_service_logs"},
        )
        for name in names:
            self.assertNotIn("write", name)
            self.assertNotIn("update", name)
            self.assertNotIn("delete", name)
            self.assertNotIn("exec", name)

    def test_vs_get_scene_qa_returns_verified_qa_and_registers_artifacts(self):
        data = self.mcp.get_scene_qa(job_id=self.job_id, scene_index=1)
        self.assertEqual(data["job_id"], self.job_id)
        self.assertEqual(data["scene_index"], 1)
        self.assertEqual(data["scene_id"], "s1")
        self.assertEqual(data["image_qa"]["qa_status"], "fail")
        self.assertIn("camera", str(data["image_qa"]["problems"]))
        self.assertTrue(data["artifacts"]["image_artifact_id"])
        self.assertTrue(data["artifacts"]["motion_clip_artifact_id"])
        self.assertTrue(data["artifacts"]["motion_sheet_artifact_id"])

        # Confirm registered artifact resolves cleanly
        resolved = self.ast_store.resolve_artifact(data["artifacts"]["image_artifact_id"])
        self.assertTrue(resolved["real_path"].endswith("images-0000.png"))

    def test_scoped_job_ticket_blocks_cross_job_access(self):
        with self.assertRaises(PermissionError):
            self.mcp.get_scene_qa(job_id=self.job_id, scene_index=1, scoped_job_id="another-job-id")

    def test_qa_versions_are_not_treated_as_current_without_matching_hashes(self):
        data = self.mcp.get_scene_qa(self.job_id,1)
        self.assertEqual(data['qa_bindings']['motion_input'],'unverified')
        self.assertEqual(data['qa_bindings']['image_qa'],'unverified')
        job = self.vs_store.get(self.job_id)
        image = Path(job['checkpoints']['images']['scenes'][0]['path'])
        image.with_suffix('.review.json').write_text(json.dumps({'sha256':'old-version','qa_status':'pass'}),encoding='utf8')
        data = self.mcp.get_scene_qa(self.job_id,1)
        self.assertEqual(data['qa_bindings']['image_qa'],'stale')

    def test_motion_input_binding_uses_the_recorded_source_image_hash(self):
        data = self.mcp.get_scene_qa(self.job_id,1)
        job = self.vs_store.get(self.job_id);clip = Path(job['checkpoints']['images']['scenes'][0]['motion_clip'])
        clip.with_suffix('.json').write_text(json.dumps({'image_sha256':data['image_version_sha256']}),encoding='utf8')
        self.assertEqual(self.mcp.get_scene_qa(self.job_id,1)['qa_bindings']['motion_input'],'current')
        clip.with_suffix('.json').write_text(json.dumps({'image_sha256':'older-image'}),encoding='utf8')
        self.assertEqual(self.mcp.get_scene_qa(self.job_id,1)['qa_bindings']['motion_input'],'stale')


if __name__ == "__main__":
    unittest.main()
