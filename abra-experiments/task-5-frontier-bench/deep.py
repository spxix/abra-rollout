"""Freeze the approved DeepSWE subset and retain its pinned amd64 manifests."""
import argparse
import contextlib
import fcntl
import io
import json
import os
import re
import tarfile
import threading
import time
import tomllib
import uuid
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from probe import HERE, PRIVATE, ROOT, account, active_runs, now, read, save, sha
from g1_sources import get, store_private
from sync_and_build import ACR, retain_source, skopeo
from fc_inventory import inventory,live_sandboxes
from runtime import PROTECTED

G2 = HERE / 'g2'
FORMAL = G2 / 'formal'
RUNTIME = FORMAL / 'runtime'
RELEASE = FORMAL / 'recovery-runtime'
AB = G2 / 'abra-creation'
DATA = PRIVATE / 'deep_swe' / 'tasks'
SOURCE = 'public.ecr.aws/d3j8x8q7/swe-bench-202605'
REPO = 'spx-sandbox/deep-swe-v1.1'
SKIP = frozenset()
SOURCE_HASH = '816fbf567b8e6fc2d49de30fdd0292d914c6762a2cdeb8ec17b2fde40615f39c'


@contextlib.contextmanager
def locked(name="run",wait=False):
    os.umask(0o077)
    with open(PRIVATE / (name+'.lock'), 'a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        yield


@lru_cache
def sources():
    path = G2 / 'sources.json'
    if sha(path.read_bytes()) != SOURCE_HASH:
        raise ValueError('Source inventory changed')
    return read(path)


def approved():
    ids = tuple(c for c in sources()['ids'] if c not in SKIP)
    if len(set(ids)) != 113 or len(ids) != 113:
        raise ValueError('Unexpected selection')
    return ids


def checked(cid, name):
    if cid not in approved():
        raise ValueError('Out of scope')
    path = DATA / cid / name
    digest = sources()['files']['tasks/' + cid + '/' + name]
    data = path.read_bytes()
    if path.is_symlink() or sha(data) != digest:
        raise ValueError('Source file changed')
    return data


def config(cid):
    return tomllib.loads(checked(cid, 'task.toml').decode())


def fetch():
    meta = sources()
    allowed = set(approved())
    save(G2 / 'scope.json', dict(denominator=113, pilot=approved()[0], scale=list(approved()[1:]),
         skipped=[dict(id=c, status='excluded', score=None) for c in sorted(SKIP)]), True)
    expected = {n for n in meta['files'] if n.startswith('tasks/') and n.split('/')[1] in allowed}
    if any(not (DATA.parent / n).is_file() for n in expected):
        blob = get('https://codeload.github.com/datacurve-ai/deep-swe/tar.gz/' + meta['revision']).content
        if sha(blob) != meta['archive_sha256']:
            raise ValueError('Release archive changed')
        with tarfile.open(fileobj=io.BytesIO(blob)) as archive:
            for entry in archive:
                name = entry.name.partition('/')[2]
                if name not in expected:
                    continue
                if not entry.isfile():
                    raise ValueError('Unexpected task file')
                data = archive.extractfile(entry).read()
                if sha(data) != meta['files'][name]:
                    raise ValueError('Release member mismatch')
                store_private(DATA.parent / name, data)
    for name in expected:
        _, cid, filename = name.split('/', 2)
        checked(cid, filename)
    for cid in approved():
        task = config(cid)
        env = task['environment']
        base = task['metadata']['base_commit_hash']
        assert task['metadata']['task_id'] == cid and re.fullmatch('[a-f0-9]{7,40}', base)
        assert (env['cpus'], env['memory_mb'], env['storage_mb']) == (2, 8192, 20480)
        assert task['agent']['network_mode'] == task['verifier']['network_mode'] == 'no-network'
        assert task['agent']['timeout_sec'] == 10800 and task['verifier']['timeout_sec'] == 1800
        assert 'git diff --binary ' + base + ' HEAD' in task['verifier']['collect'][0]['command']
        assert env['docker_image'] == SOURCE + ':' + task['metadata']['ext_id'] + '-v1.1'
    print('Verified local task inputs', len(allowed), flush=True)


def pin(cid):
    path = PRIVATE / 'deep_swe' / 'manifests' / (cid + '.json')
    ref = config(cid)['environment']['docker_image']
    if path.exists():
        item = read(path)
        assert item['source'] == ref
        return item
    raw = skopeo('--raw', 'docker://' + ref)
    manifest = json.loads(raw)
    if 'manifests' in manifest:
        digest, = [x['digest'] for x in manifest['manifests']
                   if x.get('platform', {}).get('os') == 'linux' and x['platform'].get('architecture') == 'amd64']
        raw = skopeo('--raw', 'docker://' + SOURCE + '@' + digest)
        assert 'sha256:' + sha(raw) == digest
        manifest = json.loads(raw)
    digest = 'sha256:' + sha(raw)
    cfg = json.loads(skopeo('--config', 'docker://' + SOURCE + '@' + digest))
    assert (cfg['os'], cfg['architecture']) == ('linux', 'amd64')
    item = dict(source=ref, digest=digest, platform='linux/amd64', cwd=cfg['config'].get('WorkingDir'),
                compressed_bytes=sum(x['size'] for x in manifest['layers']))
    store_private(path, json.dumps(item).encode())
    print('pinned', cid, flush=True)
    return item


def freeze():
    fetch()
    ids = approved()
    with ThreadPoolExecutor(6) as pool:
        rows = dict(zip(ids, pool.map(pin, ids), strict=True))
    save(G2 / 'images.json', rows, True)


def retained():
    images = read(G2 / 'images.json')
    if set(images) != set(approved()):
        raise ValueError('Image inventory does not match approved scope')
    return {cid: images[cid]['digest'] for cid in approved()}


def tags(acr, rid):
    result = {}
    page = 1
    while True:
        value = acr.call('list_repo_tag', repo_id=rid, page_no=page, page_size=100)
        if value.code != 'success':
            raise RuntimeError('Tag list unavailable')
        for row in value.images:
            if row.tag in result:
                raise RuntimeError('Inconsistent tag pagination')
            result[row.tag] = 'sha256:' + row.digest.removeprefix('sha256:')
        if len(result) == int(value.total_count):
            return result
        if not value.images:
            raise RuntimeError('Incomplete tag list')
        page += 1


def idle():
    account()
    if active_runs() or live_sandboxes() or set(inventory()) != PROTECTED:
        raise RuntimeError('Check current runs, sandboxes and templates')


def import_originals(live):
    # Only journaled temporary pilot tags may coexist with the original namespace.
    originals=retained()
    extras=set(live)-set(originals)
    if extras:
        m=read(G2/'pilot/templates.json')
        if m['status']=='retired':raise ValueError('Unexpected residual pilot tags')
        allowed={}
        for row in m['items']:
            for key,digest in [('tag','derived_digest'),('fc_build_tag','fc_build_digest')]:
                if key in row:allowed[row[key]]=row.get(digest)
        if any(k not in allowed or allowed[k] not in (None,live[k]) for k in extras):
            raise ValueError('Unrecognized temporary tags')
    result={k:v for k,v in live.items() if k in originals}
    if any(originals[k]!=v for k,v in result.items()):raise ValueError('Original digest changed')
    return result


def retain():
    account()
    original = retained()
    path = G2 / 'import' / 'receipt.json'
    if not path.exists():
        if read(G2 / 'resume.json')['acr']['deep-swe-v1.1']['exists']:
            raise ValueError('Unexpected pre-existing repository')
        save(path, dict(id=str(uuid.uuid4()), prepared_at=now(), repo=REPO, original=original), True)
    receipt = read(path)
    assert receipt['original'] == original and receipt['repo'] == REPO
    acr = ACR()
    rid = acr.repository(create=True, repo=REPO)
    existing = import_originals(tags(acr, rid))
    if any(original.get(k) != v for k, v in existing.items()):
        raise ValueError('Unexpected retained tag or digest')
    log = path.with_name('progress.json')
    state = read(log) if log.exists() else dict(repository_id=rid, verified={})
    assert state['repository_id'] == rid
    guard = threading.Lock()

    def transfer(cid):
        client = ACR()
        expected = original[cid]
        for attempt in range(3):
            seen = client.tag(rid, cid)
            if seen == {'code':'success', 'digest':expected}:
                break
            if seen['code'] != 'IMAGE_NOT_EXIST':
                raise ValueError('Tag conflict for ' + cid)
            try:
                retain_source(expected, cid, client.token(), source=SOURCE, repo=REPO)
            except RuntimeError as exc:
                print('transfer interrupted', cid, type(exc).__name__, flush=True)
                if attempt == 2 and client.tag(rid, cid).get('digest') != expected:
                    raise RuntimeError('Transfer needs review for ' + cid) from None
            for delay in (1, 2, 4, 8):
                if client.tag(rid, cid).get('digest') == expected:
                    break
                time.sleep(delay)
        if client.tag(rid, cid).get('digest') != expected:
            raise RuntimeError('Missing tag ' + cid)
        with guard:
            state['verified'][cid] = expected
            save(log, state)
            print('retained', len(state['verified']), cid, flush=True)

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(transfer, approved()))
    assert import_originals(tags(acr, rid)) == original
    dest = path.with_name('verified.json')
    if not dest.exists():
        save(dest, dict(**state, observed_at=now()), True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['freeze', 'retain'])
    with locked("import"), locked("run"):
        if parser.parse_args().action == 'freeze':
            freeze()
        else:
            retain()
