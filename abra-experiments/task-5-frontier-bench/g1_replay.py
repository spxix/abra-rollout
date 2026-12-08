"""Regrade immutable HLE/AA first answers or read the primary judge's cached labels."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import os

from g1 import G1
from g1_collect import references
from g1_judge import AA_WEIGHTS, HLE_JSON_FORMAT, aa_template, judge, literal
from probe import HERE, MODEL, PRIVATE, SERVICE, encoded, read, save, sha


def replay_one(meta, service, model):
    bench = meta['benchmark']
    cid = meta['id']
    root = PRIVATE / bench
    answer = read(root / 'answers' / (cid + '.json'))
    if answer['id'] != cid or answer['sample'] != 1 or sha(answer['answer'].encode()) != answer['sha256']:
        raise ValueError('First-answer identity mismatch for ' + cid)
    record = dict(id=cid, benchmark=bench, answer_sha256=answer['sha256'], sample=answer['sample'],
                  run_id=answer['run_id'], session_id=answer['session_id'], task_id=answer['task_id'])
    if answer['disposition'] == 'model_zero':
        return dict(**record, score=0, reason=answer['reason'])
    if answer['disposition'] != 'grade':
        raise ValueError('Archive requires review for ' + cid)

    kind = 'hle' if bench == 'hle_diamond' else 'aa'
    primary = (service, model) == (SERVICE, MODEL)
    db = root if primary else root / 'judge_replays' / sha(encoded([service, model]))
    dest = db / 'judge' / (cid + '.json')
    if not dest.exists():
        if primary:
            raise ValueError('Primary verdict is pending for ' + cid)
        ref = references(bench)[cid]
        judge(kind, ref['question'], ref['answer'], answer['answer'], dest, service=service, model=model)
    verdict = read(dest)
    if verdict['response_sha256'] != answer['sha256']:
        raise ValueError('Judge verdict bound to a different answer for ' + cid)
    result = verdict['grader_output']
    label = result['correct'] if kind == 'hle' else result
    score = int(label == 'yes') if kind == 'hle' else AA_WEIGHTS[label]
    return dict(**record, score=score, label=label)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--judge-service', default=SERVICE)
    parser.add_argument('--judge-model', default=MODEL)
    parser.add_argument('--benchmark', choices=['hle_diamond', 'aa'])
    parser.add_argument('--case', action='append', dest='case_ids', metavar='CASE_ID')
    args = parser.parse_args()
    os.umask(0o077)
    with open(PRIVATE / 'run.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        protocol = read(G1 / 'protocol.json')
        hashes = {k: sha(v.encode()) for k, v in {
            'judge_prompt_sha256': literal('run_judge_results.py', 'JUDGE_PROMPT'),
            'json_type_instruction_sha256': HLE_JSON_FORMAT,
            'aa_grader_sha256': aa_template('OMNISCIENCE_GRADER_TEMPLATE'),
        }.items()}
        if any(protocol[k] != digest for k, digest in hashes.items()):
            raise ValueError('Frozen judge protocol mismatch')
        manifest = read(G1 / 'manifest.json')['rows']
        requested = set(args.case_ids or [])
        selected = [v for v in manifest if v['benchmark'] in ('aa', 'hle_diamond')
                    and (not args.benchmark or v['benchmark'] == args.benchmark)
                    and (not requested or v['id'] in requested)]
        if not selected or (requested and requested != {v['id'] for v in selected}):
            parser.error('A requested case does not belong to the selected benchmark')
        # Verify the whole selection is archived before contacting an alternate judge.
        for row in selected:
            if not (PRIVATE / row['benchmark'] / 'answers' / (row['id'] + '.json')).is_file():
                raise ValueError('First answer has not been archived for ' + row['id'])
        with ThreadPoolExecutor(max_workers=64) as pool:
            rows = list(pool.map(lambda row: replay_one(row, args.judge_service, args.judge_model), selected))
        selection = sha(encoded([args.judge_service, args.judge_model, [v['id'] for v in rows]]))
        result = dict(judge_service=args.judge_service, judge_model=args.judge_model, reasoning_effort='medium',
                      temperature=0, cases=rows, protocol=hashes)
        dest = HERE / 'judge-replays' / (selection + '.json')
        save(dest, result, True)
        print('Verified archived cases:', len(rows), 'Result:', dest.relative_to(HERE))


if __name__ == '__main__':
    main()
