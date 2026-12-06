"""店铺授权「粘贴式接入」回归：用户拿到授权码后直接粘，不再卡在申请资质那一步。

1. 只贴 access_token 就能接入，落盘权限 600，状态显示「粘贴接入」；
2. 只存 App Key/Secret 时不假装已连接，提示还差授权码；
3. 凭证与令牌写到本机独立文件，断开只删令牌、不留完整 token 回显；
4. 空提交明确报错，不生成半截凭据。
"""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from backend import oauth


class OAuthCredentialsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(oauth, "CRED_FILE", root / "shop-credentials.json"),
            mock.patch.object(oauth, "TOKEN_FILE", root / "oauth-token.json"),
            mock.patch.object(oauth, "STATE_FILE", root / "oauth-state.json"),
        ]
        for patch in self.patches:
            patch.start()
        for env in ("TTS_APP_KEY", "TTS_APP_SECRET"):
            os.environ.pop(env, None)

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        for env in ("TTS_APP_KEY", "TTS_APP_SECRET"):
            os.environ.pop(env, None)
        self.tmp.cleanup()

    def test_paste_token_connects(self):
        result = oauth.save_credentials("tiktok", "", "", "act." + "a" * 40, "7421")
        self.assertEqual(result["mode"], "pasted")
        status = oauth.status()
        self.assertTrue(status["connected"])
        self.assertEqual(status["mode"], "pasted")
        self.assertEqual(status["shop_id"], "7421")
        self.assertEqual(status["token_tail"], "aaaaaa")
        self.assertNotIn("a" * 40, str(status))  # 只回显尾号
        self.assertTrue(oauth.TOKEN_FILE.exists())
        self.assertEqual(oct(oauth.TOKEN_FILE.stat().st_mode)[-3:], "600")

    def test_key_only_is_not_connected(self):
        result = oauth.save_credentials("tiktok", "ak_7c1d", "sk_secret", "", "7421")
        self.assertEqual(result["mode"], "configured")
        self.assertFalse(oauth.status()["connected"])
        self.assertTrue(oauth.CRED_FILE.exists())
        self.assertEqual(os.environ["TTS_APP_KEY"], "ak_7c1d")

    def test_saved_key_survives_reload(self):
        oauth.save_credentials("tiktok", "ak_7c1d", "sk_secret", "", "")
        for env in ("TTS_APP_KEY", "TTS_APP_SECRET"):
            os.environ.pop(env, None)
        oauth.load_credentials()
        self.assertTrue(oauth.configured("tiktok"))

    def test_revoke_keeps_key_only(self):
        oauth.save_credentials("tiktok", "ak_7c1d", "sk_secret", "act." + "b" * 40, "")
        oauth.revoke()
        self.assertFalse(oauth.status()["connected"])
        self.assertFalse(oauth.TOKEN_FILE.exists())
        self.assertTrue(oauth.CRED_FILE.exists())

    def test_empty_submit_raises(self):
        with self.assertRaises(ValueError):
            oauth.save_credentials("tiktok", "", "", "", "")
        self.assertFalse(oauth.status()["connected"])


if __name__ == "__main__":
    unittest.main()
