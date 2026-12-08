from cloud import api
import json,time,collections
from pathlib import Path
d=Path(__file__).resolve().parent
read=lambda p:json.loads(p.read_bytes())
m=read(next(d.glob('deep/*/templates.json')))
item,=m['items'].values()
while True:
    q=api.Sandbox.list(query=api.SandboxQuery(state=[api.SandboxState.RUNNING]),limit=100,**api.fc_options())
    live={};other=0
    while q.has_next:
        for box in q.next_items():
            meta=box.metadata or {}
            if meta.get('abra_template')!=item['template_id']:
                other+=1;continue
            assert box.template_id.removesuffix(':latest') in (item['template_id'],item['template_alias'])
            live[box.sandbox_id]=meta['instance_id']
    n=collections.Counter(v.split('-')[-2] for v in live.values())
    row=dict(at=api.now(),counts=dict(n),other=other)
    print(row,flush=True)
    with (d/'occupancy.jsonl').open('a') as f:f.write(json.dumps(dict(**row,live=live))+'\n')
    if all((d/k/'terminal.json').exists() for k in ('infron','eas')):break
    time.sleep(6)
