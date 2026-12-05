const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const html = fs.readFileSync(path.join(__dirname, '../../web_ui/index.html'), 'utf8');
const start = html.indexOf('  async function readDossierBatch(');
const end = html.indexOf("  $('extractAllDossier').addEventListener", start);
assert(start > 0 && end > start);
const context = vm.createContext({Date, Promise, Array, Error});
vm.runInContext(html.slice(start, end) + '\nthis.runBatch=readDossierBatch;', context);
const runBatch = context.runBatch;
const deferred = () => { let resolve; const promise=new Promise(r=>{resolve=r}); return {promise,resolve}; };
const tick = () => new Promise(r=>setImmediate(r));

(async()=>{
  // Le deuxième résultat arrive sans attendre le premier, avec deux requêtes lancées.
  const first=deferred(), calls=[], updates=[];
  const task=runBatch(['contract','pay'],{
    signal:new AbortController().signal,
    read:doc=>{calls.push(doc);return doc==='contract'?first.promise:Promise.resolve({status:'review',review:{document_id:doc}})},
    update:(doc,message,result)=>updates.push({doc,result}),wait:async()=>{}
  });
  await tick();assert.deepEqual(calls,['contract','pay']);
  assert(updates.some(x=>x.doc==='pay'&&x.result?.review));
  assert(!updates.some(x=>x.doc==='contract'&&x.result?.review));
  first.resolve({status:'review',review:{document_id:'contract'}});await task;
  assert(updates.some(x=>x.doc==='contract'&&x.result?.review));

  // Une erreur de pièce n'annule pas les autres ; les TIMEOUT seuls sont réessayés.
  const retries={}, seen=[];let waits=0;
  await runBatch(['bad','slow','refused'],{
    signal:new AbortController().signal,
    read:async doc=>{
      retries[doc]=(retries[doc]||0)+1;
      if(doc==='bad')throw new Error('Incident isolé');
      if(doc==='refused')return {status:'blocked',message_fr:'Source absente'};
      return retries[doc]===1?{status:'retry_later'}:{status:'review',review:{document_id:doc}};
    },
    update:(doc,message,result)=>seen.push({doc,message,result}),wait:async()=>{waits++}
  });
  assert.equal(retries.bad,1);assert.equal(retries.refused,1);assert.equal(retries.slow,2);assert.equal(waits,1);
  assert(seen.some(x=>x.doc==='slow'&&x.result?.review));
  assert(seen.some(x=>x.doc==='bad'&&x.message==='Incident isolé'));

  // La concurrence est bornée à deux même avec dix pièces.
  let active=0,max=0;
  await runBatch(Array.from({length:10},(_,i)=>i),{
    signal:new AbortController().signal,
    read:async doc=>{active++;max=Math.max(max,active);await tick();active--;return {status:'review',review:{document_id:doc}}},
    update:()=>{},wait:async()=>{}
  });assert.equal(max,2);

  // Arrêter l'attente conserve les résultats déjà terminés et ne lance pas la suite.
  const controller=new AbortController(), cancellation=[];let cancelCalls=0;
  await runBatch(['one','two','three'],{
    signal:controller.signal,
    read:async()=>{cancelCalls++;controller.abort();throw Object.assign(new Error('stop'),{name:'AbortError'})},
    update:(doc,message)=>cancellation.push({doc,message}),wait:async()=>{}
  });assert.equal(cancelCalls,1);assert(cancellation.some(x=>x.message.includes('Attente arrêtée')));

  // Délai borné : un document lent ne tourne pas indéfiniment.
  let now=0,loops=0;const deadlineUpdates=[];
  await runBatch(['timeout'],{
    signal:new AbortController().signal,now:()=>now,
    read:async()=>{loops++;now+=1000000;return {status:'retry_later'}},wait:async()=>{},
    update:(doc,message)=>deadlineUpdates.push(message)
  });assert.equal(loops,1);assert(deadlineUpdates.some(m=>m.includes('toujours en cours')));
  console.log('5 batch extraction scenarios passed');
})().catch(error=>{console.error(error);process.exitCode=1});
