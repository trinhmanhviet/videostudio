import io
import json
import socket
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from test_scene_editor import ready_job
from videostudio import (
    assistant_api,
    assistant_auth,
    assistant_daemon,
    assistant_production,
    assistant_store,
    assistant_uploads,
    image_pool,
)
from videostudio.content_factory import ContentFactory
from videostudio.scene_editor import SceneEditor
from videostudio.scene_images import SceneImageJobs
from videostudio.scene_motion import SceneMotionJobs


def _png_bytes(width=640, height=360, color="navy") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


class AssistantUploadsAndRefsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store, self.job = ready_job(self.root)
        self.editor = SceneEditor(self.store)
        self.images = SceneImageJobs(self.store, self.editor)
        self.motion = SceneMotionJobs(self.store, self.editor)
        self.factory = ContentFactory(self.store, lambda *a: None)
        self.pool_root = self.root / "pools"
        self.ast = assistant_store.AssistantStore(self.root / "assistant.sqlite3", allowed_media_roots=[self.root])
        self.auth = assistant_auth.AssistantAuth(self.root)
        self.service = assistant_production.ProductionService(
            self.store,
            self.ast,
            self.auth,
            self.editor,
            self.images,
            self.motion,
            self.factory,
            sandbox_check=lambda: True,
            pool_root=self.pool_root,
        )

    def _issue_prod_token(self, scoped_job_id=None):
        conv = self.ast.create_conversation(mode="production", scoped_job_id=scoped_job_id)
        turn, _ = self.ast.create_or_get_turn(conv["id"], "turn-img-1", "Đính kèm ảnh")
        self.ast.update_turn(turn["id"], status="running")
        token = assistant_production.issue_capability(self.auth, conv, turn, scoped_job_id)
        return conv, turn, token

    def test_ssrf_blocks_private_and_loopback_urls_and_redirects(self):
        for bad_url in (
            "http://example.com/a.png",
            "https://localhost/a.png",
            "https://127.0.0.1/a.png",
            "https://192.168.1.5/a.png",
            "https://user:pass@example.com/a.png",
        ):
            with self.assertRaises((ValueError, PermissionError)):
                assistant_uploads.fetch_public_reference_image(self.ast, self.root, bad_url)

        # DNS resolves to private IP -> rejected
        def priv_dns(host, port, type=0):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", port))]

        with self.assertRaises(PermissionError):
            assistant_uploads.fetch_public_reference_image(
                self.ast, self.root, "https://public.example/image.png", resolver=priv_dns
            )

        # Redirect hop pointing to loopback -> rejected
        def mixed_dns(host, port, type=0):
            ip = "127.0.0.1" if host == "internal.example" else "93.184.216.34"
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

        transport = httpx.MockTransport(
            lambda req: httpx.Response(302, headers={"Location": "https://internal.example/secret.png"})
        )
        with httpx.Client(transport=transport, follow_redirects=False) as client:
            with self.assertRaises(PermissionError):
                assistant_uploads.fetch_public_reference_image(
                    self.ast,
                    self.root,
                    "https://public.example/pic.png",
                    resolver=mixed_dns,
                    http_client=client,
                )

    def test_fetch_public_reference_image_accepts_valid_public_png(self):
        png = _png_bytes(800, 450, "teal")
        pub_dns = lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        transport = httpx.MockTransport(lambda req: httpx.Response(200, headers={"Content-Type": "image/png"}, content=png))
        with httpx.Client(transport=transport, follow_redirects=False) as client:
            saved = assistant_uploads.fetch_public_reference_image(
                self.ast,
                self.root,
                "https://upload.wikimedia.org/baltic.png",
                description="Ảnh sonar Baltic 2011",
                resolver=pub_dns,
                http_client=client,
            )
        self.assertEqual(saved["width"], 800)
        self.assertEqual(saved["height"], 450)
        self.assertTrue(saved["artifact_id"])
        self.assertIn("artifact://", saved["markdown"])

    def test_submit_factory_item_with_attached_direct_and_pool_images(self):
        saved1 = assistant_uploads.save_uploaded_image(self.ast, self.root, _png_bytes(640, 360, "darkblue"), "Ảnh sonar Baltic 2011")
        saved2 = assistant_uploads.save_uploaded_image(self.ast, self.root, _png_bytes(640, 360, "gray"), "Tàu khảo sát Ocean X")
        saved3 = assistant_uploads.save_uploaded_image(self.ast, self.root, _png_bytes(640, 360, "brown"), "Mẫu đá Đại học Stockholm")

        _, _, token = self._issue_prod_token(scoped_job_id=None)

        # Hybrid comfy + attached_images -> populates reference_pool
        res = self.service.execute(
            token,
            "vs_submit_factory_item",
            {
                "project": "Dị Vật Biển Baltic",
                "content": "Tháng 6 năm 2011, máy sonar ghi lại vật thể hình đĩa dưới đáy biển Baltic.",
                "voice_id": "fixture",
                "style": "case",
                "image_provider": "comfy",
                "motion_mode": "h3",
                "duration_seconds": 90,
                "attached_images": [
                    {"artifact_id": saved1["artifact_id"], "description": "Ảnh sonar Baltic 2011", "usage": "direct"}
                ],
            },
        )
        self.assertEqual(res["status"], "queued")
        self.assertEqual(res["attached_images_count"], 1)
        self.assertTrue(res.get("reference_pool"))
        loaded = image_pool.load_pool(res["reference_pool"], root=self.pool_root)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["usage"], "direct")

        # image_provider='pool' with < 3 images rejected
        with self.assertRaises(ValueError):
            self.service.execute(
                token,
                "vs_submit_factory_item",
                {
                    "project": "Too few pool",
                    "content": "Nội dung thử nghiệm đủ dài.",
                    "voice_id": "fixture",
                    "image_provider": "pool",
                    "attached_images": [{"artifact_id": saved1["artifact_id"], "description": "Ảnh 1"}],
                },
            )

        # image_provider='pool' with 3 images -> populates image_pool
        res_pool = self.service.execute(
            token,
            "vs_submit_factory_item",
            {
                "project": "Full pool video",
                "content": "Nội dung video dùng 3 ảnh thật.",
                "voice_id": "fixture",
                "image_provider": "pool",
                "attached_images": [
                    {"artifact_id": saved1["artifact_id"], "description": "Ảnh 1"},
                    {"artifact_id": saved2["artifact_id"], "description": "Ảnh 2"},
                    {"artifact_id": saved3["artifact_id"], "description": "Ảnh 3"},
                ],
            },
        )
        self.assertEqual(res_pool["attached_images_count"], 3)
        self.assertTrue(res_pool.get("image_pool"))

    def test_replace_scene_image_with_uploaded_documentary_photo(self):
        saved = assistant_uploads.save_uploaded_image(self.ast, self.root, _png_bytes(1024, 576, "crimson"), "Ảnh sonar gốc")
        view = self.editor.view(self.job["id"])
        row = view["scenes"][0]
        orig_bytes = Path(row["original_path"]).read_bytes()
        _, _, token = self._issue_prod_token(scoped_job_id=self.job["id"])

        out = self.service.execute(
            token,
            "vs_replace_scene_image",
            {
                "job_id": self.job["id"],
                "scene_id": row["scene_id"],
                "editor_version": view["version"],
                "expected_image_sha256": row["image_sha256"],
                "image_artifact_id": saved["artifact_id"],
                "fit": "contain",
            },
        )
        self.assertEqual(out["status"], "applied")
        self.assertGreater(out["editor_version"], view["version"])
        self.assertNotEqual(out["image_sha256"], row["image_sha256"])
        self.assertEqual(Path(row["original_path"]).read_bytes(), orig_bytes)

    def test_upload_endpoint_auth_csrf_and_thumbnail_serving(self):
        agy = self.root / "agy.exe"
        agy.write_bytes(b"fake")
        daemon_app = assistant_daemon.create_daemon_app(
            self.root,
            vs_store=self.store,
            ast_store=self.ast,
            auth=self.auth,
            agy_path=agy,
            sandbox_probe_runner=lambda *a: {"exit_code": 0, "status": "SUCCESS"},
        )
        web = FastAPI()
        assistant_api.register_assistant_routes(
            web,
            self.store,
            data_dir=self.root,
            auth=self.auth,
            ast_store=self.ast,
            daemon_transport=TestClient(daemon_app),
        )
        client = TestClient(web, base_url="http://127.0.0.1:8877")
        raw = _png_bytes(640, 360, "forestgreen")

        # Unauthenticated -> 401
        self.assertEqual(client.post("/api/assistant/uploads", content=raw).status_code, 401)

        login = client.post("/api/assistant/auth/local", json={"owner_key": self.auth.read_owner_key()})
        csrf = login.json()["csrf_token"]

        # Missing CSRF -> 403
        self.assertEqual(client.post("/api/assistant/uploads", content=raw).status_code, 403)

        # Authenticated + CSRF + Vietnamese encoded filename -> 201
        r = client.post(
            "/api/assistant/uploads",
            content=raw,
            headers={
                "Content-Type": "image/png",
                "X-Assistant-CSRF": csrf,
                "Origin": "http://127.0.0.1:8877",
                "X-Assistant-Filename": quote("ảnh-sonar-baltic.png"),
            },
        )
        self.assertEqual(r.status_code, 201, r.text)
        data = r.json()
        self.assertEqual(data["label"], "ảnh-sonar-baltic.png")
        r_thumb = client.get(f"/api/assistant/media/{data['artifact_id']}?variant=thumb")
        self.assertEqual(r_thumb.status_code, 200)
        self.assertLessEqual(len(r_thumb.content), 256_000)

    def test_match_references_selects_matching_scenes_only(self):
        scenes = [
            {"narration": "Giới thiệu bí ẩn dưới đại dương lạnh giá.", "visual_prompt": "Dark ocean waves"},
            {"narration": "Máy sonar Ocean X ghi lại khối tròn 60m ở biển Baltic.", "visual_prompt": "Baltic sonar scan"},
            {"narration": "Các nhà khoa học bàn luận trong phòng thí nghiệm.", "visual_prompt": "Lab table"},
        ]
        pics = [{"mo_ta": "Ảnh sonar Ocean X khối tròn 60m biển Baltic", "usage": "direct"}]
        chosen, by = image_pool.match_references(scenes, pics, ask=None)
        self.assertEqual(by, "keyword_fallback")
        self.assertEqual(chosen, [None, 0, None])


if __name__ == "__main__":
    unittest.main()
