"""Tests for round-chained native trajectory rollout mode and repository overrides."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import assets, campaign, decisions, ledger, native
from core.files import encoded, freeze, read, sha, write
from training import post_rollout


def _fake_row(batch, sample, *, selected, tokens=100, proj=None):
    source = dict(layout="session", path=f"sessions/{batch.name}/{sample.case}")
    source_sha = sha(encoded(source))
    proj_sha = proj or sha(f"{batch.name}:{sample.case}".encode())
    answer_path = batch / sample.path / "answer.json"
    freeze(
        answer_path,
        dict(
            sample=vars(sample),
            identity=dict(run="r", session="s", task="t", layout="session"),
            artifacts=dict(source=source),
            termination="stop",
        ),
    )
    row = dict(
        sample_sha256=sha(encoded(vars(sample))),
        case_sha256=sha(sample.case.encode()),
        sample=sample.index,
        batch=batch.name,
        item=sample.dataset,
        identity=dict(run="r", session="s", task="t", layout="session"),
        termination="stop",
        complete=selected,
        teacher=dict(
            service="ds_flash_1214_gateway_rollout",
            model="deepseek-v4.1-flash-1214",
        ),
        protocol="p",
        evidence={},
        archive_sha256=sha(b"archive"),
        archive_verified=True,
        replay_verified=True,
        recorded_score=1 if selected else 0,
        result=dict(score=1 if selected else 0),
        score=1 if selected else 0,
        raw=None,
        state="scored",
        review={},
        source_sha256=source_sha,
        projection_sha256=proj_sha,
        version=post_rollout.training.version(),
        trace=dict(
            turns=1,
            missing=0,
            normal_missing=0,
            redacted=0,
            thinking_mismatch=0,
            unpaired=0,
        ),
        k3=dict(
            assistant_turns=1,
            missing_thinking_turns=0,
            redacted=0,
            full_tokens=tokens + 20,
            supervision_tokens=tokens,
        ),
    )
    row["stages"] = decisions.select(row)
    row["selected"] = all(row["stages"].values())
    assert row["selected"] is selected
    return row


class NativeModeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.private = self.base / "private"
        self.enterContext(patch.object(campaign, "PRIVATE", self.private))
        self.enterContext(patch.object(native, "PRIVATE", self.private))
        self.enterContext(patch.object(decisions, "PRIVATE", self.private))

    def test_native_reservation_isolated_from_collection(self):
        doc = dict(rows=[dict(dataset="example", item="example", id="q1")])
        raw = encoded(doc)
        col_cfg = dict(training=["example"], index_sha256=sha(raw))
        campaign.reserve_index(self.base / "prior-col", col_cfg, doc, raw)

        # Native requires source_manifest_sha256.
        bad_native = dict(purpose="native", training=["example"], index_sha256=sha(raw))
        with self.assertRaises(ValueError):
            campaign.reserve_index(self.base / "bad-native", bad_native, doc, raw)

        # Native succeeds despite overlap with prior collection.
        nat_cfg = dict(
            purpose="native",
            source_manifest_sha256="1" * 64,
            training=["example"],
            index_sha256=sha(raw),
        )
        campaign.reserve_index(self.base / "nat-r01", nat_cfg, doc, raw)
        campaign.reserve_index(self.base / "nat-r01", nat_cfg, doc, raw)
        self.assertEqual(
            campaign.reserved_ids(["example"], purpose="native"), {"example": {"q1"}}
        )

        # Native does NOT occupy new-question collection reservations for other cases.
        doc2 = dict(rows=[dict(dataset="example", item="example", id="q2")])
        raw2 = encoded(doc2)
        nat2 = dict(
            purpose="native",
            source_manifest_sha256="2" * 64,
            training=["example"],
            index_sha256=sha(raw2),
        )
        campaign.reserve_index(self.base / "nat-only", nat2, doc2, raw2)
        col2 = dict(training=["example"], index_sha256=sha(raw2))
        campaign.reserve_index(self.base / "future-col", col2, doc2, raw2)
        self.assertEqual(
            campaign.reserved_ids(["example"], purpose="collection"),
            {"example": {"q1", "q2"}},
        )

    def test_repo_overrides_validation(self):
        default = assets.repos_for()
        self.assertEqual(default, assets.REPOS)
        over = assets.repos_for(
            {"swe_gym": "swe-gym", "smith": "swe-smith-python", "feature": "featurebench"}
        )
        self.assertEqual(over["swe_gym"], "swe-gym")
        self.assertEqual(over["tmax"], "tmax-v11")
        with self.assertRaises(ValueError):
            assets.repos_for({"unknown": "foo"})
        with self.assertRaises(ValueError):
            assets.repos_for({"swe_gym": "Bad/Repo"})

    def test_native_dind_inventory_allows_unrelated_fc_sandboxes(self):
        before = dict(sandboxes={"other": "running"})
        protocol = dict(
            config=dict(purpose="native"),
            shards=dict(main=dict(units=dict(u1=dict(dataset="finqa")))),
        )
        campaign.check_inventory(
            before, [dict(group="tmax")], protocol, {}, exclusive=False, reuse=True
        )
        for bad in (
            dict(exclusive=True),
            dict(reuse=False),
            dict(base={"backends": {"finqa": "fc"}}),
        ):
            with self.assertRaises(ValueError):
                campaign.check_inventory(
                    before,
                    [dict(group="tmax")],
                    protocol,
                    bad.get("base", {}),
                    exclusive=bad.get("exclusive", False),
                    reuse=bad.get("reuse", True),
                )

    def test_multi_round_early_stop_policy_switch_and_delivery(self):
        root = self.base / "t33-test"
        build_data = encoded(dict(run="b1", image="img@sha256:" + "a" * 64))
        build_sha = sha(build_data)
        write(root / "build.json", build_data)

        index_doc = dict(
            sources=dict(active="a", blacklist="b"),
            rows=[
                dict(dataset="deepmath", item="deepmath", id="q1", material_sha256="1" * 64),
                dict(dataset="deepmath", item="deepmath", id="q2", material_sha256="2" * 64),
                dict(dataset="deepmath", item="deepmath", id="q3", material_sha256="3" * 64),
                dict(dataset="deepmath", item="deepmath", id="q4", material_sha256="4" * 64),
            ],
        )
        index_path = self.base / "v3.index.json"
        write(index_path, encoded(index_doc))
        cfg = dict(
            name="t33-test",
            resources=dict(ephemeralStorageGiB=100),
            resources_by_dataset={"deepmath": dict(ephemeralStorageGiB=160)},
            purpose="native",
            source_manifest_sha256="9" * 64,
            index_sha256=sha(index_path.read_bytes()),
            max_attempts=4,
            pass_policy="post_rollout",
            commit="a" * 40,
            reuse_build_sha256=build_sha,
            direct_dispatch=True,
            independent_tool_runs=True,
            order=["deepmath"],
            training=["deepmath"],
            control="student",
            teachers=dict(
                student=dict(
                    provider=dict(
                        service="ds_flash_1214_gateway_rollout",
                        model="deepseek-v4.1-flash-1214",
                        quota="ds_flash_1214_gateway",
                        thinking_level="max",
                    )
                )
            ),
            judge=dict(
                service="ds_flash_1214_gateway",
                model="deepseek-v4.1-flash-1214",
                quota="ds_flash_1214_gateway",
            ),
            scoring=dict(require_complete=True),
            solve_timeout_sec=10800,
            limits=dict(
                slots=500,
                service_slots=532,
                verification_slots=32,
                judge_workers=32,
                sandbox_slots=532,
            ),
        )
        cfg_path = self.base / "native.cfg.json"
        write(cfg_path, encoded(cfg))

        def fake_check_index(idx):
            out = {}
            for r in idx["rows"]:
                out.setdefault(r["dataset"], {})[r["id"]] = r
            return out

        with (
            patch.object(assets, "check_index", side_effect=fake_check_index),
            patch.object(assets, "jobs_for", return_value=[]),
        ):
            init = native.initialize(root, index_path, cfg_path)
            self.assertEqual(init["rows"], 4)
            self.assertEqual(init["max_attempts"], 4)
            self.assertEqual(init["pass_policy"], "post_rollout")

            # Round 1: all 4 queries.
            r1_info = native.prepare_round(root, 1)
            self.assertEqual(r1_info["rows"], 4)
            self.assertEqual(r1_info["pass_policy"], "post_rollout")
            r1_dir = native.round_dir(root, 1)
            r1_batch = r1_dir / f"{r1_dir.name}-main"
            r1_samples = [ledger.Sample("deepmath", f"q{i}", 1) for i in range(1, 5)]
            # q1: selected + KEEP -> passes R1!
            # q2: selected + DROP -> fails R1 post_rollout, goes to R2!
            # q3, q4: score 0 -> fail R1, go to R2!
            r1_eff = {
                r1_samples[0]: _fake_row(r1_batch, r1_samples[0], selected=True, tokens=110),
                r1_samples[1]: _fake_row(r1_batch, r1_samples[1], selected=True, tokens=120),
                r1_samples[2]: _fake_row(r1_batch, r1_samples[2], selected=False, tokens=130),
                r1_samples[3]: _fake_row(r1_batch, r1_samples[3], selected=False, tokens=140),
            }
            pr1 = r1_dir / "post-rollout" / post_rollout.VERSION
            audit1 = [
                dict(
                    sample_sha256=r1_eff[r1_samples[0]]["sample_sha256"],
                    action="KEEP",
                    tokens=110,
                ),
                dict(
                    sample_sha256=r1_eff[r1_samples[1]]["sample_sha256"],
                    action="DROP",
                    tokens=120,
                ),
            ]
            freeze(r1_batch / "decisions.json", [])
            freeze(pr1 / "decisions.json", audit1)
            freeze(pr1 / "decisions.sha256", sha((pr1 / "decisions.json").read_bytes()))
            freeze(r1_dir / "training.json", dict(rows=1))
            # Seed a verified cache file in R1 to verify cache reuse at final deliver.
            cache_key = dict(sample=r1_eff[r1_samples[0]]["sample_sha256"], mode="a")
            cache_name = sha(encoded(cache_key)) + ".json"
            freeze(pr1 / "cache" / cache_name, dict(key=cache_key, result=dict(status="ok")))

            # Switch policy to hard_gates before Round 2!
            change = native.set_policy(root, "hard_gates", "post-rollout slowed round cadence")
            self.assertEqual(change["previous"], "post_rollout")
            self.assertEqual(change["current"], "hard_gates")

            def fake_manifest(batch, base, **kw):
                if batch == r1_batch:
                    return {s: {} for s in r1_samples}
                if batch == r2_batch:
                    return {s: {} for s in r2_samples}
                if batch == r3_batch:
                    return {s: {} for s in r3_samples}
                raise AssertionError(batch)

            def fake_effective(batch, rows):
                if batch == r1_batch:
                    return r1_eff
                if batch == r2_batch:
                    return r2_eff
                if batch == r3_batch:
                    return r3_eff
                return None

            r2_batch = None
            r3_batch = None
            r2_samples = []
            r3_samples = []
            r2_eff = {}
            r3_eff = {}

            with (
                patch.object(ledger, "manifest", side_effect=fake_manifest),
                patch.object(decisions, "effective", side_effect=fake_effective),
            ):
                # Round 2 should contain ONLY q2, q3, q4!
                r2_info = native.prepare_round(root, 2)
                self.assertEqual(r2_info["rows"], 3)
                self.assertEqual(r2_info["pass_policy"], "hard_gates")
                r2_dir = native.round_dir(root, 2)
                for directory in (r1_dir, r2_dir):
                    frozen = campaign.experiment(directory)["config"]
                    self.assertEqual(frozen["resources"], cfg["resources"])
                    self.assertEqual(
                        frozen["resources_by_dataset"], cfg["resources_by_dataset"]
                    )
                r2_batch = r2_dir / f"{r2_dir.name}-main"
                r2_idx = read(self.private / "campaigns" / r2_dir.name / "index.json")
                self.assertEqual([r["id"] for r in r2_idx["rows"]], ["q2", "q3", "q4"])
                r2_samples = [ledger.Sample("deepmath", cid, 1) for cid in ("q2", "q3", "q4")]
                # q2 & q3 pass hard_gates in R2; q4 fails R2.
                r2_eff = {
                    r2_samples[0]: _fake_row(r2_batch, r2_samples[0], selected=True, tokens=220),
                    r2_samples[1]: _fake_row(r2_batch, r2_samples[1], selected=True, tokens=230),
                    r2_samples[2]: _fake_row(r2_batch, r2_samples[2], selected=False, tokens=240),
                }
                freeze(r2_batch / "decisions.json", [])

                # Round 3 should contain ONLY q4!
                r3_info = native.prepare_round(root, 3)
                self.assertEqual(r3_info["rows"], 1)
                r3_dir = native.round_dir(root, 3)
                r3_batch = r3_dir / f"{r3_dir.name}-main"
                r3_samples = [ledger.Sample("deepmath", "q4", 1)]
                r3_eff = {
                    r3_samples[0]: _fake_row(r3_batch, r3_samples[0], selected=True, tokens=340),
                }
                freeze(r3_batch / "decisions.json", [])

                # Round 4 should see 0 remaining and finish early!
                r4_info = native.prepare_round(root, 4)
                self.assertEqual(r4_info, dict(round=4, remaining=0, done=True))

                # Exceeding max_attempts fails cleanly.
                with self.assertRaises(ValueError):
                    native.prepare_round(root, 5)

                # Unified deliver merges R1(q1), R2(q2,q3), R3(q4) and runs unified post-rollout!
                # Suppose unified post-rollout drops q3 and keeps q1, q2, q4.
                def fake_screen(folder, version, ordered, *, offline=False):
                    # Verify R1 cache was seeded into unified folder!
                    self.assertTrue((folder / "cache" / cache_name).is_file())
                    kept = [e for e in ordered if e[1].case != "q3"]
                    rep = dict(eligible=len(ordered), kept=len(kept), dropped=1)
                    return kept, rep

                def fake_verify(path, digest):
                    lines = [json.loads(x) for x in path.read_bytes().splitlines()]
                    return dict(
                        rows=len(lines),
                        supervision_tokens=sum(x["k3"]["supervision_tokens"] for x in lines),
                        sha256=digest,
                    )

                def fake_structural(folder, ordered, *, offline=False, **kw):
                    kept = [e for e in ordered if e[2].get("selected")]
                    rep = dict(
                        version="occ-structural-v1",
                        eligible=len(kept),
                        kept=len(kept),
                        dropped=0,
                        dropped_tokens=0,
                    )
                    return kept, rep, {}

                with (
                    patch("training.occ_gate.screen_structural", side_effect=fake_structural),
                    patch.object(post_rollout, "screen", side_effect=fake_screen),
                    patch("training.verify_index", side_effect=fake_verify),
                ):
                    delivered = native.deliver(root, offline=True)
                self.assertEqual(delivered["rows"], 3)
                self.assertEqual(delivered["supervision_tokens"], 110 + 220 + 340)
                self.assertEqual(
                    delivered["native"]["by_round_selected"], {"1": 1, "2": 2, "3": 1}
                )
                self.assertEqual(
                    delivered["native"]["by_round_kept"], {"1": 1, "2": 1, "3": 1}
                )
                st = native.status(root)
                self.assertEqual(st["total_queries"], 4)
                self.assertEqual(st["rounds"][-1]["cumulative_passed"], 4)
                self.assertEqual(st["rounds"][-1]["remaining"], 0)


if __name__ == "__main__":
    unittest.main()
