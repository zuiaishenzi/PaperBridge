/* Run actual plugin import finalization without modifying a Zotero library. */
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const calls=[];let fail=false;
const context=vm.createContext({console,Set,Map,PaperBridgeService:{request:async(method,path,body)=>{
  calls.push({method,path,body});
  if(fail)throw new Error('attachment is locked');
  return {output:'storage/ABCD/Nahvi-1994-mono.pdf',outputs:{chinese:'storage/ABCD/Nahvi-1994-mono.pdf'},import_cleanup:{status:'completed',verified:true}};
}}});
vm.runInContext(fs.readFileSync('zotero/bootstrap.js','utf8'),context);
(async()=>{
 const result={output:'source/Nahvi-1994-mono.pdf'},imports=[{exported:result.output,imported:'storage/ABCD/Nahvi-1994-mono.pdf'}];
 await context.finalizeImportedJob('job-1',result,imports);
 assert.equal(calls[0].method,'POST');assert.equal(calls[0].path,'/jobs/job-1/finalize-import');
 assert.strictEqual(calls[0].body.imports,imports);assert.equal(result.output,imports[0].imported);
 fail=true;await context.finalizeImportedJob('job-2',result,imports);
 assert.equal(result.import_cleanup.status,'pending');assert.equal(result.output,imports[0].imported);
 assert.match(result.import_cleanup.error,/locked/);
 console.log('Plugin import confirmation, managed output paths and nonfatal cleanup failure passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
