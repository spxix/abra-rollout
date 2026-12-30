"""Regression tests use the pinned upstream scripts and synthetic messages only."""

import base64
import copy
import io
import tempfile
import unittest
from pathlib import Path

from training.occ import PIN, SKILLS, digest, fingerprint, line, save, upstream
from training.occ.ingest import audit, message, project, tracks, validate_rows
from training.occ.mix import plan, quota, select
from training.occ.release import F, S, asset_name, images, readme, verify, write_files


def chat():
    user = {
        "role": "user",
        "content": [{"type": "text", "text": "test\u2028line\u2029"}],
    }
    tools = [
        {
            "type": "function",
            "function": {
                "name": "echo",
                "description": "demo",
                "strict": True,
                "parameters": {
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                },
            },
        }
    ]
    call = {
        "id": "call",
        "type": "function",
        "function": {"name": "echo", "arguments": {"text": "a\nb"}},
    }
    messages = [
        user,
        {
            "role": "assistant",
            "content": "",
            "reasoning_content": "reason",
            "tool_calls": [call],
        },
        {"role": "tool", "name": "echo", "tool_call_id": "call", "content": "ok"},
        {"role": "assistant", "content": "answer", "reasoning_content": "done"},
    ]
    return messages, tools


def make_record(ms, tools):
    h = fingerprint([ms, tools])
    info = {
        "source": {"id": h},
        "question": "q",
        "item": "arena",
        "batch": "b",
        "name": "Toy",
        "policy": "keep",
        "turns": 2,
        "stop": "stop",
        "compact": 0,
        "tool_errors": 0,
    }
    meta = {
        "original_id": h,
        "id": h,
        "segment": 0,
        "retained_from": 0,
        "target_start": 0,
        "target_end": 2,
    }
    return info, meta, project(ms, tools, meta, info)


class Format(unittest.TestCase):
    def test_pins(self):
        for module in upstream():
            self.assertTrue(Path(module.__file__).resolve().is_relative_to(SKILLS))
        self.assertEqual(len(PIN), 40)

    def test_arguments_lf_and_pairing(self):
        ms, tools = chat()
        _info, _meta, row = make_record(ms, tools)
        self.assertEqual(row["messages"][0]["content"], "test\u2028line\u2029")
        self.assertNotIn("strict", row["tools"][0]["function"])
        self.assertIsInstance(
            row["messages"][1]["tool_calls"][0]["function"]["arguments"], str
        )
        self.assertTrue(validate_rows(line(row))["ok"])
        self.assertIsInstance(ms[1]["tool_calls"][0]["function"]["arguments"], dict)
        row["messages"][2]["tool_call_id"] = "changed"
        self.assertIn("unmatched_tool_call_id", validate_rows(line(row))["errors"])

    def test_mask_and_compact_whole_track(self):
        ms, tools = chat()
        info, meta, _ = make_record(ms, tools)
        info["compact"] = 1
        before = ms[:-1]
        first = dict(meta, id=fingerprint([before, tools]), target_end=1)
        rest = copy.deepcopy(ms)
        rest[0]["content"] = "summary"
        second = dict(meta, id=fingerprint([rest, tools]), target_start=1, segment=1)
        info["segments"] = [first, second]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.jsonl"
            raw = b"".join(
                line({"id": m["id"], "dataset": "Toy", "messages": seq, "tools": tools})
                for m, seq in [(first, before), (second, rest)]
            )
            path.write_bytes(raw)
            (result,) = tracks(
                {"file": str(path), "sha256": digest(raw), "records": [info]}
            )
            _, original, _, rows = result
            self.assertEqual(original, ms)
            self.assertTrue(rows[1]["messages"][1]["mask"])
            self.assertNotIn("mask", rows[1]["messages"][-1])
            self.assertEqual(
                validate_rows(b"".join(map(line, rows)))["errors"],
                {"conversation_not_ending_on_assistant": 1},
            )
            self.assertEqual(
                audit(info, original, tools, {meta["id"]: ([False], [3])})["turns"],
                len(ms),
            )
            second["target_start"] = 0
            with self.assertRaises(ValueError):
                list(
                    tracks(
                        {"file": str(path), "sha256": digest(raw), "records": [info]}
                    )
                )

    def test_upstream_duplicate_and_no_fabrication(self):
        ms, tools = chat()
        _, _, row = make_record(ms, tools)
        self.assertIn("duplicate_id", validate_rows(line(row) * 2)["errors"])
        row["messages"][-1].update(content="", reasoning_content="")
        self.assertIn("empty_assistant_turn", validate_rows(line(row))["errors"])
        row["messages"][-1].update(content="<image>")
        self.assertFalse(validate_rows(line(row))["ok"])

    def test_image_and_label(self):
        from PIL import Image

        buf = io.BytesIO()
        im = Image.new("I;16", (2, 1))
        im.putpixel((1, 0), 65535)
        im.save(buf, "PNG")
        url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        msg = message(
            {
                "role": "user",
                "content": [{"type": "image_url", "image_url": {"url": url}}],
            },
            False,
        )
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            row = {"messages": [msg]}
            original = line(row)
            images(row, folder, True)
            (img,) = (folder / "images").iterdir()
            with Image.open(img) as p:
                self.assertEqual(p.mode, "RGB")
                self.assertEqual(p.getextrema()[0], (0, 255))
            self.assertEqual(line(images(row, folder, False)), original)

    def test_signal_does_not_drop_repaired_session(self):
        ms, tools = chat()
        extra = []
        for i in range(5):
            a, b = copy.deepcopy(ms[1:3])
            a["tool_calls"][0]["id"] = b["tool_call_id"] = f"c{i}"
            extra.extend([a, b])
        ms = ms[:1] + extra + ms[-1:]
        h = fingerprint([ms, tools])
        r = audit(
            {
                "source": {"id": h},
                "item": "arena",
                "compact": 0,
                "tool_errors": 4,
                "stop": "stop",
            },
            ms,
            tools,
            {h: ([True] * 4 + [False], [])},
        )
        self.assertIn(
            "high_tool_error_rate_gt15pct", {q["check"] for q in r["signals"]}
        )
        self.assertEqual(r["end"], "assistant")
        self.assertNotIn("detail", r["signals"][0])

    def test_dataset_layout(self):
        cfg = {
            "raw": "Volc-BJ: /example",
            "model": {"model": "toy", "thinking_level": "high"},
        }
        a = asset_name("2026-12-16-v1.1", "arena")
        doc = readme(
            cfg,
            "2026-12-16-v1.1",
            [{"policy": p, "name": "Toy", "item": "arena"} for p in ("one", "two")],
            {"segments": 2, "images": 0, "full_tokens": 10, "supervision_tokens": 2},
        )
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / a
            folder.mkdir()
            save(folder / "README.md", doc)
            save(folder / "benchmark_query_ids.txt", b"q\n")
            row = make_record(*chat())[2]
            data = line(row)
            t = {
                "id": row["id"],
                "question": "q",
                "item": "arena",
                "batch": "b",
                "normalized": digest(data),
                "parts": [
                    {
                        "id": row["id"],
                        "turns": 2,
                        "images": 0,
                        "full_tokens": 10,
                        "supervision_tokens": 2,
                    }
                ],
            }
            write_files(folder, [t], lambda x: data)
            self.assertTrue(verify(folder, [t])["directory"]["ok"])
            (folder / "draft.md").write_bytes(b"stray")
            self.assertFalse(upstream()[3].check_release_dir(folder)["ok"])

    def test_unmasked_group_rejected(self):
        _, _, r = make_record(*chat())
        for msg in r["messages"]:
            if msg["role"] == "assistant":
                msg["mask"] = True
        self.assertIn("all_assistant_turns_masked", validate_rows(line(r))["errors"])

    def test_assistant_reasoning_and_declaration(self):
        msg = message(
            {
                "role": "assistant",
                "content": None,
                "reasoning_content": "<think>ABC</think>",
                "tool_calls": [],
            },
            False,
        )
        self.assertEqual(
            msg, {"role": "assistant", "content": "", "reasoning_content": "ABC"}
        )
        _, _, r = make_record(*chat())
        r["messages"][1]["tool_calls"][0]["function"]["arguments"] = '{"wrong":true}'
        self.assertIn(
            "undeclared_tool_argument:echo.wrong", validate_rows(line(r))["errors"]
        )

    def test_materialized_oversampling(self):
        import yaml
        from training.occ import MODEL, read, sha
        from training.occ.mix import run

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            from training.occ.assets import delivery

            name = asset_name("2026-12-23-v2", "arena")
            folder = (
                delivery({"root": str(root / "out")}, create=True) / "datasets" / name
            )
            folder.mkdir(parents=True)
            summary = root / "catalog" / "2026-12-23-v2"
            summary.mkdir(parents=True)
            _, _, row = make_record(*chat())
            data = line(row)
            t = {
                "id": row["id"],
                "asset": name,
                "version": "2026-12-23-v2",
                "question": "q",
                "category": "toy",
                "item": "arena",
                "batch": "b",
                "normalized": digest(data),
                "parts": [
                    {
                        "id": row["id"],
                        "digest": "seq",
                        "turns": 2,
                        "images": 0,
                        "full_tokens": 10,
                        "supervision_tokens": 2,
                    }
                ],
            }
            write_files(folder, [t], lambda x: data)
            save(summary / "tracks.jsonl", line(t))
            save(
                summary / "summary.json",
                {
                    "version": "2026-12-23-v2",
                    "model": MODEL,
                    "root": str(folder.parent),
                    "hashes": {"tracks.jsonl": sha(summary / "tracks.jsonl")},
                },
            )
            save(
                root / "release.json",
                {"root": str(root / "out"), "raw": "Volc-BJ: /example"},
            )
            cfg = root / "recipe.yaml"
            cfg.write_text(
                yaml.safe_dump(
                    {
                        "version": "2026-12-23-v3",
                        "name": "General",
                        "data_id": "general_2026_12_23_v3",
                        "unit": "tracks",
                        "total": 3,
                        "seed": 7,
                        "shortage": "error",
                        "oversample": True,
                        "sources": [
                            {
                                "version": "2026-12-23-v2",
                                "data_id": name,
                                "mode": "weight",
                                "weight": 1,
                            }
                        ],
                    }
                )
            )
            run(root, cfg)
            run(root, cfg)
            from unittest.mock import patch

            from training.occ import assets, publish, recipe

            key = "general_2026_12_23_v3"
            mix = root / "out/mixtures" / key
            self.assertTrue((mix / (key + ".jsonl")).is_file())
            self.assertEqual(
                set(f.name for f in mix.iterdir()),
                {key + ".jsonl", "README.md", "benchmark_query_ids.txt"},
            )
            recipe.extract(mix, root / "restored")
            for f in ["recipe.yaml", "statistics.json"]:
                self.assertEqual(
                    (root / "restored" / f).read_bytes(), (root / f).read_bytes()
                )
            with self.assertRaises(ValueError):
                recipe.extract(mix, mix / "bad")
            with assets.registry(root / "out", readonly=True) as rows:
                self.assertEqual(rows[key]["type"], "mixture")
            with (
                patch.object(
                    publish,
                    "push",
                    return_value=dict(
                        data_id=key,
                        asset_id="occ_mix",
                        oss_uri=f"oss://test/occ/{key}/abcdef123456/",
                    ),
                ) as upload,
                patch.object(publish, "send") as send,
            ):
                self.assertEqual(publish.run(root, "upload", key), "occ_mix")
                self.assertEqual(upload.call_args.args[0], mix)
                send.assert_not_called()
            self.assertFalse((root / "out/blend").exists())
            run(root, cfg, verify_only=True)
            receipt = read(root / "mixtures/2026-12-23-v3/validation.json")
            self.assertTrue(receipt["directory"]["ok"])
            doc = mix / "README.md"
            doc.write_bytes(doc.read_bytes().replace(b"seed: 7", b"seed: 8"))
            with self.assertRaises(ValueError):
                recipe.contents(mix)
            self.assertEqual(receipt["tracks"], 3)
            self.assertEqual(receipt["files"][0]["unique_questions"], 1)
            self.assertEqual(receipt["files"][0]["unique_trajectories"], 3)
            self.assertTrue(receipt["files"][0]["ok"])


class Sampling(unittest.TestCase):
    def setUp(self):
        self.pool = {}
        for item, n in [("a", 2), ("b", 6)]:
            self.pool["v", item] = [
                {
                    "id": item + str(j),
                    "item": item,
                    "category": item,
                    "normalized": item + str(j),
                    "parts": [
                        {
                            "id": f"{item}{j}-{i}",
                            "digest": f"{item}{j}-{i}",
                            "full_tokens": 20,
                            "supervision_tokens": 5,
                            "turns": 1,
                            "images": 0,
                        }
                        for i in range(2)
                    ],
                }
                for j in range(n)
            ]
        self.cfg = {
            "unit": "tracks",
            "seed": 23,
            "total": 5,
            "shortage": "redistribute",
            "sources": [
                {"version": "v", "item": k, "mode": "weight", "weight": 1}
                for k in ("a", "b")
            ],
        }

    def test_frozen_membership(self):
        from training.occ.mix import member

        for (version, item), group in self.pool.items():
            for t in group:
                t.update(version=version, asset=item, sha256=digest(t["id"].encode()))
        a, b = self.pool["v", "a"], self.pool["v", "b"]
        rows = [member(a[1]), member(b[2])]
        raw = b"".join(map(line, rows))
        self.cfg.update(total=2, shortage="error", frozen={"sha256": digest(raw)})
        for s in self.cfg["sources"]:
            s["mode"] = "frozen"
            del s["weight"]
        chosen, stats = plan(self.cfg, self.pool, manifest=raw)
        self.assertEqual({t["id"] for t in chosen}, {"a1", "b2"})
        self.assertEqual(stats["totals"]["segments"], 4)
        with self.assertRaises(ValueError):
            plan(self.cfg, self.pool, manifest=line(member(a[0])) + line(rows[1]))
        for wrong in [
            rows[0],
            dict(rows[1], version="foreign"),
            dict(rows[1], asset="a"),
            dict(rows[1], sha256="tampered"),
        ]:
            altered = line(rows[0]) + line(wrong)
            self.cfg["frozen"]["sha256"] = digest(altered)
            with self.assertRaises(ValueError):
                plan(self.cfg, self.pool, manifest=altered)

    def test_shortage(self):
        self.cfg["total"] = 8
        self.assertEqual(
            [len(x[1]) for x in select(self.cfg, self.pool).values()], [2, 6]
        )
        self.assertEqual(
            [
                len(x[1])
                for x in select(dict(self.cfg, shortage="cap"), self.pool).values()
            ],
            [2, 4],
        )
        with self.assertRaises(ValueError):
            select(dict(self.cfg, shortage="error"), self.pool)

    def test_determinism_and_complete_sequences(self):
        self.cfg["sources"][0]["weight"] = 0.5
        one, stats = plan(self.cfg, self.pool)
        self.assertEqual(len(one), 5)
        self.assertEqual(stats["totals"]["segments"], 10)
        for p in self.pool.values():
            p.reverse()
        self.assertEqual(one, plan(self.cfg, self.pool)[0])

    def test_units_and_source_choices(self):
        for unit, n in [(S, 40), (F, 160)]:
            self.cfg.update(unit=unit, total=n)
            self.cfg["sources"][0].update(mode="count", count=1)
            rows, _ = plan(self.cfg, self.pool)
            self.assertEqual(len(rows), 4)
        self.cfg["sources"][0]["mode"] = "exclude"
        self.cfg["sources"][1].update(mode="target", target=160)
        self.assertEqual({r["item"] for r in plan(self.cfg, self.pool)[0]}, {"b"})
        self.cfg["sources"][0]["mode"] = "all"
        self.cfg["total"] = 240
        self.assertEqual(len(plan(self.cfg, self.pool)[0]), 6)

    def test_oversample_opt_in(self):
        self.cfg.update(total=12, oversample=True)
        rows, summary = plan(self.cfg, self.pool)
        self.assertEqual(len({x["id"] for x in rows}), 12)
        self.assertEqual(summary["unique_tracks"], 8)
        self.assertEqual(len({p["id"] for x in rows for p in x["parts"]}), 24)
        self.assertEqual(quota(self.pool["v", "a"], S, 5, 23, False), [])


class AssetManagement(unittest.TestCase):
    def setUp(self):
        from training.occ import assets

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        cfg = {
            "root": str(self.root / "output"),
            "raw": "Volc-BJ: /example",
            "model": {"model": "toy"},
        }
        self.out = assets.delivery(cfg, create=True)
        save(self.root / "release.json", cfg)
        self.name = asset_name("2026-12-16-v1.1", "arena")
        self.folder = self.out / "datasets" / self.name
        self.folder.mkdir(mode=0o700)
        save(self.folder / (self.name + ".jsonl"), line(make_record(*chat())[2]))
        save(self.folder / "README.md", b"Toy benchmark\n")
        save(self.folder / "benchmark_query_ids.txt", b"q\n")
        self.row = assets.record(
            cfg,
            "2026-12-16-v1.1",
            self.name,
            [{"name": "Toy", "item": "arena"}],
            {"tracks": 1},
        )
        assets.reconcile(self.out, {self.name: self.row}, {"2026-12-16-v1.1"})
        self.receipt = dict(
            data_id=self.name,
            asset_id="occ_mock",
            oss_uri=f"oss://test/training/occ/{self.name}/abcdef123456/",
        )

    def test_layout_and_manifest(self):
        from training.occ import assets

        self.assertEqual({p.name for p in self.out.iterdir()}, set(assets.DIRECTORIES))
        self.assertEqual(list((self.out / "datasets").iterdir()), [self.folder])
        with assets.registry(self.out, readonly=True) as rows:
            self.assertIsNone(rows[self.name]["asset_id"])
            self.assertIsNone(rows[self.name]["oss_uri"])
        with self.assertRaises(ValueError):
            assets.reconcile(
                self.out,
                {self.name: dict(self.row, sha256="changed")},
                {"2026-12-16-v1.1"},
            )
        (self.out / "datasets" / "unexpected").mkdir()
        with self.assertRaises(ValueError):
            assets.reconcile(
                self.out, {self.name: self.row}, {"2026-12-16-v1.1"}, verify_only=True
            )

    def test_upload_preview_and_send_are_independent(self):
        from unittest.mock import patch

        from training.occ import assets, publish

        with (
            patch.object(publish, "push", return_value=self.receipt) as upload,
            patch.object(publish, "send", return_value="om_mock") as send,
        ):
            with self.assertRaises(ValueError):
                publish.run(self.root, "send-card", self.name, chat_id="oc_mock")
            upload.assert_not_called()
            send.assert_not_called()
            for _ in range(2):
                self.assertEqual(
                    publish.run(self.root, "upload", self.name), "occ_mock"
                )
            upload.assert_called_once()
            send.assert_not_called()
            content = publish.run(self.root, "card", self.name)["zh_cn"]
            self.assertEqual(content["title"], "[Data Card] " + self.name)
            self.assertEqual(len(content["content"]), 4)
            self.assertEqual(
                content["content"][2][0]["text"],
                "occ数据路径：" + self.receipt["oss_uri"],
            )
            send.assert_not_called()
            for _ in range(2):
                publish.run(self.root, "send-card", self.name, chat_id="oc_mock")
            send.assert_called_once()
            upload.assert_called_once()
            self.assertFalse((self.out / "cards").exists())
            self.assertEqual(list(self.out.rglob("*.md")), [self.folder / "README.md"])
            assets.reconcile(self.out, {self.name: self.row}, {"2026-12-16-v1.1"})
            with assets.registry(self.out, readonly=True) as rows:
                self.assertEqual(rows[self.name]["message_id"], "om_mock")
                self.assertEqual(rows[self.name]["asset_id"], "occ_mock")

    def test_receipt_binding_and_mutation(self):
        from unittest.mock import patch

        from training.occ import publish

        file = self.root / "receipt.json"
        save(file, self.receipt)
        with patch.object(publish, "push") as mock:
            publish.run(self.root, "upload", self.name, receipt=file)
            for bad in [
                dict(self.receipt, asset_id="occ_other"),
                dict(self.receipt, oss_uri="oss://test/other/ab/"),
                dict(self.receipt, data_id="other"),
            ]:
                file.unlink()
                save(file, bad)
                with self.assertRaises(ValueError):
                    publish.run(self.root, "upload", self.name, receipt=file)
            (self.folder / "README.md").write_text("updated")
            with self.assertRaises(ValueError):
                publish.run(self.root, "card", self.name)
            mock.assert_not_called()

    def test_frozen_data_id_collision_before_write(self):
        from unittest.mock import patch

        from training.occ import release

        cfg = {"root": str(self.out)}
        rows = {"2026-12-16-v1": [{"item": "a"}, {"item": "b"}]}
        with (
            patch.dict(release.SOURCES, {"a": {"name": "A-B"}, "b": {"name": "a_b"}}),
            patch.object(release, "load_catalog", return_value=(cfg, rows)),
            patch.object(release, "materialize") as build,
        ):
            with self.assertRaises(ValueError):
                release.run(self.root, "release", 1)
            build.assert_not_called()

    def test_names_and_recipe_scope(self):
        from training.occ.naming import SOURCES, normalize, resolve

        version = "2026-12-23-v2"
        self.assertEqual(
            asset_name(version, "swe_gym"), "swe_gym_verified_2026_12_23_v2"
        )
        self.assertEqual(asset_name(version, "smith"), "swe_smith_python_2026_12_23_v2")
        self.assertEqual(self.name, "arena_human_preference_140k_2026_12_16_v1_1")
        self.assertEqual(normalize(" .Q-A__V 1.1!"), "q_a_v_1_1")
        self.assertEqual(len({asset_name(version, k) for k in SOURCES}), len(SOURCES))
        self.assertGreaterEqual(len(SOURCES), 41)
        with self.assertRaises(ValueError):
            asset_name(version, "unknown_source")
        with self.assertRaises(ValueError):
            resolve({"sources": [{"data_id": self.name, "version": version}]})

    def test_archive_timeout_reconciles_without_second_push(self):
        import subprocess
        from unittest.mock import patch

        from training.occ import publish

        with (
            patch.object(publish, "inspect_archive", return_value={}),
            patch.object(publish, "existing", side_effect=[None, None, self.receipt]),
            patch.object(
                publish, "verify_archive", return_value=self.receipt
            ) as verify_receipt,
            patch.object(
                publish,
                "spx",
                side_effect=subprocess.CalledProcessError(5, "spx", stderr=b"HTTP 504"),
            ) as push,
            patch("time.sleep"),
        ):
            self.assertEqual(publish.push(self.folder, self.row), self.receipt)
            push.assert_called_once()
            verify_receipt.assert_called_once_with({}, self.receipt)

    def test_card_copy_is_independent_of_archive_description(self):
        from training.occ import publish

        row = {**self.row, **self.receipt}
        original = row["description"]
        self.assertEqual(
            publish.card(row)["zh_cn"]["content"][-1][0]["text"], f"介绍：{original}"
        )
        row["card_description"] = "新" * 50
        self.assertEqual(
            publish.card(row)["zh_cn"]["content"][-1][0]["text"], "介绍：" + "新" * 50
        )
        self.assertEqual(row["description"], original)
        for invalid in ("", "新" * 51, "多\n行", None):
            with self.assertRaises(ValueError):
                publish.card({**row, "card_description": invalid})

    def test_transport_contracts_offline(self):
        import json
        from unittest.mock import Mock, patch

        from training.occ import publish

        files = [
            {"path": p.name, "size": p.stat().st_size, "md5": "x"}
            for p in self.folder.iterdir()
        ]
        receipt = dict(
            self.receipt,
            files=files,
            file_count=len(files),
            total_bytes=10,
            content_md5="hash",
        )
        local = dict(receipt, dry_run=True)
        for prior in ([], [receipt]):
            replies = (
                [local, dict(items=prior, count=len(prior))]
                + ([] if prior else [receipt])
                + [receipt]
            )
            with patch(
                "subprocess.run",
                side_effect=[Mock(stdout=json.dumps(d)) for d in replies],
            ) as cmd:
                self.assertEqual(
                    publish.push(self.folder, self.row)["asset_id"],
                    self.receipt["asset_id"],
                )
                actions = [c.args[0][3] for c in cmd.call_args_list]
                self.assertEqual(
                    actions, ["push", "ls"] + ([] if prior else ["push"]) + ["get"]
                )
                self.assertIn("--dry-run", cmd.call_args_list[0].args[0])
        with patch.object(publish, "spx", return_value=dict(receipt, files=[])):
            with self.assertRaises(ValueError):
                publish.verify_archive(local, receipt)
        row = dict(self.row, **self.receipt)
        with (
            patch("http.client.HTTPSConnection") as client,
            patch.dict("os.environ", {"FEISHU_TENANT_ACCESS_TOKEN": "mock"}),
        ):
            response = io.BytesIO(b'{"code":0,"data":{"message_id":"om_fake"}}')
            response.status = 200
            client.return_value.getresponse.return_value = response
            self.assertEqual(
                publish.send(publish.card(row), "oc_fake", "unique"), "om_fake"
            )
            payload = json.loads(client.return_value.request.call_args.kwargs["body"])
            self.assertEqual(payload["msg_type"], "post")
            self.assertEqual(json.loads(payload["content"]), publish.card(row))


class JudgeIntegration(unittest.TestCase):
    def test_redaction(self):
        from training.occ import judge

        ms, tools = chat()
        _, _, row = make_record(ms, tools)
        m = row["messages"]
        m[0]["content"] = "private example user phrase"
        m[1]["reasoning_content"] = (
            "checking private example user phrase\ncontact example@test.invalid"
        )
        m[1]["tool_calls"][0]["function"]["arguments"] = (
            '{"text":"never send arguments"}'
        )
        m[2]["content"] = "never send output"
        a = dict(
            item="toy",
            signals=[dict(turn=1, check="thinking_verbatim_line_loop", tag="thinking")],
            stats={},
            end="assistant",
            stop="stop",
            answer_chars=6,
            compact=[],
            turns=len(m),
        )
        parts = judge.evidence(
            a, dict(checks=["thinking_verbatim_line_loop"], context={}), m
        )
        self.assertEqual(len(parts), 12)
        self.assertNotIn("thinking_verbatim_line_loop", "".join(parts))
        for v in ("private example user phrase", "example@test.invalid", "never send"):
            self.assertNotIn(v, "".join(parts))

    def test_incomplete_verdict_never_releases(self):
        from training.occ import sha
        from training.occ.verdict import binding

        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            (r / "judge").mkdir()
            save(r / "findings.json", {"flagged": 1})
            save(r / "review.json", {"x": {}})
            f = r / "judge/final.json"
            save(
                f,
                {
                    "x": dict(
                        id="x",
                        action="DROP",
                        reasons=["x"],
                        source="judge",
                        vote={"labels": "G"},
                    )
                },
            )
            save(
                r / "judge/report.json",
                dict(
                    upstream=PIN,
                    coverage=1,
                    findings=sha(r / "findings.json"),
                    decisions=sha(f),
                    actions={"DROP": 1},
                ),
            )
            with self.assertRaises(ValueError):
                binding(r)
            f.write_text("{}")
            with self.assertRaises(ValueError):
                binding(r)

    def test_cap_and_prompt_isolation(self):
        from training import post_rollout as post
        from training.occ import verdict as v

        v.budget(v.GAME, 2)
        self.assertEqual(tuple(v.client().PROMPTS), v.QUALITY)
        self.assertEqual(tuple(post.PROMPTS), v.GAME)
        for votes, n in [
            (v.GAME, 3),
            ((), 3),
            ((*v.GAME, "four"), 1),
            (("a", "b", "b", "a"), 0),
        ]:
            with self.assertRaises(ValueError):
                v.budget(votes, n)

    def test_two_round_limit_cache_and_resume(self):
        from unittest.mock import Mock

        from core.quota import QuotaPaused
        from training.occ import verdict as v

        ms, tools = chat()
        row = make_record(ms, tools)[2]
        data = line(row)
        risk = "gateway_fake_summary_style"
        a = dict(
            id="abc",
            item="toy",
            signals=[dict(turn=1, tag="thinking", check=risk)],
            stats={},
            end="assistant",
            stop="stop",
            answer_chars=6,
            compact=[],
            turns=len(ms),
        )
        ctx = dict(checks=[risk], context={})
        keep = {"labels": "N" * 12}
        adverse = {"labels": "G" + "N" * 11}
        unsure = {"labels": "N" * 10 + "GN"}
        focused = {"labels": "NNGNNNNGNNNN"}
        for votes, action in [
            ([keep], "KEEP"),
            ([adverse, focused], "DROP"),
            ([adverse, keep], "PENDING"),
            ([unsure, keep], "KEEP"),
            ([unsure, unsure], "PENDING"),
            ([adverse, unsure], "PENDING"),
            ([ValueError("no valid post-rollout judgment"), keep], "KEEP"),
        ]:
            with self.subTest(action=action), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                path = folder / "source"
                path.write_bytes(data)
                job = (a, ctx, path, 0, len(data), digest(data))
                api = Mock()
                api.classify.side_effect = votes
                result = v.evaluate(job, folder, {}, api, False)
                self.assertEqual(result["action"], action)
                self.assertEqual(v.evaluate(job, folder, {}, api, True), result)
                self.assertEqual(api.classify.call_count, len(votes))
                with self.assertRaises(ValueError):
                    v.evaluate(job, folder, dict(model="other"), api, True)
                if len(votes) == 2:
                    self.assertNotEqual(
                        api.classify.call_args_list[0].args[4],
                        api.classify.call_args_list[1].args[4],
                    )
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "source"
            path.write_bytes(data)
            job = (a, ctx, path, 0, len(data), digest(data))
            api = Mock()
            api.classify.side_effect = [adverse, QuotaPaused(), focused]
            with self.assertRaises(QuotaPaused):
                v.evaluate(job, folder, {}, api, False)
            self.assertEqual(v.evaluate(job, folder, {}, api, False)["action"], "DROP")
            self.assertEqual(
                [k.args[3] for k in api.classify.call_args_list],
                ["context", "focused", "focused"],
            )

    def test_disagreement(self):
        from training.occ.verdict import decide, interpret

        drop = dict(action="DROP", reasons=["multiple_signals"], turns=["T1"])
        self.assertEqual(decide([drop, dict(drop, turns=["T3"])])[0], "PENDING")
        self.assertEqual(decide([drop, dict(action="KEEP")])[0], "PENDING")
        self.assertEqual(decide([dict(action="PENDING"), drop])[0], "DROP")
        with self.assertRaises(ValueError):
            decide([drop, drop, drop])
        self.assertEqual(
            interpret({"labels": "N" * 11 + "G"}, ["x"] * 12, {2})["action"], "PENDING"
        )
        self.assertEqual(
            interpret({"labels": "G" + "N" * 11}, [""] * 12, {2})["action"], "PENDING"
        )


if __name__ == "__main__":
    unittest.main()
