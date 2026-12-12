import tempfile
import json
import os
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from videostudio import assistant_auth


def _make_rsa_pair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    return private_key, public_key


def _fake_request(headers=None, cookies=None, method="GET", host="127.0.0.1:8877", client_ip="127.0.0.1"):
    hdrs = {"host": host}
    if headers:
        hdrs.update({k.lower(): v for k, v in headers.items()})
    return SimpleNamespace(
        method=method,
        headers=hdrs,
        cookies=cookies or {},
        client=SimpleNamespace(host=client_ip),
    )


class AssistantAuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.priv, self.pub = _make_rsa_pair()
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

    def tearDown(self):
        self.tmp.cleanup()

    def _mint_cf_jwt(self, aud=None, email=None, iss=None, exp_offset=300, kid="kid-1", key=None):
        now = int(time.time())
        payload = {
            "aud": aud if aud is not None else [self.aud],
            "email": email if email is not None else self.owner_email,
            "iss": iss if iss is not None else f"https://{self.team}",
            "iat": now - 5,
            "nbf": now - 5,
            "exp": now + exp_offset,
            "sub": "user-123",
        }
        return jwt.encode(payload, key or self.priv, algorithm="RS256", headers={"kid": kid})

    def test_unauthenticated_loopback_request_is_rejected(self):
        req = _fake_request(method="GET", host="127.0.0.1:8877", client_ip="127.0.0.1")
        with self.assertRaises(assistant_auth.AuthError) as ctx:
            self.auth.authenticate(req, require_csrf=False)
        self.assertEqual(ctx.exception.status_code, 401)

    def test_machine_owner_list_accepts_the_verified_account_and_rejects_others(self):
        (self.root / 'assistant-owner-emails.json').write_text(json.dumps(['verified-owner@example.com']), encoding='utf8')
        with patch.dict(os.environ):
            os.environ.pop('VS_OWNER_EMAILS', None)
            auth = assistant_auth.AssistantAuth(self.root, public_key_resolver=lambda kid:self.pub)
        token = self._mint_cf_jwt(email='verified-owner@example.com')
        self.assertEqual(auth.authenticate(_fake_request(headers={'cf-access-jwt-assertion':token})).actor, 'verified-owner@example.com')
        with self.assertRaises(assistant_auth.AuthError):
            auth.authenticate(_fake_request(headers={'cf-access-jwt-assertion':self._mint_cf_jwt(email='other@example.com')}))

    def test_owner_environment_takes_precedence_over_machine_file(self):
        (self.root / 'assistant-owner-emails.json').write_text(json.dumps(['file-owner@example.com']), encoding='utf8')
        with patch.dict(os.environ, {'VS_OWNER_EMAILS':'env-owner@example.com'}):
            auth = assistant_auth.AssistantAuth(self.root)
        self.assertEqual(auth.owner_emails, {'env-owner@example.com'})

    def test_invalid_explicit_owner_configuration_fails_closed(self):
        (self.root / 'assistant-owner-emails.json').write_text('[]', encoding='utf8')
        with patch.dict(os.environ):
            os.environ.pop('VS_OWNER_EMAILS', None)
            with self.assertRaises(assistant_auth.AuthError) as ctx:
                assistant_auth.AssistantAuth(self.root)
        self.assertEqual(ctx.exception.status_code, 503)

    def test_valid_cloudflare_access_jwt_with_array_aud_passes(self):
        token = self._mint_cf_jwt(aud=[self.aud, "other-aud"])
        req = _fake_request(
            method="GET",
            host="videostudio.multigen.store",
            headers={"cf-access-jwt-assertion": token, "cf-ray": "abc"},
        )
        identity = self.auth.authenticate(req, require_csrf=False)
        self.assertEqual(identity.actor, self.owner_email)
        self.assertEqual(identity.source, "cloudflare_access")

    def test_invalid_signature_or_wrong_aud_or_wrong_email_or_expired_fails(self):
        other_priv, _ = _make_rsa_pair()
        bad_cases = [
            self._mint_cf_jwt(aud=["wrong-aud"]),
            self._mint_cf_jwt(email="intruder@gmail.com"),
            self._mint_cf_jwt(iss="https://evil.cloudflareaccess.com"),
            self._mint_cf_jwt(exp_offset=-120),
            self._mint_cf_jwt(key=other_priv),
        ]
        for bad in bad_cases:
            req = _fake_request(
                method="GET",
                host="videostudio.multigen.store",
                headers={"cf-access-jwt-assertion": bad},
            )
            with self.assertRaises(assistant_auth.AuthError) as ctx:
                self.auth.authenticate(req, require_csrf=False)
            self.assertIn(ctx.exception.status_code, (401, 403))

    def test_local_owner_key_login_and_csrf_enforcement(self):
        owner_key = self.auth.read_owner_key()
        self.assertTrue(len(owner_key) >= 32)
        with self.assertRaises(assistant_auth.AuthError):
            self.auth.exchange_owner_key("wrong-key")

        cookie_val, csrf_tok = self.auth.exchange_owner_key(owner_key)
        # GET with valid local session cookie passes
        get_req = _fake_request(method="GET", cookies={assistant_auth.SESSION_COOKIE: cookie_val})
        ident = self.auth.authenticate(get_req, require_csrf=False)
        self.assertEqual(ident.source, "local_session")

        # POST without CSRF header fails 403
        post_no_csrf = _fake_request(
            method="POST",
            cookies={assistant_auth.SESSION_COOKIE: cookie_val},
            headers={"origin": "http://127.0.0.1:8877"},
        )
        with self.assertRaises(assistant_auth.AuthError) as ctx:
            self.auth.authenticate(post_no_csrf, require_csrf=True)
        self.assertEqual(ctx.exception.status_code, 403)

        # POST with cross-origin Origin fails 403 even with CSRF token
        post_bad_origin = _fake_request(
            method="POST",
            cookies={assistant_auth.SESSION_COOKIE: cookie_val},
            headers={"origin": "https://evil.example", "x-assistant-csrf": csrf_tok},
        )
        with self.assertRaises(assistant_auth.AuthError) as ctx:
            self.auth.authenticate(post_bad_origin, require_csrf=True)
        self.assertEqual(ctx.exception.status_code, 403)

        # POST with matching Origin and X-Assistant-CSRF passes
        post_ok = _fake_request(
            method="POST",
            cookies={assistant_auth.SESSION_COOKIE: cookie_val},
            headers={"origin": "http://127.0.0.1:8877", "x-assistant-csrf": csrf_tok},
        )
        ident2 = self.auth.authenticate(post_ok, require_csrf=True)
        self.assertEqual(ident2.actor, "local-owner")

    def test_ipc_secret_generation_and_verification(self):
        secret = self.auth.ensure_ipc_secret()
        self.assertEqual(len(secret), 64)
        self.auth.verify_ipc_headers({"x-assistant-ipc-token": secret})
        with self.assertRaises(assistant_auth.AuthError) as ctx:
            self.auth.verify_ipc_headers({"x-assistant-ipc-token": "wrong"})
        self.assertEqual(ctx.exception.status_code, 401)
        with self.assertRaises(assistant_auth.AuthError):
            self.auth.verify_ipc_headers({})


if __name__ == "__main__":
    unittest.main()
