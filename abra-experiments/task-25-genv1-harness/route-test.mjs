import assert from 'node:assert/strict'
const base = process.argv[2]
const pi=base+'/node_modules/@earendil-works/pi-coding-agent/'
const {streamSimple}=await import(pi+'node_modules/@earendil-works/pi-ai/dist/compat.js')
const {generateSummaryWithUsage}=await import(pi+'dist/core/compaction/compaction.js')
const {routeSummary,auditTransport}=await import(base+'/packages/pi/abra-core/general/request-audit.ts')
let logs=[],bodies=[]
globalThis.fetch=async (url,opt)=>{
  const body=JSON.parse(opt.body)
  bodies.push([body.model,body.reasoning_effort,body.max_completion_tokens,body.max_tokens])
  assert.equal(new Headers(opt.headers).get('authorization'),'Bearer kd-fixture')
  return new Response('data: '+JSON.stringify({id:'test',model:body.model,choices:[{index:0,delta:{content:'test'},finish_reason:'stop'}]})+'\n\ndata: [DONE]\n\n',{headers:{'Content-Type':'text/event-stream'}})
}
process.env.ABRA_SUMMARY_URL='https://kd.invalid/v1'
process.env.ABRA_SUMMARY_API_KEY='kd-fixture'
const session={sessionManager:{getEntries:()=>[],appendCustomEntry:(t,d)=>logs.push(t)},agent:{streamFunction:streamSimple}}
const model={id:'deepseek-v4.1-flash-1214-genv1',api:'openai-completions',provider:'spx-llm',baseUrl:'http://localhost:1111/v1',reasoning:true,thinkingLevelMap:{max:'max'},compat:{requiresReasoningContentOnAssistantMessages:true,supportsDeveloperRole:false,supportsReasoningEffort:true},maxTokens:65536,contextWindow:320000,cost:{input:0,output:0,cacheRead:0,cacheWrite:0},input:['text']}
auditTransport(session)
routeSummary(session)
try{
const result=await generateSummaryWithUsage([],model,16384,'gen-fixture',undefined,undefined,undefined,undefined,'max',session.agent.streamFunction)
assert.equal(result.text,'test')
assert.deepEqual(logs,['abra.http.start','abra.summary','abra.http.headers'])
assert.equal(bodies[0][0],'deepseek-v4.1-flash-1214')
console.log('ok',bodies)
}catch(e){console.error(logs,bodies,e.message);process.exit(1)}
