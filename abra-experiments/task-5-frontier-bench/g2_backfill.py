"""Isolated backfill runner for the 2 excluded DeepSWE v1.1 tasks."""
import argparse
import base64
import inspect
import io
import json
import os
import re
import shlex
import sys
import tarfile
import threading
import time
import tomllib
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from e2b import Template
from e2b.template.types import BuildInfo

import probe  # noqa: F401 - initializes sys.path for task-3/task-4 helpers
from probe import (HERE, PRIVATE, abra_json, account, active_runs, encoded,
                   now, read, save, sha)
from cloud import capture_layer, live_tag
from deep import (DATA, FORMAL, G2, RELEASE, REPO, SKIP, SOURCE, locked,
                  retained, sources, tags)
from fc_inventory import inventory, live_sandboxes
from fc_replay import (environment, instance, pull, put, restore_path,
                       restricted, run as fc_exec, stop_owned)
from fc_run import (archive_sample, attachments, budget_terminal,
                    extra_sample, launch, profile, rejected_tools,
                    remote_files)
from g1_sources import get, store_private
from runtime import PROTECTED, ssh
from sync_and_build import (ACR, REGISTRY, fc, fc_build_tag, fc_options,
                            private_owned_template, retain_source, skopeo)
from templates import await_digest, gone, push_capture, remote_metadata

BACKFILL_IDS = ('bandit-interprocedural-taint-checks', 'pwntools-tube-multiplexing')
BATCH_DIR = FORMAL / 'backfill-2'


def checked_backfill(cid, name):
    if cid not in BACKFILL_IDS:
        raise ValueError('Not a backfill task: ' + cid)
    path = DATA / cid / name
    digest = sources()['files']['tasks/' + cid + '/' + name]
    data = path.read_bytes()
    if path.is_symlink() or sha(data) != digest:
        raise ValueError('Source file mismatch: ' + cid + '/' + name)
    return data


def config_backfill(cid):
    return tomllib.loads(checked_backfill(cid, 'task.toml').decode())


def freeze():
    meta = sources()
    expected = {n for n in meta['files']
                if n.startswith('tasks/') and n.split('/')[1] in BACKFILL_IDS}
    if any(not (DATA.parent / n).is_file() for n in expected):
        print('Fetching DeepSWE release tarball...', flush=True)
        blob = get('https://codeload.github.com/datacurve-ai/deep-swe/tar.gz/' + meta['revision']).content
        if sha(blob) != meta['archive_sha256']:
            raise ValueError('Release archive hash mismatch')
        with tarfile.open(fileobj=io.BytesIO(blob)) as archive:
            for entry in archive:
                name = entry.name.partition('/')[2]
                if name not in expected:
                    continue
                if not entry.isfile():
                    raise ValueError('Unexpected non-file entry: ' + name)
                data = archive.extractfile(entry).read()
                if sha(data) != meta['files'][name]:
                    raise ValueError('Release member mismatch: ' + name)
                store_private(DATA.parent / name, data)
    for name in sorted(expected):
        _, cid, filename = name.split('/', 2)
        checked_backfill(cid, filename)
    rows = {}
    for cid in BACKFILL_IDS:
        task = config_backfill(cid)
        env = task['environment']
        base = task['metadata']['base_commit_hash']
        assert task['metadata']['task_id'] == cid and re.fullmatch('[a-f0-9]{7,40}', base)
        assert (env['cpus'], env['memory_mb'], env['storage_mb']) == (2, 8192, 20480)
        assert task['agent']['network_mode'] == task['verifier']['network_mode'] == 'no-network'
        assert task['agent']['timeout_sec'] == 10800 and task['verifier']['timeout_sec'] == 1800
        assert 'git diff --binary ' + base + ' HEAD' in task['verifier']['collect'][0]['command']
        assert env['docker_image'] == SOURCE + ':' + task['metadata']['ext_id'] + '-v1.1'
        mpath = PRIVATE / 'deep_swe' / 'manifests' / (cid + '.json')
        ref = env['docker_image']
        if mpath.exists():
            item = read(mpath)
            assert item['source'] == ref
        else:
            raw = skopeo('--raw', 'docker://' + ref)
            manifest = json.loads(raw)
            if 'manifests' in manifest:
                digest, = [x['digest'] for x in manifest['manifests']
                           if x.get('platform', {}).get('os') == 'linux'
                           and x['platform'].get('architecture') == 'amd64']
                raw = skopeo('--raw', 'docker://' + SOURCE + '@' + digest)
                assert 'sha256:' + sha(raw) == digest
                manifest = json.loads(raw)
            digest = 'sha256:' + sha(raw)
            cfg = json.loads(skopeo('--config', 'docker://' + SOURCE + '@' + digest))
            assert (cfg['os'], cfg['architecture']) == ('linux', 'amd64')
            item = dict(source=ref, digest=digest, platform='linux/amd64',
                        cwd=cfg['config'].get('WorkingDir'),
                        compressed_bytes=sum(x['size'] for x in manifest['layers']))
            store_private(mpath, json.dumps(item).encode())
            print('pinned', cid, digest, flush=True)
        rows[cid] = item
    save(BATCH_DIR / 'images.json', rows, True)
    print('freeze complete:', list(rows), flush=True)


def all_originals():
    keep = dict(retained())
    backfill_imgs = read(BATCH_DIR / 'images.json')
    for cid in BACKFILL_IDS:
        keep[cid] = backfill_imgs[cid]['digest']
    assert len(keep) == 113
    return keep


def retain():
    account()
    if active_runs() or live_sandboxes() or set(inventory()) != PROTECTED:
        raise RuntimeError('Environment not idle before image retain')
    keep = all_originals()
    backfill_digests = {cid: keep[cid] for cid in BACKFILL_IDS}
    receipt_path = BATCH_DIR / 'import' / 'receipt.json'
    if not receipt_path.exists():
        save(receipt_path, dict(id=str(uuid.uuid4()), prepared_at=now(),
                                repo=REPO, backfill=backfill_digests), True)
    acr = ACR()
    rid = acr.repository(create=False, repo=REPO)
    existing = tags(acr, rid)
    for k, v in existing.items():
        if keep.get(k) != v:
            raise ValueError('Unexpected tag or digest in ACR: ' + k)
    for cid in BACKFILL_IDS:
        expected = backfill_digests[cid]
        for attempt in range(3):
            seen = acr.tag(rid, cid)
            if seen == {'code': 'success', 'digest': expected}:
                break
            if seen['code'] != 'IMAGE_NOT_EXIST':
                raise ValueError('Tag conflict for ' + cid)
            print('Importing', cid, expected, 'attempt', attempt + 1, flush=True)
            retain_source(expected, cid, acr.token(), source=SOURCE, repo=REPO)
            for delay in (1, 2, 4, 8):
                if acr.tag(rid, cid).get('digest') == expected:
                    break
                time.sleep(delay)
        if acr.tag(rid, cid).get('digest') != expected:
            raise RuntimeError('Missing imported tag ' + cid)
        print('retained', cid, expected, flush=True)
    final_tags = tags(acr, rid)
    assert final_tags == keep, f'Expected 113 tags, got {len(final_tags)}'
    save(BATCH_DIR / 'import' / 'verified.json',
         dict(repository_id=rid, verified=backfill_digests, total_retained=len(final_tags), observed_at=now()), True)
    print('retain complete: 113/113 tags verified in', REPO, flush=True)


def build():
    account()
    keep = all_originals()
    acr = ACR()
    rid = acr.repository(repo=REPO)
    path = BATCH_DIR / 'templates.json'
    if not path.exists():
        before = inventory()
        actual = tags(acr, rid)
        if active_runs() or live_sandboxes() or set(before) != PROTECTED or actual != keep:
            raise ValueError('Unexpected starting inventory before template build')
        manifest = dict(batch_id='f5-bf-' + uuid.uuid4().hex[:10], repo_id=rid, repo=REPO,
                        requested_instances=list(BACKFILL_IDS), pre_existing_tids=sorted(before),
                        pre_existing_tags=sorted(keep), original_digests=keep,
                        started_at=now(), status='preparing', items=[])
        save(path, manifest, True)
    m = read(path)
    if m['status'] == 'ready':
        print('templates already ready', flush=True)
        return
    if m['status'] != 'preparing':
        raise ValueError('Unexpected template manifest status: ' + m['status'])
    batch = m['batch_id']
    guard = threading.Lock()
    rows = {r['instance_id']: r for r in m['items']}

    def update(row, **fields):
        with guard:
            row.update(fields)
            rows[row['instance_id']] = row
            m['items'] = [rows[k] for k in BACKFILL_IDS if k in rows]
            save(path, m)

    def prepare(cid):
        if rows.get(cid, {}).get('fc_build_digest'):
            return
        client = ACR()
        digest = keep[cid]
        publication = batch + '-' + str(BACKFILL_IDS.index(cid) + 1)
        tag = 'v2r1-' + digest[7:19] + '-' + publication
        auth = client.token()
        src = remote_metadata(REPO, digest, auth)
        cwd, layer = capture_layer(src['config'])
        if len(layer) != 10240:
            raise ValueError('Unexpected capture layer size')
        row = rows.get(cid)
        if row is None:
            prior = live_tag(client, rid, tag)
            if prior['code'] != 'IMAGE_NOT_EXIST':
                raise ValueError('Existing derived tag: ' + tag)
            row = dict(batch_id=publication, repo_id=rid, instance_id=cid, source_digest=digest,
                       tag=tag, cwd=cwd, tag_before=prior, layer_sha256=sha(layer),
                       template_alias='abra-' + uuid.uuid4().hex[:24])
            update(row, push_requested_at=now())
        if live_tag(client, rid, tag)['code'] == 'IMAGE_NOT_EXIST':
            push_capture(REPO, digest, tag, layer, auth)
        derived = await_digest(client, rid, tag)
        details = remote_metadata(REPO, derived, auth)
        if details['layers'][:-1] != src['layers'] or details['last_diff_id'] != 'sha256:' + sha(layer):
            raise ValueError('Unexpected derived image')
        update(row, derived_digest=derived)
        opts = fc_options()
        alias = row['template_alias']
        if not row.get('template_requested_at'):
            template = Template().from_image(f'{REGISTRY}/{REPO}@{derived}', username=auth[0], password=auth[1])
            update(row, template_requested_at=now())
            info = Template.build_in_background(template, name=alias, cpu_count=2, memory_mb=8192, **opts)
            update(row, template_id=info.template_id, build_id=info.build_id, fc_build_tag=fc_build_tag(info.build_id))
        else:
            if not row.get('template_id'):
                match, = [(tid, v['build_id']) for tid, v in inventory().items() if alias in v['aliases']]
                update(row, template_id=match[0], build_id=match[1], fc_build_tag=fc_build_tag(match[1]))
            info = BuildInfo(row['template_id'], row['build_id'], alias, alias)
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            status = Template.get_build_status(info, **opts).status.value
            if status == 'ready':
                break
            if status == 'error':
                raise RuntimeError('Template build failed for ' + cid)
            time.sleep(5)
        else:
            raise RuntimeError('Template build deadline for ' + cid)
        auto = row['fc_build_tag']
        if not auto or auto in keep:
            raise ValueError('Unexpected FC writeback tag')
        update(row, private_confirmed_at=private_owned_template(row, dict(m, batch_id=publication)),
               fc_build_digest=await_digest(client, rid, auto))
        print('template ready', cid, row['template_id'], flush=True)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(prepare, BACKFILL_IDS))
    m.update(status='ready', ready_at=now())
    save(path, m)
    print('build complete', flush=True)


def submit():
    account()
    m = read(BATCH_DIR / 'templates.json')
    if m['status'] != 'ready':
        raise ValueError('Templates not ready')
    tids = {x['instance_id']: x['template_id'] for x in m['items']}
    assert set(tids) == set(BACKFILL_IDS)
    live = inventory()
    if set(live) != PROTECTED | set(tids.values()):
        raise ValueError('Unexpected live template inventory')
    if not (BATCH_DIR / 'receipt.json').exists():
        if active_runs() or live_sandboxes():
            raise ValueError('Unexpected active runs or sandboxes')
    rows = []
    for cid in BACKFILL_IDS:
        task = config_backfill(cid)
        opts = dict(artifact_mode='git_patch', patch_source='committed', max_steps=500,
                    timeout_sec=task['agent']['timeout_sec'], tools=['read', 'bash', 'edit', 'write'])
        data = {'instruction.md': checked_backfill(cid, 'instruction.md')}
        rows.append((cid, tids[cid], (opts, data)))
    uploads, hashes, n, timeout = attachments(BATCH_DIR, rows, len(rows), 12000)
    rid = launch(BATCH_DIR, m['batch_id'], uploads, hashes, n, timeout, release=RELEASE)
    print('submitted run_id:', rid, flush=True)
    return rid


def wait():
    record = read(BATCH_DIR / 'receipt.json')
    rid = record['run_id']
    while True:
        st = abra_json('status', rid, '--json')
        status = st['status']
        states = {r['id']: r.get('state') for r in st.get('result') or []}
        print(now(), rid, status, states, flush=True)
        if status in ('COMPLETED', 'FAILED', 'TIMED_OUT'):
            return st
        time.sleep(30)


def collect():
    record = read(BATCH_DIR / 'receipt.json')
    st = abra_json('status', record['run_id'], '--json')
    if st['status'] not in ('COMPLETED', 'FAILED', 'TIMED_OUT'):
        raise RuntimeError('Run still active: ' + st['status'])
    profile(record)
    rows = st['result']
    assert len(rows) == len(BACKFILL_IDS) and {r['id'] for r in rows} == set(BACKFILL_IDS)
    answers = []
    for row in rows:
        cid = row['id']
        path = BATCH_DIR / 'answers' / (cid + '.json')
        dest = restricted(BATCH_DIR) / cid
        if path.exists():
            old = read(path)
            assert (old['run_id'], old['session_id'], old['task_id']) == (record['run_id'], row['sessionId'], row['taskId'])
            for name, digest in old['files'].items():
                assert sha((dest / name).read_bytes()) == digest
            answers.append(old)
            continue
        archive_start = time.monotonic()
        code = '\n'.join(inspect.getsource(fn) for fn in (archive_sample, extra_sample, rejected_tools, remote_files)) + '\nremote_files()'
        payload = encoded({k: row[k] for k in ('sessionId', 'taskId', 'executionId') if row.get(k)})
        data = json.loads(ssh('python3 -c ' + shlex.quote(code), payload, timeout=480))
        r, t, x = data['receipt'], data['trace'], data['extra']
        spec = read(dest / 'inputs/task_spec.json')
        frozen = record['inputs'][cid]
        assert {p.name: sha(p.read_bytes()) for p in (dest / 'inputs').iterdir()} == frozen
        assert all(frozen.get(k) == v for k, v in t['input_sha256'].items())
        assert r['instance_id'] == cid and spec['prompt_sha256'] == frozen['instruction.md']
        assert row['image'] == record['image'] and row['sample'] == 1
        assert r['uid'] == 1001 and r['status'] == 'finished' and r['execution_env'] == 'fc'
        for key in ('instance_id', 'template_id', 'artifact_mode', 'prompt_sha256', 'system_prompt_sha256', 'timeout_sec', 'max_steps'):
            assert r.get(key) == spec.get(key)
        assert t['user_hashes'] == [spec['prompt_sha256']] and t['root_journals'] == 1 and not t['has_final_answer_forks']
        assert t['model_ids'] == [record['model']['id']] and x['thinking_levels'] == ['max']
        assert set(r['active_tools']) == set(spec['tools'])
        assert sum(v for k, v in t['tools'].items() if k not in spec['tools']) == 0
        assert 0 < r['steps'] <= spec['max_steps']
        length = 'length' in t['stop_reasons'] or r.get('stop_reason') in ('length', 'max_tokens') or x['puck_stop'] in ('length', 'max_tokens')
        files = {k: base64.b64decode(v, validate=True) for k, v in data['files'].items()}
        assert r['base_sha'].startswith(config_backfill(cid)['metadata']['base_commit_hash']) and r['export_ok']
        required = {'model.patch': 'patch', 'worktree.patch': 'worktree'}
        assert set(files) == set(required)
        for name, key in required.items():
            assert sha(files[name]) == r[key + '_sha256'] and len(files[name]) == r[key + '_bytes']
        for name, blob in files.items():
            store_private(dest / name, blob)
        stats = row.get('stats') or {}
        diag = r['initialization']
        attempts = r['creation_attempts']
        assert not diag['failed_stage'] and r['image_path_sha256']
        assert attempts[-1]['outcome'] == 'reconnected' or (attempts[-1]['outcome'] == 'created' and diag['create']['http'] == 201)
        assert attempts[-1]['sandbox_id'] == r['sandbox_id']
        result = dict(
            id=cid, run_id=record['run_id'], session_id=row['sessionId'], task_id=row['taskId'], sample=1,
            template_id=r['template_id'], sandbox_id=r['sandbox_id'], termination_http=gone(r['sandbox_id']),
            kill_ack=r.get('kill_ok'), archived_input_hashes=sorted(t['input_sha256']), base_sha=r.get('base_sha'),
            length=length, steps=r['steps'], step_limit=r.get('step_limit_reached'), timeout=r.get('budget_exhausted'),
            tool_calls={k: v for k, v in t['tools'].items() if k in spec['tools']}, rejected_tools=0,
            run_ms=stats.get('runMs'), provider_errors=(stats.get('model') or {}).get('errors'),
            transport_warning=bool(x['infra_cause']), input_tokens=(stats.get('model') or {}).get('inputTokens'),
            output_tokens=(stats.get('model') or {}).get('outputTokens'),
            files={k: sha(v) for k, v in files.items()},
            creation_attempts=attempts, creation_id=r['creation_id'],
            kill_started_ms=r.get('kill_started_ms'), kill_finished_ms=r.get('kill_finished_ms'),
            initialization=diag, image_path_sha256=r['image_path_sha256'],
            platform_state=row['state'], budget_terminal=budget_terminal(row, spec, r),
            archived_at=now(), archive_ms=round(1000 * (time.monotonic() - archive_start)),
            outer_retries=0,
        )
        save(path, result, True)
        answers.append(result)
        print('archived', cid, 'steps=', r['steps'], 'patch_bytes=', len(files['model.patch']), flush=True)
    return answers


def grade_reward(cid, reward):
    cfg = json.loads(checked_backfill(cid, 'tests/config.json'))
    summary = {k: reward[k] for k in ('reward', 'partial', 'f2p_total', 'f2p_passed', 'p2p_total', 'p2p_passed')}
    ok = True
    for key in ('f2p', 'p2p'):
        n, p = summary[key + '_total'], summary[key + '_passed']
        if n != len(cfg[key + '_node_ids']) or not 0 <= p <= n:
            raise ValueError('Invalid verifier totals')
        ok &= n == p
    failed = bool(reward.get('apply_failed'))
    if summary['reward'] != int(ok and not failed) or not 0 <= summary['partial'] <= 1:
        raise ValueError('Invalid verifier result')
    return dict(**summary, apply_failed=failed)


def grade():
    answers = [read(BATCH_DIR / 'answers' / (cid + '.json')) for cid in BACKFILL_IDS]
    results = []
    for item in answers:
        cid = item['id']
        patch = (restricted(BATCH_DIR) / cid / 'model.patch').read_bytes()
        assert sha(patch) == item['files']['model.patch']
        folder = BATCH_DIR / 'replays' / cid
        dest = folder / 'grade.json'
        if dest.exists():
            res = read(dest)
            ledger = read(folder / 'sandbox.json')
            assert ledger.get('termination_http') == 404
        elif (folder / 'sandbox.json').exists() and (folder / 'testing.json').exists():
            ledger = read(folder / 'sandbox.json')
            testing = read(folder / 'testing.json')
            assert ledger.get('termination_http') == 404
            stdout_path = restricted(folder) / 'test-stdout.txt'
            stdout_bytes = stdout_path.read_bytes()
            assert b'Terminated' in stdout_bytes, 'Expected timeout termination marker in test-stdout.txt'
            hashes = {}
            for name in ('reward.txt', 'run.log', 'test-stdout.txt'):
                p = restricted(folder) / name
                if p.is_file():
                    hashes[name] = sha(p.read_bytes())
            cfg = json.loads(checked_backfill(cid, 'tests/config.json'))
            res = dict(
                reward=0, partial=0.0,
                f2p_total=len(cfg['f2p_node_ids']), f2p_passed=0,
                p2p_total=len(cfg['p2p_node_ids']), p2p_passed=0,
                apply_failed=False, tests_timeout=True, verifier_exit_code=124,
                image_path_sha256=testing['image_path_sha256'],
                sandbox_id=ledger['sandbox_id'], attempt=0,
                id=cid, base_sha=item['base_sha'], patch_sha256=sha(patch), files=hashes,
            )
            save(dest, res, True)
        else:
            save(folder / 'input.json', dict(id=cid, base_sha=item['base_sha'],
                                             patch_sha256=sha(patch), template_id=item['template_id']), True)
            with instance(folder, item['template_id']) as box:
                env = environment(box)
                path_digest = restore_path(box, env)
                full = fc_exec(box, 'git rev-parse HEAD', env)
                expected_base = config_backfill(cid)['metadata']['base_commit_hash']
                assert full == item['base_sha'] and full.startswith(expected_base)
                fc_exec(box, 'test ! -e /tests && test ! -e /solution && git diff --cached --quiet HEAD', env)
                diff = fc_exec(box, 'set -o pipefail; git diff --binary HEAD | sha256sum | cut -d" " -f1', env)
                if diff != sha(b''):
                    print('NOTE: initial worktree diff present for', cid, diff, flush=True)
                fc_exec(box, 'mkdir -p /tests /logs/artifacts /logs/verifier', env)
                for name in ('test.sh', 'test.patch', 'grader.py', 'config.json'):
                    put(box, '/tests/' + name, checked_backfill(cid, 'tests/' + name))
                put(box, '/logs/artifacts/model.patch', patch)
                save(folder / 'testing.json', dict(started_at=now(), image_path_sha256=path_digest, initial_diff=diff), True)
                code = fc_exec(box, 'setsid --wait timeout --kill-after=5 1800 bash /tests/test.sh </dev/null >/logs/verifier/test-stdout.txt 2>&1; rc=$?; echo "$rc" >/logs/verifier/.exit-code && mv /logs/verifier/.exit-code /logs/verifier/exit-code && echo "$rc"', env, 1840)
                hashes = {}
                for name in ('reward.json', 'reward.txt', 'ctrf.json', 'run.log', 'test-stdout.txt'):
                    p = '/logs/verifier/' + name
                    if fc_exec(box, 'if test -f ' + p + '; then echo yes; fi', env) == 'yes':
                        data = pull(box, p)
                        store_private(restricted(folder) / name, data)
                        hashes[name] = sha(data)
                if code != '0' or 'reward.json' not in hashes:
                    raise RuntimeError('Verifier failed for ' + cid + ' code=' + code)
                res = grade_reward(cid, read(restricted(folder) / 'reward.json'))
                if not res['apply_failed'] and not {'ctrf.json', 'run.log', 'test-stdout.txt'} <= hashes.keys():
                    raise ValueError('Missing verifier evidence for ' + cid)
                res.update(image_path_sha256=path_digest, sandbox_id=box.sandbox_id, attempt=0,
                           id=cid, base_sha=item['base_sha'], patch_sha256=sha(patch), files=hashes)
                save(dest, res, True)
            assert read(folder / 'sandbox.json').get('termination_http') == 404
        assert item['image_path_sha256'] == res['image_path_sha256']
        reason = ('length' if item['length'] else
                  ('empty_patch' if item['files']['worktree.patch'] == sha(b'') else 'uncommitted_worktree_only') if not patch else
                  'apply_failed' if res['apply_failed'] else
                  'tests_timeout' if res.get('tests_timeout') else
                  'correct' if res['reward'] else 'tests_failed')
        row = dict(**item, score=int(reason == 'correct'), reason=reason, verifier=res['reward'],
                   partial=res['partial'], replay_sandbox_id=res['sandbox_id'], replay_retries=res['attempt'])
        results.append(row)
        print('graded', cid, 'score=', row['score'], 'reason=', reason, flush=True)
    batch_id = read(BATCH_DIR / 'templates.json')['batch_id']
    save(BATCH_DIR / 'results.json', results, True)
    save(BATCH_DIR / 'verified.json', dict(
        passed=True, batch_id=batch_id, pending_retries=[], count=len(results),
        correct=sum(r['score'] for r in results),
        results_sha256=sha((BATCH_DIR / 'results.json').read_bytes()),
    ), True)
    print('grade complete:', sum(r['score'] for r in results), '/', len(results), flush=True)


def retire():
    account()
    keep = all_originals()
    path = BATCH_DIR / 'templates.json'
    m = read(path)
    proof = read(BATCH_DIR / 'verified.json')
    assert proof['passed'] and proof['batch_id'] == m['batch_id']
    assert m['status'] in ('ready', 'retiring')
    assert not active_runs() and not live_sandboxes()
    for receipt in BATCH_DIR.rglob('sandbox.json'):
        assert read(receipt).get('termination_http') == 404
    acr = ACR()
    rid = acr.repository(repo=REPO)
    assert rid == m['repo_id']
    live = inventory()
    current = tags(acr, rid)
    expected_ids = set(PROTECTED)
    expected_tags = dict(keep)
    for row in m['items']:
        tid = row['template_id']
        assert tid not in PROTECTED
        expected_ids.add(tid)
        for key, digest in [('tag', 'derived_digest'), ('fc_build_tag', 'fc_build_digest')]:
            name = row[key]
            assert name not in keep
            expected_tags[name] = row[digest]
    if m['status'] == 'ready':
        assert set(live) == expected_ids, f'Live templates mismatch: {set(live)} vs {expected_ids}'
        assert current == expected_tags, 'ACR tags mismatch before retire'
    m['status'] = 'retiring'
    save(path, m)
    for row in m['items']:
        if not row.get('template_deleted'):
            row['delete_requested_at'] = now()
            save(path, m)
            code = fc('DELETE', '/templates/' + row['template_id'])
            assert code in (200, 204), f'Template delete failed: {code}'
            row['template_deleted'] = True
            save(path, m)
        for tag in (row['tag'], row['fc_build_tag']):
            if tag in row.get('deleted_tags', []):
                continue
            assert live_tag(acr, rid, tag).get('digest') == expected_tags[tag]
            row.setdefault('delete_requested_tags', []).append(tag)
            save(path, m)
            assert acr.call('delete_repo_tag', repo_id=rid, tag=tag).code == 'success'
            row.setdefault('deleted_tags', []).append(tag)
            save(path, m)
    after_tags = tags(acr, rid)
    after_tids = inventory()
    assert after_tags == keep, f'Retained tags mismatch after retire: {len(after_tags)}'
    assert set(after_tids) == PROTECTED, f'Remaining templates mismatch: {set(after_tids)}'
    assert not active_runs() and not live_sandboxes()
    m.update(status='retired', retired_at=now())
    save(path, m)
    print('retire complete: 2 templates & 4 temp tags deleted; 113 originals preserved', flush=True)


def rotate():
    import hmac
    import tempfile
    from closeout import KEY, PRIOR, control, status
    ledger = BATCH_DIR / 'rotation'
    if (ledger / 'verified.json').exists():
        assert status(KEY.read_bytes().strip()) == 200
        print('key already rotated', flush=True)
        return
    assert not KEY.is_symlink() and KEY.stat().st_mode & 0o777 == 0o600
    previous = read(PRIOR)
    receipt = ledger / 'receipt.json'
    backup = PRIVATE / 'backfill-rotation.previous'
    if not receipt.exists():
        old = KEY.read_bytes().strip()
        current, identity = control('DescribeApiKey')
        assert hmac.compare_digest(old, current) and status(old) == 200
        store_private(backup, old)
        save(receipt, dict(requested_at=now(), identity_request_id=identity,
                           key_id=previous['key_id'], team_id=previous['team_id']), True)
        fresh, request_id = control('ResetApiKey')
        save(ledger / 'ack.json', dict(reset_request_id=request_id), True)
    else:
        fresh, _ = control('DescribeApiKey')
    old = backup.read_bytes()
    current, observed = control('DescribeApiKey')
    assert hmac.compare_digest(fresh, current) and not hmac.compare_digest(old, fresh)
    assert KEY.read_bytes().strip() in (old, fresh)
    assert status(fresh) == 200
    with tempfile.NamedTemporaryFile(dir=KEY.parent, delete=False) as out:
        out.write(fresh + b'\n')
        out.flush()
        os.fsync(out.fileno())
    os.chmod(out.name, 0o600)
    os.replace(out.name, KEY)
    assert status(KEY.read_bytes().strip()) == 200
    history = ledger / 'propagation.json'
    checks = read(history) if history.exists() else []
    for delay in (0, 2, 5, 10, 20, 30, 60, 60, 60, 60, 60, 60):
        time.sleep(delay)
        before, after = status(old), status(fresh)
        checks.append(dict(observed_at=now(), old_status=before, new_status=after))
        save(history, checks)
        if (before, after) == (401, 200):
            break
    else:
        raise RuntimeError('Rotation propagation not confirmed')
    save(ledger / 'verified.json', dict(old_status=401, new_status=200,
                                        readback_request_id=observed, observed_at=now()), True)
    backup.unlink()
    print('key rotation complete: old=401 new=200', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['freeze', 'retain', 'build', 'submit', 'wait', 'collect', 'grade', 'retire', 'rotate', 'prep-and-submit', 'settle'])
    action = parser.parse_args().action
    with locked('backfill', wait=True):
        if action == 'prep-and-submit':
            freeze()
            retain()
            build()
            submit()
        elif action == 'settle':
            wait()
            collect()
            grade()
            retire()
        else:
            globals()[action]()
