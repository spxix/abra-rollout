import unittest
from . import api, resources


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
        from . import retire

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
                patch.object(
                    retire,
                    "references",
                    side_effect=lambda out: {path: retire.read(path)},
                ),
                patch.multiple(
                    api,
                    ACR=lambda: acr,
                    inventory=lambda: fixture.t,
                    live_sandboxes=lambda: {},
                    tags=lambda a, r: fixture.tags,
                    fc=fc,
                ),
            ):
                fixture.t["2"]["public"] = True
                with self.assertRaises(ValueError):
                    retire.retire(root)
                self.assertEqual(deletes, [])
                fixture.t["2"]["public"] = False
                with self.assertRaises(TimeoutError):
                    retire.retire(root)
                retire.retire(root)
                self.assertEqual(len(set(deletes)), 6)
                self.assertEqual(len(deletes), 6)
                self.assertEqual(retire.read(path)["state"], "retired")


class Instances(unittest.TestCase):
    def test_reconnect_and_retry_limit(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock, patch
        from . import verify

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(api, "fc_options", return_value={}),
            patch.object(api, "Sandbox") as sdk,
            patch.object(verify.time, "sleep"),
            patch.object(api, "live_sandboxes", return_value={"s": "tid"}),
        ):
            path = Path(tmp) / "sandbox.json"
            resources.save(path, dict(id="nonce", template_id="tid", attempts=[{}]))
            page = Mock()
            type(page).has_next = property(lambda self: not self.next_items.called)
            page.next_items.return_value = [
                Mock(
                    metadata={"verification": "nonce"},
                    sandbox_id="s",
                    template_id="alias",
                )
            ]
            sdk.list.return_value = page
            verify.instance(path, "tid")
            sdk.connect.assert_called_once()
            sdk.create.assert_not_called()
            path.unlink()
            failure = RuntimeError()
            failure.status_code = 429
            sdk.create.side_effect = failure
            with self.assertRaises(ValueError):
                verify.instance(path, "tid")
            self.assertEqual(sdk.create.call_count, 3)
            with self.assertRaises(ValueError):
                verify.instance(path, "tid")
            self.assertEqual(sdk.create.call_count, 3)

    def test_recovery_requires_owned_verified_bytes(self):
        import tempfile, base64
        from pathlib import Path
        from unittest.mock import patch
        from . import recovery

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(api, "fc") as fc,
            patch.object(api, "live_sandboxes", return_value={"s": "tid"}),
            patch.object(api, "gone", return_value=404),
        ):
            r = dict(
                sandbox_id="s",
                template_id="tid",
                instance_id="c",
                session_id="a",
                creation_id="k",
            )
            detail = dict(
                sandboxID="s",
                accountID="1961882798746698",
                metadata=dict(instance_id="c", abra_session="other", abra_creation="k"),
            )
            calls = []

            def action(method, path):
                calls.append(method)
                return detail if method == "GET" else 204

            fc.side_effect = action
            a = dict(
                receipt=r,
                artifact=base64.b64encode(b"x").decode(),
                recovered=dict(sha256=api.sha(b"x"), bytes=1),
            )
            with self.assertRaises(ValueError):
                recovery.finish(Path(tmp), "c", a)
            detail["metadata"]["abra_session"] = "a"
            a["artifact"] = "eQ=="
            with self.assertRaises(ValueError):
                recovery.finish(Path(tmp), "c", a)
            self.assertNotIn("DELETE", calls)
            a["artifact"] = "eA=="
            recovery.finish(Path(tmp), "c", a)
            self.assertEqual(calls.count("DELETE"), 1)


class ParallelRetirement(unittest.TestCase):
    def test_peer_deletion_requires_matching_proof_and_original(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock, patch
        from . import retire

        fixture = Cleanup()
        fixture.setUp()
        m = fixture.m
        m.update(repo_id="rid", repo="repo", started="2")
        fixture.tags.update(m["originals"])
        m["before_tags"] = {"peer-tag": "old"}
        peer = dict(
            repo_id="rid",
            state="retired",
            batch="peer",
            started="1",
            before_tags={},
            originals={"src": "original"},
            deleting=["peer-tag"],
            items={
                "src": dict(
                    batch_id="peer",
                    template_id="other",
                    tag="peer-tag",
                    derived="old",
                    source="original",
                    ready=True,
                )
            },
        )
        acr = Mock()
        acr.repository.return_value = "rid"

        def fc(method, path):
            self.assertEqual(method, "GET")
            tid = path.split("/")[-1]
            return dict(
                templateID=tid,
                public=False,
                accountID="1961882798746698",
                builds=[dict(buildID=fixture.t[tid]["build_id"])],
                aliases=[tid],
            )

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.multiple(
                api,
                inventory=lambda: fixture.t,
                live_sandboxes=lambda: {"peer-box": "other"},
                tags=lambda *_: fixture.tags,
                fc=fc,
            ),
        ):
            root = Path(tmp).resolve()
            out = root / "one"
            other = root / "two"
            for name in ("config", "schedule"):
                resources.save(other / (name + ".json"), {})
            path = other / "office/templates.json"

            def plan():
                resources.save(path, peer)
                return retire.inspect_all({out / "office/templates.json": m}, acr, out)

            self.assertEqual(len(plan()), 6)
            for key, bad in (
                ("derived", "wrong"),
                ("template_id", "1"),
                ("batch_id", "wrong"),
                ("tag", "t2"),
            ):
                item = peer["items"]["src"]
                original = item[key]
                item[key] = bad
                with self.assertRaises(ValueError):
                    plan()
                item[key] = original
            peer["deleting"] = []
            with self.assertRaises(ValueError):
                plan()
            peer["deleting"] = ["peer-tag"]
            fixture.tags["1"] = "wrong"
            with self.assertRaises(ValueError):
                plan()
            acr.call.assert_not_called()

    def test_only_owned_runs_must_finish_and_peer_cannot_reference_template(self):
        import tempfile, json
        from pathlib import Path
        from unittest.mock import patch
        from . import retire

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            a, b = root / "a", root / "b"
            config = dict(owner="user", tenant="tenant", commit="pin", image="image")
            for folder in (a, b):
                resources.save(folder / "config.json", config)
            resources.save(a / "schedule.json", dict(order=["office"], ids=[]))
            src = retire.cases.lock("office")["image"]
            resources.save(
                a / "office/templates.json",
                dict(
                    originals={src["tag"]: src["digest"]},
                    items={src["tag"]: dict(template_id="mine")},
                ),
            )
            resources.save(a / "runs/mine/receipt.json", dict(ids=[]))
            resources.save(a / "runs/mine/settled.json", {})
            peer = b / "runs/peer/receipt.json"
            runs = [
                dict(runId="mine", status="COMPLETED"),
                dict(runId="peer", status="RUNNING"),
            ]

            def save_peer(tid):
                resources.save(
                    peer,
                    dict(
                        **config,
                        experiment="b",
                        run_id="peer",
                        ids=["x"],
                        inputs=dict(x=dict(benchmark="office", template_id=tid)),
                    ),
                )

            with (
                patch.object(
                    retire.subprocess,
                    "check_output",
                    side_effect=lambda *a, **kw: json.dumps(runs).encode(),
                ),
                patch.object(api, "fc") as fc,
            ):
                save_peer("other")
                self.assertTrue(retire.references(a))
                save_peer("mine")
                with self.assertRaises(ValueError):
                    retire.retire(a)
                save_peer("other")
                runs[0]["status"] = "RUNNING"
                with self.assertRaises(ValueError):
                    retire.retire(a)
                runs.pop(0)
                with self.assertRaises(ValueError):
                    retire.retire(a)
                fc.assert_not_called()


class TagPagination(unittest.TestCase):
    @staticmethod
    def page(total, *tags):
        from types import SimpleNamespace as NS

        return NS(
            code="success",
            total_count=str(total),
            images=[NS(tag=t, digest="sha256:" + t) for t in tags],
        )

    def test_restart_discards_all_old_pages(self):
        from unittest.mock import Mock, patch

        acr = Mock()
        acr.call.side_effect = [
            self.page(2, "old"),
            self.page(2, "old"),
            self.page(2, "a"),
            self.page(2, "b"),
        ]
        with patch.object(api.time, "sleep"):
            self.assertEqual(api.tags(acr, "r"), {"a": "sha256:a", "b": "sha256:b"})
        self.assertEqual(
            [c.kwargs["page_no"] for c in acr.call.call_args_list], [1, 2, 1, 2]
        )
        acr.call.side_effect = [self.page(0)]
        self.assertEqual(api.tags(acr, "r"), {})

    def test_persistent_inconsistency_never_deletes(self):
        from unittest.mock import Mock, patch
        from pathlib import Path
        from . import retire

        for pages in (
            [self.page(2, "a"), self.page(3, "b", "c")],
            [self.page(2, "a"), self.page(2)],
            [self.page(2, "a", "a")],
            [self.page(1, "a", "b")],
            [self.page(2, "a"), self.page(2, "a")],
        ):
            acr = Mock()
            acr.repository.return_value = "r"
            acr.call.side_effect = pages * 3
            with (
                patch.object(api.time, "sleep"),
                patch.object(api, "ACR", return_value=acr),
                patch.object(api, "inventory", return_value={}),
                patch.object(api, "live_sandboxes", return_value={}),
                patch.object(api, "fc") as fc,
                patch.object(
                    retire,
                    "references",
                    return_value={Path("m"): dict(repo_id="r", repo="repo")},
                ),
                self.assertRaisesRegex(RuntimeError, "pagination"),
            ):
                retire.retire(Path("."))
            fc.assert_not_called()
            self.assertEqual(acr.call.call_count, 3 * len(pages))
            self.assertTrue(
                all(c.args[0] == "list_repo_tag" for c in acr.call.call_args_list)
            )


class DinDRetirement(unittest.TestCase):
    def test_no_cloud_client_and_all_runs_settled(self):
        import json, tempfile
        from pathlib import Path
        from unittest.mock import patch
        from . import retire, cases

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            out = root / "experiment"
            cid = cases.lock("office")["order"][0]
            raw = root / out.name / "answers" / (cid + ".json")
            save = resources.save
            save(
                raw,
                dict(
                    archive=dict(
                        receipt=dict(
                            image=cases.image("office", cid),
                            kill_ok=True,
                            archive_verified=True,
                        )
                    )
                ),
            )
            save(out / "config.json", {})
            save(out / "schedule.json", dict(order=["office"], ids=[cid]))
            save(out / "backends.json", dict(office="dind"))
            save(
                out / "scores" / raw.name,
                dict(id=cid, run_id="r", sha256=api.sha(raw.read_bytes())),
            )
            save(
                out / "runs/r/receipt.json",
                dict(ids=[cid], inputs={cid: dict(backend="dind")}),
            )
            with (
                patch.object(api, "PRIVATE", root),
                patch.object(api, "ACR") as acr,
                patch.object(api, "fc") as fc,
                patch.object(
                    retire.subprocess,
                    "check_output",
                    return_value=json.dumps([dict(runId="r", status="COMPLETED")]),
                ),
            ):
                with self.assertRaises(ValueError):
                    retire.retire(out)
                save(out / "runs/r/settled.json", {})
                retire.retire(out)
                self.assertEqual(
                    retire.read(out / "retirement.json")["cloud_delete_calls"], 0
                )
                acr.assert_not_called()
                fc.assert_not_called()
