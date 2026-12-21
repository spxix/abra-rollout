// Exercise the pinned AbraNext parser with synthetic, nonsensitive patch attachments.
import {mkdtemp, writeFile, rm} from 'node:fs/promises'
import {join, resolve} from 'node:path'
import {tmpdir} from 'node:os'
import {pathToFileURL} from 'node:url'
import {execFileSync} from 'node:child_process'
import {strict as assert} from 'node:assert'
const cwd=resolve(process.argv[2])
const head=execFileSync("git",["rev-parse","HEAD"],{cwd,encoding:"utf8"}).trim()
assert.equal(head,"592ad606f5e99c6179feff5ccfc39051836c6135")
const {readInput,digest}=await import(pathToFileURL(join(cwd,"packages/pi/abra-core/general/sandbox.ts")))
const outcomes=[]
for(const patch_source of ["committed","worktree"])for(const reseed of [false,true]){
  const dir=await mkdtemp(join(tmpdir(),"task28-parser-"))
  const prompt="Edit the test project."
  const fixture="isolated placeholder"
  const spec={execution_env:"dind",mode:"solve",instance_id:"focus",artifact_mode:"git_patch",cwd:"/testbed",tools:["bash"],allow_internet:false,prompt_sha256:digest(prompt),image:"docker.io/library/ubuntu@sha256:"+"1".repeat(64),limits:{cpu:2,memory_mib:4096},patch_source}
  try{
    if(reseed){
      spec.pre_solve={file:"init.patch",sha256:digest(fixture)}
      await writeFile(join(dir,"init.patch"),fixture)
    }
    await writeFile(join(dir,"task_spec.json"),JSON.stringify(spec))
    await writeFile(join(dir,"instruction.md"),prompt)
    let outcome="accepted"
    try{await readInput(dir)}catch(err){assert.equal(err.message,"Invalid container lifecycle");outcome="invalid_lifecycle"}
    assert.equal(outcome,patch_source==="committed"&&reseed?"invalid_lifecycle":"accepted")
    outcomes.push({patch_source,reseed,outcome})
  }finally{await rm(dir,{recursive:true})}
}
process.stdout.write(JSON.stringify({commit:head,outcomes},null,2)+"\n")
