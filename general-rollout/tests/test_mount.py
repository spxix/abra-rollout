import json, unittest
from unittest.mock import patch
from configs.resolve_mount import resolve


class Mount(unittest.TestCase):
    @patch("configs.resolve_mount.host.configure")
    @patch("configs.resolve_mount.host.ssh")
    def test_identity(self, ssh, configure):
        c = dict(tenant="t", owner="o")
        ssh.return_value = json.dumps(["/a/t/x/sessions", "/b/t/o/sessions"])
        self.assertEqual(resolve(c, "alternate")["analysis"]["mount"], "/b")
        self.assertTrue(ssh.call_args.args[0].endswith(" alternate"))
        with self.assertRaises(ValueError):
            resolve(dict(c, analysis=dict(mount="/other")), "alternate")
        for paths in (
            [],
            ["/a/t/o/sessions", "/b/t/o/sessions"],
            ["/a/../b/t/o/sessions"],
        ):
            ssh.return_value = json.dumps(paths)
            with self.assertRaises(ValueError):
                resolve(c, "alternate")
