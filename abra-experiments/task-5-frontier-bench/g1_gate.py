"""Cross-check frozen G1 artifacts against the terminal eval-pre case records."""
from collections import Counter
import fcntl
import os
import stat
from g1 import BATCHES, G1, MATH, PRIVATE, active_runs
from g1_collect import summarize
from g1_judge import AA_WEIGHTS
from probe import HERE, abra_json, now, read, save, sha


def audit_batch(batch):
    folder = G1 / batch
    record = read(folder / 'receipt.json')
    proof = read(folder / 'verified.json')
    if not proof['passed'] or proof['run_id'] != record['run_id']:
        raise ValueError('Missing batch attestation for ' + batch)
    remote = abra_json('status', record['run_id'], '--json')
    if remote['status'] not in ('COMPLETED', 'FAILED', 'TIMED_OUT'):
        raise ValueError('Run has no terminal outcome for ' + batch)
    scores = {r['id']: r for r in read(folder / 'results.json')}
    if set(scores) != set(record['case_ids']) or len(scores) != len(remote['result']):
        raise ValueError('Terminal case count differs for ' + batch)
    totals = Counter()
    for case in remote['result']:
        row = scores.pop(case['id'])
        b = row['benchmark']
        answer = read(PRIVATE / b / 'answers' / (row['id'] + '.json'))
        stats = case['stats']
        assert row['sample'] == case['sample'] == answer['sample'] == 1
        assert row['run_id'] == answer['run_id'] == record['run_id']
        assert row['session_id'] == answer['session_id'] == case['sessionId']
        assert row['task_id'] == answer['task_id'] == case['taskId']
        assert case['image'] == record['image'] == proof['image']
        assert row['sha256'] == answer['sha256'] == sha(answer['answer'].encode())
        assert stats['tools']['calls'] == row['tool_calls'] == answer['tool_calls'] == 0
        assert stats['model']['calls'] == row['model_calls'] == answer['model_calls']
        assert stats['model']['errors'] == row.get('provider_errors', 0)
        assert row['model_calls'] - row.get('provider_errors', 0) == 1
        assert stats['model']['inputTokens'] == row['input_tokens']
        assert stats['model']['outputTokens'] == row['output_tokens']
        assert answer['image_hashes'] == row['image_hashes']
        if answer['disposition'] == 'model_zero':
            assert row['score'] == 0 and row['reason'] == answer['reason']
        elif b not in MATH:
            verdict = read(PRIVATE / b / 'judge' / (row['id'] + '.json'))
            assert answer['disposition'] == 'grade' and verdict['response_sha256'] == answer['sha256']
            label = verdict['grader_output']
            score = AA_WEIGHTS[label] if b == 'aa' else int(label['correct'] == 'yes')
            assert row['score'] == score
            totals['verified_judge_outputs'] += 1
        totals['private_answers'] += 1
        totals['provider_requests'] += stats['model']['calls']
        totals['provider_errors'] += stats['model']['errors']
        totals['tool_calls'] += stats['tools']['calls']
    assert not scores
    return dict(batch=batch, run_id=record['run_id'], platform_status=remote['status'],
                platform_cleanup=remote.get('cleanup', {}).get('state'), **totals)


def attest():
    for name, expected in read(G1 / 'grading-provenance.json')['files'].items():
        if sha((HERE / name).read_bytes()) != expected:
            raise ValueError('Frozen G1 script mismatch for ' + name)
    batches = [audit_batch(batch) for batch in BATCHES]
    if sum(r['private_answers'] for r in batches) != 1463:
        raise ValueError('G1 denominator mismatch')
    base = PRIVATE / 'hle_diamond'
    for path in (base, *base.rglob('*')):
        if path.is_symlink() or stat.S_IMODE(path.stat().st_mode) != (0o700 if path.is_dir() else 0o600):
            raise ValueError('Restricted archive permission mismatch')
    dest = G1 / 'gate.json'
    if dest.exists():
        assert read(dest)['batches'] == batches
    else:
        save(dest, dict(observed_at=now(), passed=True, batches=batches, active_runs=active_runs(),
                        restricted_permission_violations=0, outer_resubmissions=0), True)
    return summarize()


if __name__ == '__main__':
    os.umask(0o077)
    with open(PRIVATE / 'run.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = attest()
        print('G1 verified', result['count'], 'first answers and', result['tool_calls'], 'tool calls')
