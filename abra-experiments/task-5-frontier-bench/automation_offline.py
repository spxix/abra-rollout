"""Use the pinned publisher package in its Python 3.13 environment, offline only."""
import json
import os
from pathlib import Path
import sys

from automationbench.domains import PUBLIC_DOMAINS,get_domain_dataset
from automationbench.runner import compute_allowed_services,strip_none_values
from automationbench.rubric import partial_credit,task_completed_correctly
from automationbench.schema.world import WorldState


def freeze():
    seen=set()
    for domain in PUBLIC_DOMAINS:
        for row in get_domain_dataset(domain):
            cid=domain+'-'+str(row['example_id'])
            if cid in seen:raise ValueError('Duplicate example')
            seen.add(cid)
            system,user=row['prompt']
            assert system['role']=='system' and user['role']=='user'
            info=row['info']
            if isinstance(info,str):info=json.loads(info)
            initial=strip_none_values(info['initial_state'])
            checks=[strip_none_values(x) for x in info['assertions']]
            allowed=compute_allowed_services(initial,checks,info['zapier_tools'])
            assert checks and WorldState.model_validate(initial)
            if cid=='hr-5059':
                assert 'slack' in allowed and 'slack' not in compute_allowed_services(initial,[],info['zapier_tools'])
            yield dict(id=cid,system=system['content'],prompt=user['content'],checks=checks,
                       initial=dict(initial_state=initial,allowed_services=allowed))
    assert len(seen)==600 and 'hr-5059' in seen


def score(row,world):
    initial=row['initial']
    assert world.meta.allowed_services==initial['allowed_services']
    state=dict(info={'assertions':row['checks']},initial_state=initial['initial_state'],world=world)
    part=partial_credit(state)
    return dict(score=int(task_completed_correctly(state)),partial=part)


if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1]=='calibrate':
        from automationbench.schema.buffer import BufferPost
        row=dict(initial=dict(initial_state={'buffer':{}},allowed_services=['buffer']),
                 checks=[dict(type='buffer_post_count',count=1)])
        world=WorldState()
        world.meta.allowed_services=['buffer']
        negative=score(row,world)
        world.buffer.posts.append(BufferPost(channel_id='fixture',text='control'))
        positive=score(row,WorldState.model_validate_json(world.model_dump_json()))
        assert negative==dict(score=0,partial=0) and positive==dict(score=1,partial=1)
        print(json.dumps(dict(negative=negative,positive=positive)))
    elif sys.argv[1]=='freeze':
        for item in freeze():
            print(json.dumps(item,separators=(',',':')))
    elif sys.argv[1]=='score':
        for line in sys.stdin:
            task,answer=map(Path,json.loads(line))
            print(json.dumps(score(json.loads(task.read_bytes()),WorldState.model_validate_json(answer.read_bytes()))))
    else:
        raise ValueError('Unknown action')

