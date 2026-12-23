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
    def test_throttled_page(self):
        from unittest.mock import Mock, patch, call

        acr = object.__new__(api.ACR)
        acr.client = Mock()
        throttle = type("ThrottlingException", (Exception,), {})
        acr.client.list_repo_tag.side_effect = [
            throttle(), throttle(), Mock(body="ok")
        ]
        with patch.object(api.time, "sleep") as sleep:
            self.assertEqual(acr.call("list_repo_tag", page_no=2), "ok")
            self.assertEqual(sleep.call_args_list, [call(8), call(16)])
            requests = acr.client.list_repo_tag.call_args_list
            self.assertTrue(all(c.args[0] is requests[0].args[0] for c in requests))
            self.assertEqual(requests[0].args[0].page_no, 2)
            acr.client.list_repo_tag.side_effect = throttle()
            with self.assertRaises(RuntimeError):
                acr.call("list_repo_tag")
            self.assertEqual(acr.client.list_repo_tag.call_count, 6)
            acr.client.delete_repo_tag.side_effect = throttle()
            with self.assertRaises(RuntimeError):
                acr.call("delete_repo_tag")
            acr.client.delete_repo_tag.assert_called_once()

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


class Mirror(unittest.TestCase):
    def test_incremental(self):
        import tempfile, zipfile, json
        from unittest.mock import patch, Mock
        from pathlib import Path
        from contextlib import ExitStack, redirect_stdout
        from types import SimpleNamespace
        from io import StringIO
        from core import assets
        from core.files import encoded, sha, read, freeze
        from backends import mirror
        from benchmarks import tmax

        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            fake = [
                dict(id=str(i), folder=str(i) + "/", image="example/fixture:v" + str(i))
                for i in (1, 2)
            ]
            path = root / "TMaxxx/tmax-13k-v1.1-harbor/tasks.zip"
            path.parent.mkdir(parents=True)
            with zipfile.ZipFile(path, "w") as z:
                for row in fake:
                    z.writestr(
                        row["folder"] + "environment/Dockerfile",
                        "FROM --platform=linux/amd64 "
                        + row["image"]
                        + "\nUSER root\nRUN mkdir -p /workspace /output /logs/verifier /root && ([ -d /app ] || ln -sf /workspace /app)\nWORKDIR /app\n",
                    )
            lock = dict(pool_index={}, archive_sha256=sha(path.read_bytes()))
            adapter = assets.adapter
            stack.enter_context(patch.object(tmax, "RAW", root))
            stack.enter_context(
                patch.object(assets, "records", lambda *args: map(encoded, fake))
            )
            stack.enter_context(
                patch.object(
                    assets,
                    "adapter",
                    lambda name, b: (adapter(name, b)[0], lock, "dind"),
                )
            )
            jobs = [
                j
                for name in assets.REPOS
                for j in assets.jobs_for(name, ["1", "2"], "a" * 64)
            ]
            h1 = "1" * 64
            wrapped = "sha256:" + "b" * 64
            existing = "sha-" + h1[:24]
            tags = {n: {existing: "sha256:" + h1} for n in assets.REPOS.values()}
            tags["tmax-v11"]["task-" + sha(b"1")[:24] + "-" + h1[:12]] = wrapped
            acr = Mock()
            acr.repository.side_effect = lambda repo: repo.split("/")[-1]
            acr.tag.side_effect = lambda rid, tag: dict(
                digest=tags[rid].get(tag),
                code="success" if tag in tags[rid] else "IMAGE_NOT_EXIST",
            )
            acr.call.side_effect = lambda action, **args: SimpleNamespace(
                code="success", repo_id=args["repo_name"]
            )
            acr.token.return_value = ("mock", "mock")
            publications = []
            # Every repository has v1. Only TMax also needs a wrapper for v2.
            expected = [(repo, "sha-" + "2" * 24) for repo in tags]
            expected.append(("tmax-v11", "task-" + sha(b"2")[:24] + "-" + "2" * 12))

            def transfer(path, dst, token, reuse):
                n, tag = dst.split("/")[-1].split(":")
                publications.append((n, tag))
                tags[n][tag] = "sha256:" + "2" * 64
                return dict(digest=tags[n][tag], removed=True)

            def wrap(cmd, payload, timeout):
                data = json.loads(payload)
                n, tag = data["dst"].split("/")[-1].split(":")
                if not data["check_only"]:
                    publications.append((n, tag))
                    tags[n][tag] = "sha256:" + "c" * 64
                return encoded(dict(layer="f" * 64, removed=True))

            for attr, value in {
                "ACR": lambda: acr,
                "tags": lambda acr, rid: tags[rid].copy(),
                "inventory": lambda: {},
                "live_sandboxes": lambda: {},
                "registry": lambda a, n, d: dict(
                    last="sha256:" + "f" * 64,
                    layers=["layer"] + ([1] if d[7] in ("b", "c") else []),
                    config=dict(User="root", WorkingDir="/app"),
                ),
            }.items():
                stack.enter_context(patch.object(api, attr, value))
            for attr, value in {
                "CACHE": root / "cache",
                "stage": lambda *args: None,
                "transfer": transfer,
                "docker_probe": lambda ref: dict(
                    platform="linux/amd64", manifest=dict(sha256=ref[-1] * 64)
                ),
            }.items():
                stack.enter_context(patch.object(mirror, attr, value))
            stack.enter_context(patch.object(mirror.host, "ssh", wrap))
            for iteration in range(2):
                d = root / str(iteration)
                freeze(
                    d / "before.json",
                    dict(**mirror.snapshot(tags), jobs_sha256=sha(encoded(jobs))),
                )
                with redirect_stdout(StringIO()):
                    for _ in range(2):
                        mirror.synchronize(d, jobs, assets.REPOS, 2)
                        self.assertCountEqual(publications, expected)
                report = mirror.reconcile(d, jobs, mirror.snapshot(tags))
                self.assertEqual(
                    sum(v["created"] for v in report["repos"].values()),
                    len(expected) if iteration == 0 else 0,
                )
                self.assertEqual(report["cloud_delete_calls"], 0)
                for n in assets.REPOS:
                    bound = assets.attached(
                        n, ["1", "2"], "a" * 64, d / "bindings", tags[assets.REPOS[n]]
                    )
                    self.assertEqual(len(bound["cases"]), 2)
                attempts = []
                job = jobs[0]
                for change in (
                    dict(image="wrong"),
                    dict(recipe="bad"),
                    dict(case_sha256=jobs[1]["case_sha256"], image=jobs[0]["image"]),
                    dict(manifest_sha256="c" * 64),
                ):
                    with self.assertRaises(ValueError):
                        attempts.append(
                            assets.binding_for(
                                job | change, d / "bindings", tags[job["repo"]]
                            )
                        )
                with self.assertRaises(ValueError):
                    attempts.append(
                        assets.binding_for(
                            job,
                            d / "bindings",
                            dict.fromkeys(tags[job["repo"]], "sha256:" + "0" * 64),
                        )
                    )
                self.assertEqual(attempts, [])
