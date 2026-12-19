// Replay Pi 1.0.0's actual branch projection, prompt composer and OpenAI adapter.
// The synthetic fetch never goes to the network. stdout is a private pipe.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
const pi=process.argv[2]+'/node_modules/@earendil-works/pi-coding-agent/'
const {streamSimple}=await import(pi+'node_modules/@earendil-works/pi-ai/dist/compat.js')
const {compact,prepareCompaction,DEFAULT_COMPACTION_SETTINGS}=await import(pi+'dist/core/compaction/compaction.js')
const {entries,index}=JSON.parse(readFileSync(0,'utf8'))
const cut=entries[index]
const prep=prepareCompaction(entries.slice(0,index),DEFAULT_COMPACTION_SETTINGS)
assert(prep)
assert(prep.firstKeptEntryId===cut.firstKeptEntryId)
assert(prep.tokensBefore===cut.tokensBefore)
const model={id:'deepseek-v4.1-flash-1214-genv1',api:'openai-completions',provider:'spx-llm',baseUrl:'http://127.0.0.1:1/v1',reasoning:true,thinkingLevelMap:{max:'max'},compat:{requiresReasoningContentOnAssistantMessages:true,supportsDeveloperRole:false,supportsReasoningEffort:true},maxTokens:65536,contextWindow:320000,cost:{input:0,output:0,cacheRead:0,cacheWrite:0},input:['text','image']}
const payloads=[]
globalThis.fetch=async (url,opt)=>{
  payloads.push(JSON.parse(opt.body))
  return new Response('data: '+JSON.stringify({id:'test',model:model.id,choices:[{index:0,delta:{content:'SYNTHETIC'},finish_reason:'stop'}]})+'\n\ndata: [DONE]\n\n',{headers:{'Content-Type':'text/event-stream'}})
}
const out=await compact(prep,model,'fixture',undefined,undefined,undefined,'max',streamSimple)
assert(payloads.length===1)
assert(JSON.stringify(out.details)===JSON.stringify(cut.details))
const [prefix,suffix]=out.summary.split('SYNTHETIC')
assert(cut.summary.startsWith(prefix)&&cut.summary.endsWith(suffix))
const observed=cut.summary.slice(prefix.length,cut.summary.length-suffix.length)
process.stdout.write(JSON.stringify({request:payloads[0],observed,prior:prep.previousSummary||'',split:prep.isSplitTurn,before:prep.tokensBefore,input:cut.usage.input+cut.usage.cacheRead+cut.usage.cacheWrite}))
