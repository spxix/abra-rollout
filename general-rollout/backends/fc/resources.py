"""One durable batch per repository. Validate the entire deletion set before mutation."""

import base64, json, os, tempfile, time, uuid
from . import api


def require(ok):
    if not ok:
        raise ValueError("resource identity or lifecycle mismatch")


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(json.dumps(data, indent=2).encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def published(acr, rid, tag):
    for delay in (0, 1, 2, 4, 8, 16):
        time.sleep(delay)
        result = acr.tag(rid, tag)
        digest = result.get("digest")
        if digest and digest.startswith("sha256:") and len(digest) == 71:
            return digest
    raise TimeoutError("registry publication")


def create(path, repo, originals):
    acr = api.ACR()
    rid = acr.repository(repo)
    if not path.exists():
        before = api.tags(acr, rid)
        require(all(before.get(k) == v for k, v in originals.items()))
        save(
            path,
            dict(
                batch=uuid.uuid4().hex,
                repo=repo,
                repo_id=rid,
                originals=originals,
                before_tags=before,
                before_templates=api.inventory(),
                started=api.now(),
                items={},
                state="preparing",
            ),
        )
    m = json.loads(path.read_bytes())
    require(
        m["repo_id"] == rid
        and m["originals"] == originals
        and m["state"] in ("preparing", "ready")
    )
    for name, digest in originals.items():
        if name not in m["items"]:
            alias = "abra-" + uuid.uuid4().hex[:24]
            tag = "eval-" + uuid.uuid4().hex
            require(
                tag not in m["before_tags"]
                and acr.tag(rid, tag)["code"] == "IMAGE_NOT_EXIST"
            )
            m["items"][name] = dict(
                batch_id=m["batch"], source=digest, template_alias=alias, tag=tag
            )
            save(path, m)
        r = m["items"][name]
        if r.get("ready"):
            continue
        src = api.registry(acr, repo, digest)
        _, layer = api.capture_layer(src["config"])
        if acr.tag(rid, r["tag"])["code"] == "IMAGE_NOT_EXIST":
            require("derived" not in r)
            api.registry(
                acr,
                repo,
                digest,
                layer=base64.b64encode(layer).decode(),
                dst=f"{api.REGISTRY}/{repo}:{r['tag']}",
            )
        derived = published(acr, rid, r["tag"])
        meta = api.registry(acr, repo, derived)
        require(
            meta["layers"][:-1] == src["layers"]
            and meta["last"] == "sha256:" + api.sha(layer)
            and derived == r.get("derived", derived)
        )
        r.update(derived=derived, layer=api.sha(layer))
        alias = r["template_alias"]
        opts = api.fc_options()
        if "requested" not in r:
            user, token = acr.token()
            template = api.Template().from_image(
                f"{api.REGISTRY}/{repo}@{derived}", username=user, password=token
            )
            r["requested"] = api.now()
            save(path, m)
            info = api.Template.build_in_background(
                template, name=alias, cpu_count=2, memory_mb=8192, **opts
            )
            r.update(template_id=info.template_id, build_id=info.build_id)
        elif "template_id" not in r:
            ((tid, build),) = [
                (k, v["build_id"])
                for k, v in api.inventory().items()
                if alias in v["aliases"]
            ]
            r.update(template_id=tid, build_id=build)
        tid = r["template_id"]
        tag = api.fc_build_tag(r["build_id"])
        require(
            tid not in m["before_templates"]
            and tid not in api.PROTECTED
            and tag
            and tag not in m["before_tags"]
        )
        r["build_tag"] = tag
        save(path, m)
        info = api.BuildInfo(tid, r["build_id"], alias, alias)
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            state = api.Template.get_build_status(info, **opts).status.value
            if state == "ready":
                break
            if state == "error":
                raise RuntimeError("build failed")
            time.sleep(5)
        else:
            raise TimeoutError("template")
        api.private_owned_template(
            r, dict(batch_id=m["batch"], pre_existing_tids=m["before_templates"])
        )
        r["build_digest"] = published(acr, rid, tag)
        require(r["build_digest"])
        r["ready"] = api.now()
        save(path, m)
    m["state"] = "ready"
    save(path, m)
    return m


def candidates(m, templates, tags, live, pending, graded):
    require(graded and not pending and m["state"] in ("ready", "retiring", "retired"))
    require(set(m["items"]) == set(m["originals"]) and m["items"])
    require(all(tags.get(k) == v for k, v in m["before_tags"].items()))
    seen = set()
    todo = []
    for name, r in m["items"].items():
        tid = r["template_id"]
        require(
            r["batch_id"] == m["batch"]
            and r["source"] == m["originals"][name]
            and r["ready"]
        )
        require(
            tid not in api.PROTECTED
            and tid not in m["before_templates"]
            and tid not in live.values()
        )
        require(r["build_tag"] == api.fc_build_tag(r["build_id"]))
        for kind, key, digest in (
            ("template", tid, None),
            ("tag", r["tag"], r["derived"]),
            ("tag", r["build_tag"], r["build_digest"]),
        ):
            require(key and key not in seen)
            seen.add(key)
            if kind == "tag":
                require(key not in m["before_tags"] and digest)
            current = templates if kind == "template" else tags
            if key not in current:
                require(key in m.get("deleting", []))
                continue
            if kind == "template":
                t = current[key]
                require(
                    t["public"] is False
                    and t["build_id"] == r["build_id"]
                    and r["template_alias"] in t["aliases"]
                )
            else:
                require(current[key] == digest)
            todo.append((kind, key))
    return todo
