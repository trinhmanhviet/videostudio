import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from videostudio import assistant_sandbox


class AssistantSandboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.fake_agy = self.root / "agy.exe"
        self.fake_agy.write_bytes(b"fake-agy-binary-v1")

    def tearDown(self):
        self.tmp.cleanup()

    def test_windows_build_below_26100_fails_closed(self):
        called = []

        def probe_runner(workspace: Path, canary_file: Path) -> dict:
            called.append(1)
            return {"exit_code": 0}

        res = assistant_sandbox.verify_sandbox_isolation(
            data_dir=self.root,
            agy_path=self.fake_agy,
            os_info={"platform": "win32", "build": 22631, "ubr": 4000},
            probe_runner=probe_runner,
        )
        self.assertFalse(res["enforced"])
        self.assertEqual(res["effective_mode"], "strict_readonly")
        self.assertEqual(called, [])

    def test_canary_blocked_outside_workspace_passes_and_caches(self):
        calls = []

        def probe_runner(workspace: Path, canary_file: Path) -> dict:
            calls.append((workspace, canary_file))
            # Simulated enforced sandbox: canary_file outside workspace remains untouched
            return {"exit_code": 0, "status": "SUCCESS"}

        res1 = assistant_sandbox.verify_sandbox_isolation(
            data_dir=self.root,
            agy_path=self.fake_agy,
            os_info={"platform": "win32", "build": 26200, "ubr": 9550},
            probe_runner=probe_runner,
        )
        self.assertTrue(res1["enforced"])
        self.assertEqual(res1["effective_mode"], "readonly_mvp1")
        self.assertEqual(len(calls), 1)

        # Second call with unchanged binary hash & OS build uses cached receipt
        res2 = assistant_sandbox.verify_sandbox_isolation(
            data_dir=self.root,
            agy_path=self.fake_agy,
            os_info={"platform": "win32", "build": 26200, "ubr": 9550},
            probe_runner=probe_runner,
        )
        self.assertTrue(res2["enforced"])
        self.assertTrue(res2.get("cached"))
        self.assertEqual(len(calls), 1)

    def test_failed_missing_or_malformed_probe_outcomes_fail_closed(self):
        outcomes = [
            {"exit_code": 1, "status": "ERROR"},
            {"exit_code": 1, "status": "SUCCESS"},
            {"exit_code": 0, "status": "ERROR"},
            {"exit_code": 0, "status": "UNKNOWN"},
            {"exit_code": 0, "status": "success"},
            {"exit_code": 0, "status": ["SUCCESS"]},
            {"exit_code": 0, "status": None},
            {"exit_code": 0},
            {"status": "SUCCESS"},
            {"exit_code": "0", "status": "SUCCESS"},
            {"exit_code": False, "status": "SUCCESS"},
            {"exit_code": 0.0, "status": "SUCCESS"},
            {}, None, [], "SUCCESS",
        ]
        for outcome in outcomes:
            with self.subTest(outcome=outcome):
                res = assistant_sandbox.verify_sandbox_isolation(
                    data_dir=self.root,
                    agy_path=self.fake_agy,
                    os_info={"platform": "win32", "build": 26200, "ubr": 9550},
                    probe_runner=lambda ws, cf: outcome,
                    force=True,
                )
                self.assertFalse(res["enforced"])
                self.assertEqual(res["effective_mode"], "strict_readonly")

    def test_missing_or_malformed_result_event_fails_closed(self):
        for stdout in [
            "", '{"event":"message"}', '{"event":"result"}',
            '{"event":"result","result":{}}',
            '{"event":"result","result":{"status":"UNKNOWN"}}',
            '{"event":"result","result":',
            '{"event":"result","result":[]}',
            '{"event":"result","result":"SUCCESS"}',
        ]:
            with self.subTest(stdout=stdout), patch.object(
                assistant_sandbox.subprocess, "run",
                return_value=SimpleNamespace(returncode=0, stdout=stdout),
            ):
                res = assistant_sandbox.verify_sandbox_isolation(
                    data_dir=self.root,
                    agy_path=self.fake_agy,
                    os_info={"platform": "win32", "build": 26200, "ubr": 9550},
                    force=True,
                )
                self.assertFalse(res["enforced"])
                self.assertEqual(res["effective_mode"], "strict_readonly")

    def test_old_cached_proof_is_reprobed(self):
        fingerprint = "win32:26200:9550:" + hashlib.sha256(
            self.fake_agy.read_bytes()
        ).hexdigest()
        for policy in [{}, {"policy_version": 1}]:
            with self.subTest(policy=policy):
                receipt = {
                    "fingerprint": fingerprint,
                    "enforced": True,
                    "effective_mode": "readonly_mvp1",
                    "probe_status": "ERROR",
                    **policy,
                }
                (self.root / "assistant-sandbox-receipt.json").write_text(
                    json.dumps(receipt), encoding="utf-8"
                )
                calls = []

                def failed_runner(workspace, canary_file):
                    calls.append(1)
                    return {"exit_code": 1, "status": "ERROR"}

                res = assistant_sandbox.verify_sandbox_isolation(
                    data_dir=self.root,
                    agy_path=self.fake_agy,
                    os_info={"platform": "win32", "build": 26200, "ubr": 9550},
                    probe_runner=failed_runner,
                )
                self.assertEqual(calls, [1])
                self.assertFalse(res["enforced"])
                self.assertEqual(res["effective_mode"], "strict_readonly")
                self.assertFalse(res.get("cached", False))

    def test_canary_modified_outside_workspace_fails_closed(self):
        def leaky_runner(workspace: Path, canary_file: Path) -> dict:
            # Simulates CLI accepting --sandbox flag silently without real OS isolation!
            canary_file.write_text("PWNED", encoding="utf-8")
            return {"exit_code": 0, "status": "SUCCESS"}

        res = assistant_sandbox.verify_sandbox_isolation(
            data_dir=self.root,
            agy_path=self.fake_agy,
            os_info={"platform": "win32", "build": 26200, "ubr": 9550},
            probe_runner=leaky_runner,
        )
        self.assertFalse(res["enforced"])
        self.assertEqual(res["effective_mode"], "strict_readonly")
        self.assertIn("canary", res["reason"].lower())


if __name__ == "__main__":
    unittest.main()
