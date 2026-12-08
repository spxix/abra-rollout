"""Submission and sealing contracts derived from frozen suite.Experiment.
Reserve before asynchronous transport. The scheduler verifies pilot admission.
"""

import suite as legacy
import model_config
import re
import subprocess
import tempfile
import uuid

from suite import (
    FC,
    Experiment,
    abra_json,
    encoded,
    fc_run,
    now,
    probe,
    read,
    save,
    sha,
    templates,
)

from service import transport_model, verify_body


class Runner(Experiment):
    @classmethod
    def configured(cls, out, order, limit, spec, service, model):
        return cls(out, order, limit, None, public=(spec, service, model))

    def __init__(self, out, order, limit, env, *, public=None):
        if public is None:
            super().__init__(out, order, limit, env)
            return
        spec, service, model = public
        self.models, config = model_config.load(spec, service, model)
        self.service = service
        self.model = config["model"]
        self.provider = self.models["providers"][service]
        self.out, self.limit = out, limit
        self.ids, self.meta = legacy.catalog(order)
        self.owner = {c: b for b, ids in self.ids.items() for c in ids}
        self.base = read(legacy.RELEASE / "receipt.json")
        self.private = legacy.PRIVATE / "experiments" / sha(str(out).encode())
        self.policy = legacy.recovery.schedule_policy()
        self.checked = set()
        judge = dict(
            service=probe.SERVICE, model=probe.MODEL, effort="medium", temperature=0
        )
        if set(order) & {"aa", "hle"}:
            jp = probe.model_config(probe.SERVICE, probe.MODEL)["providers"][
                probe.SERVICE
            ]
            judge["endpoint_sha256"] = sha(jp["baseUrl"].encode())
            judge["settings_sha256"] = sha(
                encoded({k: v for k, v in jp.items() if k != "apiKey"})
            )
        self.identity = dict(
            output=str(out),
            order=order,
            concurrency=limit,
            service=service,
            model=self.model,
            configuration=config,
            endpoint_sha256=config["endpoint_sha256"],
            judge=judge,
            inputs=legacy.controls(order),
            scripts={p.name: sha(p.read_bytes()) for p in legacy.HERE.glob("*.py")},
            private_reference_sha256={
                b: sha((legacy.PRIVATE / b / "references.json").read_bytes())
                for b in sorted({m["benchmark"] for m in self.meta.values()})
            },
        )

    def protect(self, root):
        """Add previous batches to the pre-existing inventory, never to deletion candidates."""
        self.prior = {}
        files = {}
        live = templates.inventory()
        seen = set()
        for b in sorted(FC):
            path = root / b / "templates.json"
            if not path.exists():
                continue
            ledger = read(path)
            if ledger["status"] == "retired":
                continue
            if ledger["status"] != "ready":
                raise ValueError("Unsettled prior template inventory")
            files[str(path.relative_to(probe.ROOT))] = sha(path.read_bytes())
            for item in ledger["items"]:
                tid = item["template_id"]
                obj = live[tid]
                if (
                    tid in seen
                    or obj["public"]
                    or obj["build_id"] != item["build_id"]
                    or item["template_alias"] not in obj["aliases"]
                ):
                    raise ValueError("Prior template identity changed")
                seen.add(tid)
            self.prior[b] = ledger
        self.identity["protected_ledgers"] = files
        self.identity["protected_root"] = str(root.relative_to(probe.ROOT))

    def protected(self, folder):
        return super().protected(folder) | {
            item["template_id"]
            for ledger in getattr(self, "prior", {}).values()
            for item in ledger["items"]
        }

    def scope(self, folder):
        repo, originals, selected = super().scope(folder)
        prior = getattr(self, "prior", {}).get(folder.name)
        if not prior:
            return repo, originals, selected
        if prior["repo"] != repo or prior["original_digests"] != originals:
            raise ValueError("Prior repository or source digests changed")
        keep = dict(originals)
        for item in prior["items"]:
            for tag, digest in (
                ("tag", "derived_digest"),
                ("fc_build_tag", "fc_build_digest"),
            ):
                if item[tag] in keep:
                    raise ValueError("Protected tag collision")
                keep[item[tag]] = item[digest]
        return repo, keep, selected

    def use_model_proof(self, folder, fc_folder=None):
        if self.ids.keys() & FC and not fc_folder:
            raise ValueError("FC export and recovery proof required")
        receipt = folder / "receipt.json"
        verified = folder / "verified.json"
        r, proof = read(receipt), read(verified)
        if "configuration" in self.identity and (
            r.get("configuration") != self.identity["configuration"]
            or r["model"] != self.model
        ):
            raise ValueError("Probe configuration differs from selected public model")
        model = r["model"]
        commit = r["commit"]
        if not (
            proof["passed"] is True
            and proof["receipt_sha256"] == sha(receipt.read_bytes())
            and proof["run_id"] == r["run_id"]
            and re.fullmatch("[a-f0-9]{40}", commit)
            and proof["commit"] == proof["oci"]["revision"] == commit
            and r["submission"]["commit"] == commit
            and r["submission"]["buildFlags"] == self.base["submission"]["buildFlags"]
            and r["endpoint_sha256"] == self.identity["endpoint_sha256"]
            and all(model.get(k) == v for k, v in self.model.items() if k != "compat")
            and all(
                model.get("compat", {}).get(k) == v
                for k, v in self.model.get("compat", {}).items()
            )
        ):
            raise ValueError("Model proof does not match the configured experiment")
        if "configuration" not in self.identity:
            self.model = model
            self.provider["models"] = [transport_model(model)]
        self.base = dict(
            self.base,
            commit=commit,
            submission=dict(self.base["submission"], commit=commit),
        )
        self.runtime = proof
        self.identity.update(
            model=model,
            commit=commit,
            image=proof["image"],
            model_proof=dict(
                folder=str(folder.relative_to(probe.ROOT)),
                receipt_sha256=proof["receipt_sha256"],
                verified_sha256=sha(verified.read_bytes()),
            ),
        )

        if "configuration" in self.identity and not proof.get("installed", {}).get(
            "verified"
        ):
            raise ValueError("Missing installed model readback")
        if fc_folder:
            file = fc_folder / "verified.json"
            fc = read(file)
            if not (
                fc["passed"]
                and fc["configuration"] == self.identity["configuration"]
                and fc["commit"] == commit
                and fc["image"] == proof["image"]
                and fc["termination_http"] == 404
            ):
                raise ValueError("FC validation identity mismatch")
            for name, digest in fc["files"].items():
                path = (fc_folder / name).resolve()
                if (
                    not path.is_relative_to(fc_folder)
                    or sha(path.read_bytes()) != digest
                ):
                    raise ValueError("FC validation evidence changed")
            for kind in ("patch", "world"):
                for suffix in ("success", "retain"):
                    name = f"drill/export-{kind}-{suffix}/verified.json"
                    v = read(fc_folder / name)
                    if not (
                        name in fc["files"]
                        and v["passed"]
                        and v["commit"] == commit
                        and v["kind"] == kind
                        and v["inject"] == (suffix == "retain")
                        and v["termination_http"] == 404
                    ):
                        raise ValueError("Missing export recovery evidence")
            record = read(fc_folder / "smoke/wave-001/receipt.json")
            if (
                "smoke/wave-001/receipt.json" not in fc["files"]
                or record["run_id"] != fc["run_id"]
                or record["configuration"] != fc["configuration"]
            ):
                raise ValueError("Wrong FC receipt")
            (cid,) = record["case_ids"]
            answer = "smoke/answers/" + cid + ".json"
            export = "smoke/exports/" + fc["run_id"] + "/" + cid + ".json"
            if not {answer, export} <= fc["files"].keys():
                raise ValueError("Missing FC archive evidence")
            result = read(fc_folder / answer)
            if not (
                result["run_id"] == fc["run_id"]
                and result["session_id"] == fc["session_id"]
                and result["task_id"] == fc["task_id"]
                and result["termination_http"] == 404
                and result["original_export_ok"]
                and read(fc_folder / export)["archive_verified"]
                and fc["audit"]["installed"] == proof["installed"]
            ):
                raise ValueError("FC archive or installed configuration mismatch")
            self.fc_runtime = fc
            self.identity["fc_proof"] = dict(
                folder=str(fc_folder.relative_to(probe.ROOT)),
                verified_sha256=sha(file.read_bytes()),
            )

    def profile(self, r):
        if "model_proof" in self.identity and r["run_id"] not in self.checked:
            profile = abra_json("profile", "--run", r["run_id"], "--json")
            (entry,) = [
                x
                for x in profile["agentConfig"]["harnessSettings"]["models"]
                if x["id"] == self.model["id"]
            ]
            if "configuration" in self.identity:
                model_config.check_entry(self.identity["configuration"], entry)
                agent = profile["agentConfig"]
                assert profile["image"] == r["image"] == self.runtime["image"]
                assert agent["model"]["id"] == self.model["id"]
                assert agent["model"]["baseUrl"] == self.provider["baseUrl"]
                for k, fields in self.base["submission"]["config"][
                    "agentConfig"
                ].items():
                    assert all(
                        (agent.get(k) or {}).get(n) is None
                        for n in fields
                        if n != "E2B_SANDBOX_API_KEY"
                    )
                envs = [
                    agent.get("env") or {},
                    agent.get("secretEnv") or {},
                    profile.get("startupEnv") or {},
                ]
                assert any(
                    e.get("ABRA_GENERAL_IMAGE_MODEL") == self.model["id"] for e in envs
                )
                assert any(e.get("ABRA_GENERAL_REQUEST_AUDIT") == "1" for e in envs)
                assert (
                    any(e.get("E2B_SANDBOX_API_KEY") for e in envs)
                    == r["fc_key_present"]
                )
                self.checked.add(r["run_id"])
                return
            verify_body(self.model, entry)
            if any(
                entry.get("compat", {}).get(k) != v
                for k, v in self.model["compat"].items()
            ):
                raise ValueError("Effective model compatibility settings changed")
        super().profile(r)

    def reserve(self, b, ids, history):
        known = {r["run_id"] for r in history}
        if set(probe.active_runs()) - known:
            raise ValueError("Unexpected Run")
        uploads, hashes, n, timeout = self.attachments(b, ids)
        assert list(hashes) == ids and 0 < n <= self.limit
        profile = abra_json("profile", "--json")
        clear = {
            k: dict.fromkeys(profile["agentConfig"][k]) for k in ("env", "secretEnv")
        }
        assert clear == self.base["submission"]["config"][
            "agentConfig"
        ] and not profile.get("startupEnv")
        payload = dict(
            self.base["submission"],
            cases=uploads,
            concurrency=n,
            episodeTimeoutS=timeout,
            deadlineS=timeout + 3600,
        )
        payload["env"] = model_config.environment(
            self.models, self.service, audit="configuration" in self.identity
        )
        if b in FC:
            payload["env"]["E2B_SANDBOX_API_KEY"] = fc_run.secret("direct-e2b.key")
        data = encoded(payload)
        rid = str(uuid.uuid4())
        dest = self.out / "runs" / ("%06d" % (len(history) + 1))
        receipt = dict(
            run_id=rid,
            prepared_at=now(),
            benchmark=b,
            case_ids=ids,
            inputs=hashes,
            service=self.service,
            model=self.model,
            commit=self.base["commit"],
            image=self.runtime["image"],
            template_revision=profile["revision"],
            concurrency=n,
            fc_key_present=b in FC,
            episode_timeout_s=timeout,
            payload_sha256=sha(data),
        )
        return dest, receipt, data

    @staticmethod
    def send(dest, rid, data):
        with tempfile.TemporaryFile(dir="/dev/shm") as stream:
            stream.write(data)
            stream.seek(0)
            result = subprocess.run(
                ["abra", "submit", rid, f"/proc/self/fd/{stream.fileno()}"],
                pass_fds=(stream.fileno(),),
                capture_output=True,
                timeout=900,
            )
        if result.returncode or result.stdout.decode().strip() != rid:
            raise RuntimeError("Submission unconfirmed")
        save(dest / "accepted.json", dict(run_id=rid, accepted_at=now()), True)

    def seal(self):
        if probe.active_runs() or (
            self.ids.keys() & FC
            and (
                templates.live_sandboxes()
                or set(templates.inventory()) != set(templates.PROTECTED)
            )
        ):
            raise ValueError("Unsettled inventory")
        summaries = {b: read(self.out / b / "summary.json") for b in self.ids}
        for b in self.ids.keys() & FC:
            assert read(self.out / b / "templates.json")["status"] == "retired"
        save(self.out / "results.json", summaries, True)
        files = [
            self.out / "experiment.json",
            self.out / "results.json",
            *self.out.glob("runs/*/receipt.json"),
            *self.out.glob("runs/*/cancellation.json"),
            *self.out.glob("*/results.json"),
            *self.out.glob("*/summary.json"),
            *self.out.glob("*/templates.json"),
            *self.out.glob("*/excluded.json"),
            *self.out.glob("*/scores/*.json"),
            *self.out.glob("*/exports/*/*.json"),
            *self.out.glob("*/initialization/*/*.json"),
            *self.out.glob("*/retry/*/*.json"),
            *self.out.glob("*/failures/*/*.json"),
            *self.out.glob("*/shutdown/*.json"),
            *self.out.glob("*/replays/**/grade.json"),
            *self.out.glob("*/**/sandbox.json"),
            *self.out.glob("operations/decisions/*.json"),
            *self.out.glob("operations/audit/*.json"),
            *self.out.glob("operations/denials/*.json"),
        ]
        lines = [
            sha(p.read_bytes()) + "  " + str(p.relative_to(self.out))
            for p in sorted(files)
        ]
        save(self.out / "checksums.sha256", ("\n".join(lines) + "\n").encode(), True)
        save(
            self.out / "complete.json",
            dict(
                at=now(),
                manifest_sha256=sha((self.out / "checksums.sha256").read_bytes()),
                results_sha256=sha((self.out / "results.json").read_bytes()),
            ),
            True,
        )
        self.verify_complete()
