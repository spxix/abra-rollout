import unittest
from backends.fc import api, resources


class Cleanup(unittest.TestCase):
    def setUp(self):
        self.m = dict(
            batch="b",
            state="ready",
            items={},
            originals={},
            before_tags={},
            before_templates={},
        )
        self.t = {}
        self.tags = {}
        for k in ("1", "2"):
            build = k * 8 + "-1111-1111-1111-111111111111"
            tag = api.fc_build_tag(build)
            self.m["originals"][k] = "original"
            self.m["items"][k] = dict(
                template_id=k,
                batch_id="b",
                source="original",
                ready=True,
                build_id=build,
                build_tag=tag,
                tag="t" + k,
                derived="d",
                build_digest="e",
                template_alias=k,
            )
            self.t[k] = dict(public=False, build_id=build, aliases=[k])
            self.tags.update({tag: "e", "t" + k: "d"})

    def plan(self, live=None, pending=False, graded=True):
        return resources.candidates(
            self.m, self.t, self.tags, live or {}, pending, graded
        )

    def test_batch(self):
        self.assertEqual(len(self.plan()), 6)
        for args in [dict(live={"s": "2"}), dict(pending=True), dict(graded=False)]:
            with self.assertRaises(ValueError):
                self.plan(**args)
        self.m["before_templates"]["2"] = {}
        with self.assertRaises(ValueError):
            self.plan()
        self.m["before_templates"].clear()
        self.t["2"]["public"] = True
        with self.assertRaises(ValueError):
            self.plan()

    def test_resume(self):
        self.t.pop("1")
        with self.assertRaises(ValueError):
            self.plan()
        self.m["deleting"] = ["1"]
        self.assertEqual(len(self.plan()), 5)
        self.tags["t2"] = "changed"
        with self.assertRaises(ValueError):
            self.plan()


class Publication(unittest.TestCase):
    def test_visibility_delay_and_bound(self):
        from unittest.mock import Mock, patch

        acr = Mock()
        digest = "sha256:" + "a" * 64
        with patch.object(resources.time, "sleep"):
            acr.tag.side_effect = [dict(digest=None), dict(digest=digest)]
            self.assertEqual(resources.published(acr, "repo", "tag"), digest)
            acr.tag.side_effect = None
            acr.tag.return_value = dict(digest=None)
            with self.assertRaises(TimeoutError):
                resources.published(acr, "repo", "tag")
            self.assertEqual(acr.tag.call_count, 8)


class Retirement(unittest.TestCase):
    def test_all_or_nothing_and_resume(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock, patch
        from backends.fc import retire

        fixture = Cleanup()
        fixture.setUp()
        m = fixture.m
        m.update(repo_id="rid", repo="r", started="t")
        fixture.tags.update(m["originals"])
        acr = Mock()
        acr.repository.return_value = "rid"
        deletes = []

        def fc(method, path):
            tid = path.split("/")[-1]
            if method == "GET":
                return dict(
                    templateID=tid,
                    public=False,
                    accountID="1961882798746698",
                    builds=[dict(buildID=fixture.t[tid]["build_id"])],
                    aliases=[tid],
                )
            deletes.append(tid)
            fixture.t.pop(tid)
            if tid == "1":
                raise TimeoutError()
            return 204

        def remove(action, repo_id, tag):
            deletes.append(tag)
            fixture.tags.pop(tag)
            return Mock(code="success")

        acr.call.side_effect = remove
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "templates.json"
            resources.save(path, m)
            with (
                patch.multiple(
                    api,
                    ACR=lambda: acr,
                    inventory=lambda: fixture.t,
                    live_sandboxes=lambda: {},
                    tags=lambda a, r: fixture.tags,
                    fc=fc,
                ),
            ):
                with (
                    patch.object(api, "PROTECTED", {"2"}),
                    self.assertRaises(ValueError),
                ):
                    retire.retire_verified(root, {path: retire.read(path)})
                with (
                    patch.object(api, "live_sandboxes", return_value={"s": "2"}),
                    self.assertRaises(ValueError),
                ):
                    retire.retire_verified(root, {path: retire.read(path)})
                fixture.t["2"]["public"] = True
                with self.assertRaises(ValueError):
                    retire.retire_verified(root, {path: retire.read(path)})
                self.assertEqual(deletes, [])
                fixture.t["2"]["public"] = False
                with self.assertRaises(TimeoutError):
                    retire.retire_verified(root, {path: retire.read(path)})
                retire.retire_verified(root, {path: retire.read(path)})
                self.assertEqual(len(set(deletes)), 6)
                self.assertEqual(len(deletes), 6)
                self.assertEqual(retire.read(path)["state"], "retired")
