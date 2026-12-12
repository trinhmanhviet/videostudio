import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from videostudio import assistant_api, assistant_auth, assistant_daemon, assistant_store
from videostudio.core import Store


class AssistantApiTests(unittest.TestCase):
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
        self.priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.pub = self.priv.public_key()
        self.aud = "7db4c88e3c8d59a0188b8182965ab114b9e6f5d22b5543b8d9875610878884dc"
        self.team = "aimultigen.cloudflareaccess.com"
        self.owner_email = "rak.leather.1990@gmail.com"
        self.auth = assistant_auth.AssistantAuth(
            data_dir=self.root,
            cf_team_domain=self.team,
            cf_access_aud=self.aud,
            owner_emails={self.owner_email},
            public_key_resolver=lambda kid: self.pub if kid == "kid-1" else None,
        )
        self.fake_agy = self.root / "agy.exe"
        self.fake_agy.write_bytes(b"fake-agy")

        daemon_app = assistant_daemon.create_daemon_app(
            data_dir=self.root,
            vs_store=self.vs_store,
            ast_store=self.ast_store,
            auth=self.auth,
            agy_path=self.fake_agy,
            sandbox_probe_runner=lambda ws, cf: {"exit_code": 0, "status": "SUCCESS"},
            stream_runner=lambda cmd, cwd, env, cancel_ev: (
                0,
                iter(
                    [
                        json.dumps({"event": "init", "conversation_id": "ext-1", "init": {}}),
                        json.dumps(
                            {
                                "event": "step_update",
                                "step_update": {"step_index": 1, "state": "DONE", "step_type": "agent_response", "text_delta": "Đã phân tích xong."},
                            }
                        ),
                        json.dumps(
                            {
                                "event": "result",
                                "result": {"conversation_id": "ext-1", "status": "SUCCESS", "response": "Đã phân tích xong."},
                            }
                        ),
                    ]
                ),
            ),
        )
        self.daemon_client = TestClient(daemon_app)

        self.web_app = FastAPI()
        assistant_api.register_assistant_routes(
            self.web_app,
            vs_store=self.vs_store,
            data_dir=self.root,
            auth=self.auth,
            ast_store=self.ast_store,
            daemon_transport=self.daemon_client,
        )
        self.client = TestClient(self.web_app, base_url="http://127.0.0.1:8877")

    def tearDown(self):
        self.tmp.cleanup()

    def test_unauthenticated_local_request_returns_401(self):
        r = self.client.get("/api/assistant/conversations")
        self.assertEqual(r.status_code, 401)

    def test_local_owner_login_csrf_and_conversation_flow(self):
        owner_key = self.auth.read_owner_key()
        bad = self.client.post("/api/assistant/auth/local", json={"owner_key": "wrong"})
        self.assertEqual(bad.status_code, 403)

        login = self.client.post("/api/assistant/auth/local", json={"owner_key": owner_key})
        self.assertEqual(login.status_code, 200)
        csrf = login.json()["csrf_token"]
        self.assertTrue(csrf)

        # Missing CSRF on POST -> 403
        no_csrf = self.client.post("/api/assistant/conversations", json={"title": "Test 1"})
        self.assertEqual(no_csrf.status_code, 403)

        # With CSRF -> 201
        created = self.client.post(
            "/api/assistant/conversations",
            json={"title": "Phiên kiểm tra"},
            headers={"X-Assistant-CSRF": csrf, "Origin": "http://127.0.0.1:8877"},
        )
        self.assertEqual(created.status_code, 201)
        conv_id = created.json()["conversation"]["id"]

        # Send idempotent message
        msg = self.client.post(
            f"/api/assistant/conversations/{conv_id}/messages",
            json={"client_turn_id": "turn-1", "prompt": "Kiểm tra cảnh 21"},
            headers={"X-Assistant-CSRF": csrf, "Origin": "http://127.0.0.1:8877"},
        )
        self.assertEqual(msg.status_code, 200)

    def test_cloudflare_access_jwt_authenticates_and_returns_session_info(self):
        now = int(time.time())
        tok = jwt.encode(
            {
                "aud": [self.aud],
                "email": self.owner_email,
                "iss": f"https://{self.team}",
                "iat": now - 5,
                "nbf": now - 5,
                "exp": now + 300,
            },
            self.priv,
            algorithm="RS256",
            headers={"kid": "kid-1"},
        )
        r = self.client.get(
            "/api/assistant/session",
            headers={"Host": "videostudio.multigen.store", "Cf-Access-Jwt-Assertion": tok},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["actor"], self.owner_email)
        self.assertTrue(r.json()["csrf_token"])

    def test_media_artifact_adaptive_thumb_and_206_range_streaming(self):
        owner_key = self.auth.read_owner_key()
        self.client.post("/api/assistant/auth/local", json={"owner_key": owner_key})

        # 3 MB noisy PNG -> <=250 KB thumb
        noisy = Image.frombytes("RGB", (1920, 1080), os.urandom(1920 * 1080 * 3))
        img_p = self.outputs / "big.png"
        noisy.save(img_p, format="PNG")
        art_img = self.ast_store.register_artifact(real_path=img_p, kind="scene_image", mime="image/png")

        r_thumb = self.client.get(f"/api/assistant/media/{art_img['id']}?variant=thumb")
        self.assertEqual(r_thumb.status_code, 200)
        self.assertEqual(r_thumb.headers["content-type"], "image/jpeg")
        self.assertLessEqual(len(r_thumb.content), 256_000)

        # MP4 Range -> 206 Partial Content
        mp4_p = self.outputs / "clip.mp4"
        raw_mp4 = bytes(range(256)) * 200  # 51,200 bytes
        mp4_p.write_bytes(raw_mp4)
        art_vid = self.ast_store.register_artifact(real_path=mp4_p, kind="motion_clip", mime="video/mp4")

        r_range = self.client.get(
            f"/api/assistant/media/{art_vid['id']}?variant=raw",
            headers={"Range": "bytes=100-611"},
        )
        self.assertEqual(r_range.status_code, 206)
        self.assertEqual(r_range.headers["content-range"], f"bytes 100-611/{len(raw_mp4)}")
        self.assertEqual(r_range.content, raw_mp4[100:612])


if __name__ == "__main__":
    unittest.main()
