import tempfile
import unittest
from pathlib import Path

from videostudio import assistant_store


class AssistantStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.allowed_media = self.root / "videos"
        self.allowed_media.mkdir(parents=True, exist_ok=True)
        self.store = assistant_store.AssistantStore(
            self.root / "assistant.sqlite3",
            allowed_media_roots=[self.allowed_media],
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_conversation_and_idempotent_client_turn_id(self):
        conv = self.store.create_conversation(title="Kiểm tra Satoshi", model="gemini-4-carbon-high")
        t1, created1 = self.store.create_or_get_turn(
            conv["id"], client_turn_id="turn-uuid-1", prompt="Xem cảnh 21"
        )
        t2, created2 = self.store.create_or_get_turn(
            conv["id"], client_turn_id="turn-uuid-1", prompt="Xem cảnh 21"
        )
        self.assertTrue(created1)
        self.assertFalse(created2)
        self.assertEqual(t1["id"], t2["id"])

    def test_event_seq_resumption_and_sensitive_redaction(self):
        conv = self.store.create_conversation(title="Log test")
        turn, _ = self.store.create_or_get_turn(conv["id"], "c-1", "Check")
        e1 = self.store.append_event(
            conv["id"],
            turn["id"],
            "tool_call",
            {
                "tool": "vs_get_job_detail",
                "headers": "Authorization: Bearer super_secret_token_123456789",
                "cf": "Cf-Access-Jwt-Assertion: eyJhbGciOiJSUzI1NiJ9.eyJlbWFpbCI6ImEifQ.sig123",
                "secret": "refresh_token=1//0eexSecretRefreshTokenValue",
            },
        )
        e2 = self.store.append_event(conv["id"], turn["id"], "assistant_message", {"text": "Đã kiểm tra xong."})
        self.assertGreater(e2["seq"], e1["seq"])

        all_events = self.store.list_events(conv["id"], after_seq=0)
        self.assertEqual(len(all_events), 2)
        dumped = str(all_events[0]["payload"])
        self.assertNotIn("super_secret_token_123456789", dumped)
        self.assertNotIn("eyJhbGciOiJSUzI1NiJ9", dumped)
        self.assertNotIn("0eexSecretRefreshTokenValue", dumped)
        self.assertIn("[REDACTED]", dumped)

        resumed = self.store.list_events(conv["id"], after_seq=e1["seq"])
        self.assertEqual(len(resumed), 1)
        self.assertEqual(resumed[0]["seq"], e2["seq"])

    def test_recover_interrupted_turns_does_not_touch_completed_turns(self):
        conv = self.store.create_conversation(title="Power cut test")
        t_done, _ = self.store.create_or_get_turn(conv["id"], "c-done", "Done cmd")
        self.store.update_turn(t_done["id"], status="succeeded")

        t_run, _ = self.store.create_or_get_turn(conv["id"], "c-run", "Running cmd")
        self.store.update_turn(t_run["id"], status="running")

        recovered = self.store.recover_interrupted_turns()
        self.assertEqual(recovered, 1)
        self.assertEqual(self.store.get_turn(t_done["id"])["status"], "succeeded")
        self.assertEqual(self.store.get_turn(t_run["id"])["status"], "interrupted")

    def test_artifact_registration_blocks_outside_roots_and_sensitive_files(self):
        good_img = self.allowed_media / "scene-0021.png"
        good_img.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        art = self.store.register_artifact(
            real_path=good_img,
            kind="scene_image",
            mime="image/png",
            job_id="job-1",
            scene_index=21,
        )
        resolved = self.store.resolve_artifact(art["id"])
        self.assertEqual(resolved["real_path"], str(good_img.resolve()))

        # Outside allowed root -> PermissionError
        outside = self.root / "outside.png"
        outside.write_bytes(b"123")
        with self.assertRaises(PermissionError):
            self.store.register_artifact(real_path=outside, kind="scene_image", mime="image/png")

        # Sensitive filename inside allowed root -> PermissionError
        bad_db = self.allowed_media / "jobs.sqlite3"
        bad_db.write_bytes(b"sqlite")
        with self.assertRaises(PermissionError):
            self.store.register_artifact(real_path=bad_db, kind="text_preview", mime="application/octet-stream")


if __name__ == "__main__":
    unittest.main()
