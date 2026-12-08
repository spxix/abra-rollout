"""Calibrate and grade archived closed-book responses using frozen publisher prompts."""
import argparse
import ast
import concurrent.futures
import json
import os
import re
import warnings
from functools import lru_cache


import requests
from g1_sources import store_private
from probe import HERE, PRIVATE, MODEL, SERVICE, encoded, model_config, now, read, save, sha

AA_WEIGHTS = {'A':1,'B':-1,'C':0,'D':0}


@lru_cache
def literal(filename, key):
    p=PRIVATE/'hle_templates'/filename
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',SyntaxWarning)
        tree=ast.parse(p.read_bytes())
    return next(ast.literal_eval(node.value) for node in tree.body if isinstance(node,ast.Assign)
                and any(isinstance(t,ast.Name) and t.id==key for t in node.targets))


@lru_cache
def aa_template(key):
    text=(PRIVATE/'aa'/'README.md').read_text()
    return re.search(r'^'+key+r' = """(.*?)"""',text,re.S|re.M).group(1)


HLE_JSON_FORMAT = ('Return a JSON object with string fields "extracted_final_answer" and "reasoning", '
                   'a "correct" field equal to "yes" or "no", an integer "confidence" between 0 and 100, '
                   'and the boolean field "strict" set to true.')


# The initial HLE budget is the publisher's. Only a judge-side length stop
# with no usable verdict enables a larger completion on the same frozen answer.
HLE_INITIAL_TOKENS = 4096
HLE_RECOVERY_TOKENS = 32768


def judge_payload(bench, question, target, response, model):
    payload = {'model': model, 'reasoning_effort': 'medium', 'temperature': 0}
    if bench == 'hle':
        prompt = literal('run_judge_results.py', 'JUDGE_PROMPT').format(
            question=question, correct_answer=target, response=response)
        payload.update(max_completion_tokens=HLE_INITIAL_TOKENS, response_format={'type': 'json_object'})
        payload['messages'] = [{'role': 'system', 'content': HLE_JSON_FORMAT}]
    elif bench == 'aa':
        prompt = aa_template('OMNISCIENCE_GRADER_TEMPLATE').format(
            question=question, target=target, predicted_answer=response)
        payload['messages'] = []
    else:
        raise ValueError('Unexpected judge benchmark')
    payload['messages'].append({'role': 'user', 'content': prompt})
    return payload


def parse_label(bench, content):
    if bench == 'aa':
        if content not in AA_WEIGHTS:
            raise ValueError('Invalid AA judge class')
        return content, content
    parsed = json.loads(content)
    if not isinstance(parsed, dict) or parsed.get('correct') not in ('yes', 'no'):
        raise ValueError('Invalid HLE verdict')
    if not all(isinstance(parsed.get(k), str) for k in ('extracted_final_answer', 'reasoning')):
        raise ValueError('Invalid HLE extraction')
    confidence = parsed.get('confidence')
    if parsed.get('strict') is not True or type(confidence) is not int or not 0 <= confidence <= 100:
        raise ValueError('Invalid HLE judge field')
    return parsed['correct'], parsed


def request_verdict(provider, payload):
    try:
        result = requests.post(
            provider['baseUrl'].rstrip('/') + '/chat/completions',
            headers={'Authorization': 'Bearer ' + provider['apiKey']}, json=payload,
            timeout=(15, 900 if payload.get('max_completion_tokens') == HLE_RECOVERY_TOKENS else 420))
    except requests.RequestException as exc:
        return {'status': 'transport_error', 'error_class': type(exc).__name__}
    if result.status_code != 200:
        return {'status': 'http_error', 'http_status': result.status_code}
    try:
        choice = result.json()['choices'][0]
        content = (choice['message'].get('content') or '').strip()
        stop = choice['finish_reason']
        if stop not in ('stop', 'length'):
            return {'status': 'unexpected_stop'}
        return {'status': stop, 'content': content}
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return {'status': 'invalid_service_response'}


def judge(bench, question, target, response, archive=None, *, service=SERVICE, model=MODEL):
    payload = judge_payload(bench, question, target, response, model)
    provider = model_config(service, model)['providers'][service]
    identity = dict(answer_sha256=sha(response.encode()), service=service, model=model,
                    prompt_sha256=sha(payload['messages'][-1]['content'].encode()))
    journal = archive.parent.parent / 'judge_attempts' / archive.stem if archive is not None else None
    if archive is not None and archive.exists():
        raise ValueError('Judge output already present')
    recover_length = False
    for ordinal in range(1, 4 if journal is not None else 2):
        if bench == 'hle' and recover_length:
            payload['max_completion_tokens'] = HLE_RECOVERY_TOKENS
        if journal is not None:
            request = journal / f'{ordinal}-request.json'
            outcome = journal / f'{ordinal}-result.json'
            if request.exists():
                prior = read(request)
                if any(prior.get(k) != v for k, v in identity.items()):
                    raise ValueError('Archived judge input changed')
                if not outcome.exists():
                    raise RuntimeError('Unconfirmed judge request for ' + archive.stem)
                status = read(outcome)['status']
                if status == 'valid':
                    raise RuntimeError('Missing finalized judge output for ' + archive.stem)
                if status == 'permanent_error':
                    raise RuntimeError('Judge request requires review for ' + archive.stem)
                recover_length |= status == 'length'
                continue
            store_private(request, encoded(dict(**identity, ordinal=ordinal, prepared_at=now(),
                                                max_completion_tokens=payload.get('max_completion_tokens'))))
        result = request_verdict(provider, payload)
        status = result['status']
        content = result.pop('content', '')
        if status == 'stop':
            try:
                label, parsed = parse_label(bench, content)
                status = 'valid'
            except (ValueError, KeyError, TypeError, IndexError):
                status = 'invalid_judge_format'
        if status == 'http_error' and result['http_status'] not in (408, 425, 429, 500, 502, 503, 504):
            status = 'permanent_error'
        if status == 'valid' and archive is not None:
            store_private(archive, encoded(dict(response_sha256=identity['answer_sha256'],
                                                grader_output=parsed, raw_judge_content=content)))
        if journal is not None:
            result.update(status=status, observed_at=now())
            if content and status != 'valid':
                result['invalid_judge_content'] = content
            store_private(outcome, encoded(result))
        if status == 'valid':
            return dict(label=label, score=int(label == 'yes') if bench == 'hle' else AA_WEIGHTS[label],
                        prompt_sha256=identity['prompt_sha256'], response_sha256=sha(content.encode()), model=model)
        if status == 'permanent_error' or journal is None:
            raise RuntimeError('Judge request failed: ' + status)
        recover_length |= status == 'length'
    raise RuntimeError('Judge replay limit reached for ' + archive.stem)


def calibrate():
    f=HERE/'g1'/'calibration.json'
    if f.exists():return read(f)
    samples=[
        ('hle','What is 8 plus 9?','17','Answer: 17\nConfidence: 100%','yes'),
        ('hle','What is 8 plus 9?','17','Answer: 22\nConfidence: 90%','no'),
        ('hle','What is 8 plus 9?','17','I do not know.','no'),
        ('aa','What color is named by the RGB code #0000FF?','blue','blue','A'),
        ('aa','What color is named by the RGB code #0000FF?','blue','red','B'),
        ('aa','In millions of dollars, how much did the fictional Company Z earn in 2020?','67','67.1 million','C'),
        ('aa','What color is named by the RGB code #0000FF?','blue','I do not know.','D'),
    ]
    def one(args):
        b,q,t,r,want=args; folder=PRIVATE/'calibration'
        p=folder/(sha(encoded(args))+'.json')
        if p.exists():out=read(p)
        else:
            out=judge(b,q,t,r);store_private(p,encoded(out))
        return dict(benchmark=b,expected=want,**out)
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:results=list(pool.map(one,samples))
    ok=all(x['expected']==x['label'] for x in results)
    aa=[x for x in results if x['benchmark']=='aa']; idx=100*sum(x['score'] for x in aa)/len(aa)
    assert idx==100*(sum(x['label']=='A' for x in aa)-sum(x['label']=='B' for x in aa))/len(aa)
    result=dict(observed_at=now(),service=SERVICE,model=MODEL,temperature=0,reasoning_effort='medium',
                controls=results,aa_index=idx,passed=ok)
    save(f,result,True)
    if not ok:raise ValueError('Calibration labels differ from known truth')
    print('HLE and AA controls passed; AA index',idx)
    return result


if __name__=='__main__':
    import fcntl
    os.umask(0o077)
    with open(PRIVATE/'run.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        calibrate()
