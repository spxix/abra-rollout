"""Read and freeze Shanghai inventories and the development image baseline."""
import argparse
import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'task-4-general-eval'))
from cloud import live_tag, originals
from evidence import check_public
from runtime import PROTECTED, abra_json, now
from run import account
from sync_and_build import ACR
from fc_inventory import inventory,live_sandboxes

REPOS = ('swe-bench-pro-v2', 'deep-swe-v1.1', 'officeqa-pro-v1', 'automation-bench-v1.0.6')


def get_inventory():
    account()
    runs = abra_json('list', '--all')
    terminal = {'COMPLETED', 'FAILED', 'CANCELED', 'CANCELLED', 'TERMINATED', 'TIMED_OUT'}
    acr = ACR()
    repos = {}
    for name in REPOS:
        repo = acr.call('get_repository', repo_namespace_name='spx-sandbox', repo_name=name)
        if repo.code == 'REPO_NOT_EXIST':
            repos[name] = {'exists': False}
            continue
        if repo.code != 'success':
            raise RuntimeError('GetRepository failed')
        tags = {}
        page_no = 1
        while True:
            page = acr.call('list_repo_tag', repo_id=repo.repo_id, page_size=100, page_no=page_no)
            if page.code != 'success':
                raise RuntimeError('ListRepoTag failed')
            for record in page.images:
                checked = live_tag(acr, repo.repo_id, record.tag)
                if record.tag in tags or checked['code'] != 'success':
                    raise RuntimeError('Tag inventory changed during read')
                tags[record.tag] = checked['digest']
            if len(tags) == int(page.total_count):
                break
            if not page.images or len(tags) > int(page.total_count):
                raise RuntimeError('Incomplete ACR inventory')
            page_no += 1
        repos[name] = {'exists': True, 'repository_id': repo.repo_id, 'private': repo.repo_type == 'PRIVATE',
                       'immutable': repo.tag_immutability, 'tags': tags}
    images = subprocess.run(['docker','image','ls','--digests','--no-trunc','--format',
                             '{{.Repository}}:{{.Tag}} {{.ID}} {{.Digest}}'],
                            check=True, capture_output=True, text=True)
    return {'observed_at': now(), 'environment': 'eval-pre', 'region': 'cn-shanghai',
            'owner_verified': True, 'retained_runs': len(runs),
            'active_runs': [r['runId'] for r in runs if r['status'] not in terminal],
            'fc_sandboxes': live_sandboxes(), 'fc_templates': inventory(),
            'acr': repos, 'docker_images': sorted(images.stdout.splitlines())}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', choices=['start'])
    args = parser.parse_args()
    private = HERE.parents[1] / '.private' / HERE.name
    with open(private / 'run.lock', 'a', opener=lambda p,f: os.open(p,f,0o600)) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = get_inventory()
        result['observed_at'] = now()
        target = HERE / 'inventory-start.json'
        if target.exists():
            stamp = result['observed_at'].replace(':', '').replace('+0000', 'Z')
            target = HERE / f'inventory-start-{stamp}.json'
        data = (json.dumps(result, ensure_ascii=False, indent=2)+'\n').encode()
        check_public(data)
        with target.open('xb') as f:
            f.write(data)
        baseline = result['acr'][REPOS[0]]
        clean = (not result['active_runs'] and not result['fc_sandboxes']
                 and set(result['fc_templates']) == PROTECTED and baseline.get('private')
                 and baseline.get('immutable') and baseline.get('tags') == originals())
        clean = clean and all(not result['acr'][name].get('tags') for name in REPOS[1:])
        print(result['observed_at'], 'common inventory checks:', bool(clean))
        if not clean:
            sys.exit(1)
