import unittest

from backend import server


class FeishuOpenTest(unittest.TestCase):
    def test_detects_at_most_one_per_brand(self):
        apps = server.installed_feishu_apps()
        self.assertIsInstance(apps, list)
        self.assertEqual(len(apps), len(set(apps)))
        self.assertTrue(set(apps) <= set(server.FEISHU_APPS))

    def test_default_app_is_first_installed(self):
        apps = server.installed_feishu_apps()
        self.assertEqual(server.open_feishu_app(), apps[0] if apps else None)

    def test_env_can_force_web(self):
        import os
        old = os.environ.get(server.FEISHU_APP_ENV)
        os.environ[server.FEISHU_APP_ENV] = "web"
        try:
            self.assertIsNone(server.open_feishu_app())
        finally:
            if old is None:
                os.environ.pop(server.FEISHU_APP_ENV, None)
            else:
                os.environ[server.FEISHU_APP_ENV] = old


if __name__ == "__main__":
    unittest.main()
