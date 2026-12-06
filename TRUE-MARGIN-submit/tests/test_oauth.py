"""授权码接入的自检：状态一次性、令牌不外泄、URL 参数正确。"""
import json
import os
import tempfile
import unittest
from pathlib import Path

from backend import oauth


class OAuthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self._old = (oauth.STATE_FILE, oauth.TOKEN_FILE)
        oauth.STATE_FILE = root / "state.json"
        oauth.TOKEN_FILE = root / "token.json"
        for key in ("TTS_APP_KEY", "TTS_APP_SECRET", "DOUYIN_APP_KEY", "DOUYIN_APP_SECRET"):
            os.environ.pop(key, None)

    def tearDown(self):
        oauth.STATE_FILE, oauth.TOKEN_FILE = self._old
        self.tmp.cleanup()

    def test_state_is_single_use(self):
        state = oauth.new_state("tiktok")
        self.assertEqual(oauth.consume_state(state), "tiktok")
        self.assertIsNone(oauth.consume_state(state), "同一个 state 不能复用")

    def test_unknown_state_is_rejected(self):
        self.assertIsNone(oauth.consume_state("翻墙造一个"))

    def test_token_is_saved_with_owner_only_mode_and_tail_only(self):
        oauth.save_token(oauth.mock_token("tiktok"), "mock")
        self.assertEqual(oct(oauth.TOKEN_FILE.stat().st_mode)[-3:], "600")
        report = oauth.status()
        self.assertTrue(report["connected"])
        self.assertEqual(report["mode"], "mock")
        self.assertEqual(len(report["token_tail"]), 6)
        self.assertNotIn("access_token", report, "状态接口不能回传完整令牌")
        self.assertNotIn(oauth.load_token()["access_token"], json.dumps(report, ensure_ascii=False))

    def test_revoke_clears_connection(self):
        oauth.save_token(oauth.mock_token("douyin"), "mock")
        oauth.revoke()
        self.assertFalse(oauth.status()["connected"])

    def test_authorize_url_carries_redirect_and_state(self):
        os.environ.update(TTS_APP_KEY="k", TTS_APP_SECRET="s")
        url = oauth.authorize_url("tiktok", "http://127.0.0.1:8800/oauth/callback", "ST")
        self.assertTrue(url.startswith("https://auth.tiktok-shops.com/oauth/authorize?"))
        self.assertIn("app_key=k", url)
        self.assertIn("state=ST", url)
        self.assertIn("redirect_uri=http%3A%2F%2F127.0.0.1%3A8800%2Foauth%2Fcallback", url)

    def test_missing_credentials_means_mock(self):
        self.assertFalse(oauth.configured("tiktok"))
        os.environ.update(TTS_APP_KEY="k", TTS_APP_SECRET="s")
        self.assertTrue(oauth.configured("tiktok"))


if __name__ == "__main__":
    unittest.main()
