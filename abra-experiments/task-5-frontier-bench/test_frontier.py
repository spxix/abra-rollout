"""Offline safety regressions. No live SDK calls or question content in test output."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

import deep
import templates as t
from fc_run import deep_case
from probe import read,sha
from shared import selection


class Contracts(unittest.TestCase):
    def test_early_replay_waits_for_acceptance_and_recovers(self):
        import workflow,contextlib
        from probe import save
        with tempfile.TemporaryDirectory() as tmp:
            batch=Path(tmp)
            wave=batch/'wave-001'
            wave.mkdir()
            save(wave/'receipt.json',dict(run_id='target',prepared_at='t'))
            stop=Mock()
            stop.wait.side_effect=[False,True]
            with patch.object(workflow,'locked',return_value=contextlib.nullcontext()), patch.object(
                    workflow.recovery,'replay_ready',side_effect=[TimeoutError(),None]) as replay, patch.object(workflow,'event') as events:
                workflow.fill_worker(batch,stop)
                replay.assert_not_called()
                save(wave/'accepted.json',dict(run_id='target'))
                stop.wait.side_effect=[False,False,True]
                workflow.fill_worker(batch,stop)
                self.assertEqual(replay.call_count,2)
                self.assertEqual([c.args[0] for c in events.call_args_list],['early_replay_retry','early_replay_resumed'])

    def test_campaign_resume_and_identity_drift(self):
        import campaign,operations,workflow
        from probe import save
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/'campaign.json'
            config=dict(model='fixture',benchmark='synthetic',commit='a'*40,
                        image_digest='sha256:'+'b'*64,adapter='adapter.py',inputs=[])
            save(path,config)
            (root/'adapter.py').write_text(
                "from probe import save\n"
                "def phase(config,folder):\n"
                "    marker=folder/'entered'\n"
                "    if folder.name=='pilot' and not marker.exists():\n"
                "        marker.touch()\n"
                "        raise ValueError('interrupted')\n"
                "    proof=folder/'proof.json'\n"
                "    if proof.exists():raise AssertionError('duplicate')\n"
                "    save(proof,dict(passed=True))\n"
                "    return proof\n"
                "preflight=calibrate=pilot=evaluate=settle=summarize=phase\n")
            out=root/'operations'
            with patch.object(operations,'OPS',out),patch.object(workflow,'OPS',out):
                self.assertRaises(ValueError,campaign.execute,path,workflow.stage)
                self.assertFalse((out/'evaluate.json').exists())
                campaign.execute(path,workflow.stage)
                campaign.execute(path,workflow.stage)
                self.assertTrue(campaign.report(out)['summarize']['passed'])
                save(path,dict(config,model='other'))
                self.assertRaises(ValueError,campaign.execute,path,workflow.stage)

    def test_transfer_protects_sibling_and_disables_old_cleanup(self):
        from probe import save
        with tempfile.TemporaryDirectory() as tmp,patch.object(t,'G2',Path(tmp)),patch.object(t,'fc') as api:
            root=Path(tmp)
            self.assertRaises(ValueError,t.retire,root/'scale')
            row=dict(template_id='kept',build_id='build',template_alias='alias',tag='capture',
                     derived_digest='a',fc_build_tag='writeback',fc_build_digest='b')
            save(root/'formal/scale/templates.json',dict(status='ready',items=[row],original_digests={'original':'c'}))
            pilot=root/'formal/pilot'
            self.assertIn('kept',t.protected(pilot))
            live={'kept':dict(public=False,build_id='build',aliases=['alias'])}
            tags={'capture':'a','writeback':'b'}
            with patch.object(t,'verify_transfer'):
                self.assertEqual(t.transferred_tags(pilot,live,tags),tags)
                self.assertRaises(AssertionError,t.transferred_tags,pilot,live,dict(tags,capture='changed'))
                live['kept']['public']=True
                self.assertRaises(AssertionError,t.transferred_tags,pilot,live,tags)
            api.assert_not_called()

    def test_adaptive_window_and_rates(self):
        import operations as ops
        def item(cid,states):
            return dict(id=cid,initialization=dict(failed_stage=None if states[-1]==201 else 'create'),
                attempts=[dict(http=n,outcome='created' if n==201 else 'retry',started_ms=1000+i*20,ended_ms=1010+i*20) for i,n in enumerate(states)])
        one=item('a',[429,201]);two=item('b',[503,201])
        clean=[item(str(i),[201]) for i in range(22)]
        self.assertEqual(list(ops.policy_steps([('one',[one],True)],110,22)),[])
        groups=[('one',[one,two],True),('partial',clean,False),('clean',clean,True)]
        steps=list(ops.policy_steps(groups,110,22))
        self.assertEqual([(x['run_id'],x['after']) for x in steps],[('one',22),('clean',110)])
        self.assertEqual(list(ops.policy_steps([('r',[item('x',[429,429,201])],True)],110,22))[0]['after'],22)
        stats=ops.rates([one,two,item('c',[201]),item('d',[503,503,503])])
        self.assertEqual([stats[k]['success'] for k in ('first','recovery','final')],[1,2,3])
        self.assertEqual(stats['internal_retries'],4)

    def test_interrupted_event_and_resume_by_uuid(self):
        import operations as ops,fc_run,json
        from probe import save
        with tempfile.TemporaryDirectory() as tmp,patch.object(ops,'OPS',Path(tmp)):
            path=Path(tmp)/'events.jsonl'
            path.write_bytes(b'{"old":1}\n{"partial"')
            ops.event('resumed')
            self.assertEqual([json.loads(x).get('event') for x in path.read_text().splitlines()],[None,'resumed'])
            save(Path(tmp)/'receipt.json',dict(run_id='original',batch_id='b',inputs={}))
            with patch.object(fc_run,'abra_json',return_value=dict(runId='original')) as query,patch.object(fc_run.subprocess,'run') as send:
                self.assertEqual(fc_run.launch(Path(tmp),'b',[],{},1,60),'original')
                query.assert_called_once_with('status','original','--json')
                query.side_effect=RuntimeError('status unavailable')
                self.assertRaises(RuntimeError,fc_run.launch,Path(tmp),'b',[],{},1,60)
                send.assert_not_called()

    def test_interrupted_grade_uses_validated_result(self):
        import fc_replay as replay
        from probe import save
        with tempfile.TemporaryDirectory() as tmp,patch.object(replay,'instance') as create,patch.object(replay,'stop_owned') as stop:
            root=Path(tmp)
            cid=deep.approved()[0]
            result=dict(id=cid,base_sha='base',patch_sha256=sha(b'patch'),files={},reward=0)
            save(root/'validated.json',result)
            save(root/'sandbox.json',dict(template_id='template'))
            stop.side_effect=lambda path,row:save(path,dict(row,termination_http=404))
            self.assertEqual(replay.replay(root,'template',cid,b'patch','base'),result)
            create.assert_not_called()
            stop.assert_called_once()

    def test_two_queues_overlap_without_mixing_answers(self):
        import recovery as r
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'policy.json').touch()
            pairs=[(root/n,root/n/'scale') for n in ('office','automation')]
            issued=[]
            def send(folder,batch,history,states,selected,latest,policy):
                self.assertEqual(selected,[folder.name])
                self.assertFalse(history)
                issued.append(folder.name)
                r.save(batch/'wave-001/receipt.json',dict(run_id=folder.name,case_ids=selected,prepared_at='now'))
            def state(record):
                done=len(issued)==2
                cid=record['run_id']
                return done,{cid:dict(id=cid,state='completed' if done else 'queued')}
            def live(_):
                return {'office':'box'} if len(issued)==1 else {}
            with (patch.object(r,'AB',root),patch.object(r,'schedule_policy',return_value=dict(selected='B',width=22,spacing_s=0)),
                  patch('operations.current'),patch('operations.observations',return_value=[]),
                  patch('shared.selection',side_effect=lambda f,n:[f.name]),patch.object(r,'status',side_effect=state),
                  patch.object(r,'live_cases',side_effect=live),patch.object(r,'dispatch',side_effect=send),
                  patch.object(r,'profile'),patch.object(r,'archive',side_effect=lambda b,rec,row:row)):
                answers=r.reconcile_many(pairs)
            self.assertEqual(issued,['office','automation'])
            for folder,batch in pairs:
                self.assertEqual([row['id'] for row in answers[batch]],[folder.name])

    def test_original_diff_requires_matching_image_base_and_bytes(self):
        import fc_replay as replay
        from probe import save
        with tempfile.TemporaryDirectory() as d,patch.object(replay,'G2',Path(d)),patch.object(deep,'retained',return_value={'x':'image'}):
            replay.check_baseline('x','base',sha(b''))
            self.assertRaises(ValueError,replay.check_baseline,'x','base','diff')
            save(Path(d)/'image-baselines.json',{'x':dict(image='image',base='base',diff='diff')})
            replay.check_baseline('x','base','diff')
            self.assertRaises(ValueError,replay.check_baseline,'x','other','diff')
            self.assertRaises(ValueError,replay.check_baseline,'x','base','other')
            with patch.object(deep,'retained',return_value={'x':'other'}):
                self.assertRaises(ValueError,replay.check_baseline,'x','base','diff')

    def test_legacy_submission_disabled(self):
        import fc_run
        with patch.object(fc_run,'account'),patch.object(fc_run,'launch') as launch:
            self.assertRaises(ValueError,fc_run.submit,deep.G2/'scale',deep.G2/'scale')
            launch.assert_not_called()

    def test_delayed_delete_rechecks_identity_and_requires_404(self):
        import fc_replay as replay
        request=dict(id='owned',sandbox_id='box')
        obj=dict(sandboxID='box',metadata={'verification':'owned'})
        with tempfile.TemporaryDirectory() as directory,patch('time.sleep'),patch.object(replay,'fc') as api:
            path=Path(directory)/'sandbox.json'
            api.side_effect=[obj,RuntimeError('FC DELETE HTTP 503'),RuntimeError('FC GET HTTP 404')]
            replay.stop_owned(path,request)
            self.assertEqual(read(path)['termination_http'],404)
            self.assertEqual(read(path)['delete_http'],[503])
            api.reset_mock()
            api.side_effect=[dict(obj,metadata={'verification':'someone-else'})]
            self.assertRaises(ValueError,replay.stop_owned,path,dict(id='owned',sandbox_id='box'))
            api.assert_called_once_with('GET','/sandboxes/box')

    def test_shared_batch_uses_parent_template_ledger(self):
        import frontier
        with tempfile.TemporaryDirectory() as directory,patch.object(frontier,'HERE',Path(directory)),patch('operations.event'):
            owner=Path(directory)/'g3'/'office'
            frontier.save(owner/'templates.json',dict(batch_id='shared'))
            batch=owner/'pilot'
            frontier.verify(batch,[dict(id='case',termination_http=404,score=1,sandbox_id='one')],['case'])
            self.assertEqual(read(batch/'verified.json')['batch_id'],'shared')

    def test_prepared_wave_survives_extra_capacity(self):
        import recovery
        with tempfile.TemporaryDirectory() as directory,patch.object(recovery,'submit',return_value='run') as submit:
            batch=Path(directory)
            wave=batch/'wave-001'
            plan=dict(case_ids=['a'],previous={},creation_width=22,spacing_s=1.1,
                      outer_target=128,known_runs=[])
            recovery.save(wave/'eligibility.json',plan,True)
            policy=dict(width=22,spacing_s=1.1)
            recovery.dispatch(batch,batch,[],[],['a','b'],{},policy)
            submit.assert_called_once_with(batch,batch,wave=wave)
            with self.assertRaises(ValueError):
                recovery.dispatch(batch,batch,[],[],['b'],{},policy)
            self.assertEqual(submit.call_count,1)

    def test_template_pagination(self):
        import fc_inventory as inv,io,json
        class Page(io.BytesIO):
            def __init__(self,start,count,token):
                self.headers={'X-Next-Token':token}
                super().__init__(json.dumps([dict(templateID=str(i),buildID=str(i),public=False)
                                             for i in range(start,start+count)]).encode())
        opener=Mock()
        opener.open.side_effect=[Page(0,100,'cursor+1'),Page(100,12,None)]
        with patch.object(inv,'fc_options',return_value=dict(api_url='https://example.invalid',api_key='fixture')),patch.object(inv.urllib.request,'build_opener',return_value=opener):
            self.assertEqual(len(inv.inventory()),112)
            self.assertTrue(opener.open.call_args.args[0].full_url.endswith('?nextToken=cursor%2B1'))

    def test_only_pre_model_initialization_is_eligible(self):
        from recovery import candidate
        row=dict(state='failed',sample=1,failure=dict(source='sandbox',code='harness_error'),
                 error='FC sandbox initialization failed',stats=dict(model=dict(calls=0),tools=dict(calls=0)))
        self.assertTrue(candidate(row))
        for change in [dict(state='completed'),dict(error='length'),dict(error='patch export failed'),
                       dict(stats={}),dict(sample=2),dict(stats=dict(model=dict(calls=1),tools=dict(calls=0))),
                       dict(stats=dict(model=dict(calls=0),tools=dict(calls=1)))]:
            self.assertFalse(candidate(dict(row,**change)))

    def test_unavailable_tool_must_have_exact_paired_rejection(self):
        from fc_run import rejected_tools
        call=dict(role='assistant',content=[dict(type='toolCall',name='missing',id='id')])
        denied=dict(role='toolResult',toolName='missing',toolCallId='id',isError=True,
                    content=[dict(type='text',text='Tool missing not found')])
        self.assertEqual(rejected_tools([call,denied],set()),1)
        self.assertRaises(ValueError,rejected_tools,[call],set())
        for change in (dict(isError=False),dict(toolName='other'),dict(content=[])):
            self.assertRaises(ValueError,rejected_tools,[call,dict(denied,**change)],set())

    def test_budget_abort_requires_finished_export(self):
        from fc_run import budget_terminal
        row=dict(state='failed',failure=dict(source='sandbox',code='harness_error'))
        spec=dict(tool_profile='automationbench_api',max_steps=50)
        receipt=dict(status='finished',export_ok=True,world_state_sha256='f'*64,steps=50,step_limit_reached=True)
        self.assertTrue(budget_terminal(row,spec,receipt))
        for change in (dict(steps=49),dict(status='running'),dict(export_ok=False),dict(world_state_sha256=None)):
            self.assertFalse(budget_terminal(row,spec,dict(receipt,**change)))
        self.assertTrue(budget_terminal(row,spec,dict(receipt,steps=46,step_limit_reached=False,budget_exhausted=True)))
        self.assertFalse(budget_terminal(dict(row,failure={}),spec,receipt))

    def test_rolling_admission(self):
        from recovery import allocation
        ids=[str(i) for i in range(200)]
        history=[dict(run_id='r',case_ids=ids[:110])]
        rows={c:dict(state='queued') for c in ids[:110]}
        live=set(ids[:109])
        self.assertEqual(allocation(ids,history,[(False,rows)],live,22)[2],ids[110:128])
        self.assertEqual(allocation(ids,history,[(False,rows)],live,1)[2],[])
        self.assertEqual(allocation(ids,history,[(False,rows)],live,3)[2],ids[110:112])
        self.assertEqual(allocation(ids,history,[(False,rows)],live,22,{('r',ids[109])})[2],ids[110:128])
        self.assertEqual(allocation(ids,history,[(False,rows)],live,1,{('old',ids[109])})[2],[])
        live.add(ids[109])
        self.assertEqual(allocation(ids,history,[(False,rows)],live,22)[2],ids[110:128])
        for cid in ids[:10]:
            rows[cid]['state']='completed'
            live.remove(cid)
        self.assertEqual(allocation(ids,history,[(False,rows)],live,22)[2],ids[110:132])
        self.assertRaises(ValueError,allocation,ids,history,[(False,rows)],{'unknown'},22)

    def test_scope_and_upload(self):
        self.assertEqual(len(deep.approved()),113)
        self.assertEqual(len(deep.SKIP),0)
        for cid in deep.approved():
            options,data=deep_case(cid,'unused')
            self.assertEqual(set(data),{'instruction.md'})
            self.assertEqual(options['patch_source'],'committed')
            self.assertEqual(options['timeout_sec'],10800)

    def test_independent_locks(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(deep,'PRIVATE',Path(tmp)):
            with deep.locked('import'),deep.locked('evaluation'):
                with self.assertRaises(BlockingIOError):
                    with deep.locked('import'):pass
                with self.assertRaises(BlockingIOError):
                    with deep.locked('evaluation'):pass

    def test_same_digest_independent_tags(self):
        ids=list(deep.approved()[1:])
        m=dict(batch_id='sample',requested_instances=ids)
        self.assertEqual(len(set(t.image_batch(m,i) for i in ids)),112)

    def test_scale_requires_both(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(t,'G2',Path(tmp)),patch.object(t,'retained',return_value={'a':'x'}):
            for verified,retired in [(False,True),(True,False),(True,True)]:
                def load(path):
                    return {'import/verified.json':{'verified':{'a':'x'} if verified else {}},
                            'pilot/templates.json':{'status':'retired' if retired else 'ready'},
                            'pilot/verified.json':{'passed':True}}[str(path.relative_to(tmp))]
                with patch.object(t,'read',side_effect=load):
                    if verified and retired:self.assertEqual(len(t.scope(Path(tmp)/'scale')[2]),112)
                    else:self.assertRaises(ValueError,t.scope,Path(tmp)/'scale')

    def test_parallel_retirement(self):
        for fault in ('none','original','foreign','pending','template','run','sandbox','unconfirmed','collision'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as tmp,patch.object(t,'G2',Path(tmp)),patch('operations.event'):
                root=Path(tmp)
                folder=root/'pilot'
                cid=deep.approved()[0]
                digest='sha256:'+'a'*64
                originals={cid:digest,'incoming':'sha256:'+'b'*64}
                batch='f5-test'
                build='12345678-1234-1234-1234-123456789012'
                tag='v2r1-'+digest[7:19]+'-'+batch
                auto=t.fc_build_tag(build)
                item=dict(batch_id=batch,repo_id='repo',instance_id=cid,source_digest=digest,tag=tag,
                    tag_before=dict(code='IMAGE_NOT_EXIST',digest=None),template_alias='alias',template_id='mine',
                    build_id=build,fc_build_tag=auto,derived_digest=digest,fc_build_digest=digest,private_confirmed_at='ok')
                if fault=='collision':item['tag']='incoming'
                m=dict(batch_id=batch,repo_id='repo',requested_instances=[cid],pre_existing_tids=sorted(t.PROTECTED),
                    pre_existing_tags=[cid],original_digests=originals,status='ready',items=[item])
                t.save(folder/'templates.json',m)
                t.save(root/'import/progress.json',dict(verified={cid:digest}))
                t.save(folder/'results.json',[dict(id=cid,score=0,termination_http=200 if fault=='unconfirmed' else 404)])
                t.save(folder/'verified.json',dict(passed=True,batch_id=batch,pending_retries=['x'] if fault=='pending' else [],
                    results_sha256=sha((folder/'results.json').read_bytes())))
                live={key:{} for key in t.PROTECTED}
                live['mine']=dict(public=False,aliases=['alias'],build_id='other' if fault=='template' else build)
                tags={cid:'bad' if fault=='original' else digest,tag:digest,auto:digest}
                if fault=='foreign':tags['foreign']=digest
                calls=[]
                def delete(method,path):
                    calls.append(path)
                    live.pop('mine')
                    tags['incoming']=originals['incoming']
                    return 204
                def delete_tag(method,repo_id,tag):
                    calls.append(tag)
                    tags.pop(tag)
                    return Mock(code='success')
                acr=Mock()
                acr.repository.return_value='repo'
                acr.call.side_effect=delete_tag
                with patch.multiple(t,retained=lambda:originals,ACR=lambda:acr,inventory=lambda:copy.deepcopy(live),
                        tags=lambda *_:dict(tags),fc=delete,active_runs=lambda:['x'] if fault=='run' else [],
                        live_sandboxes=lambda:['s'] if fault=='sandbox' else [],
                        live_tag=lambda a,r,k:dict(code='success',digest=tags[k])):
                    if fault=='none':
                        t.retire(folder)
                        self.assertEqual(tags,originals)
                        self.assertEqual(calls,['/templates/mine',tag,auto])
                    else:
                        self.assertRaises(ValueError,t.retire,folder)
                        self.assertEqual(calls,[])


if __name__=='__main__':unittest.main()

