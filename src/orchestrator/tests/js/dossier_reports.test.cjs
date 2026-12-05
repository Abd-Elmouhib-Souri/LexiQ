const assert=require('node:assert/strict');
const fs=require('node:fs');const vm=require('node:vm');const path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../../web_ui/index.html'),'utf8');
const start=html.indexOf('  function dossierReportValue(');
const end=html.indexOf("  $('analyzeDossier').addEventListener",start);
const escapeHtml=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&#39;');
const context=vm.createContext({escapeHtml});
vm.runInContext(html.slice(start,end)+';this.render=dossierAnalysisHtml;',context);
const report={case_id:'case',legal_conclusion:null,lawyer_validated:false,
 sections:[{section_id:'S7-01',title:'Observations',content:[{contractual_salary:'641.013',printed_salary:'500.000',missing:null,uncertainty:'Date inconnue'}]}],
 original_response:{secret:'RAW-SHOULD-NOT-RENDER'}};
const result={status:'complete',analysis:{case_id:'case',legal_conclusion:null,lawyer_validated:false,deliverable_s7:report,report_s8:report}};
let rendered=context.render(result,'case');
assert(rendered.includes('641.013')&&rendered.includes('500.000'));
assert(rendered.includes('Non renseigné')&&rendered.includes('Date inconnue'));
assert(!rendered.includes('RAW-SHOULD-NOT-RENDER'));
const attack=JSON.parse(JSON.stringify(result));attack.analysis.report_s8.sections[0].content='<img src=x onerror=alert(1)>';
rendered=context.render(attack,'case');assert(!rendered.includes('<img'));assert(rendered.includes('&lt;img'));
assert.throws(()=>context.render(result,'other'));
for(const key of ['lawyer_validated','legal_conclusion']) {
 const bad=JSON.parse(JSON.stringify(result));bad.analysis.report_s8[key]=key==='lawyer_validated'?true:'Dû';
 assert.throws(()=>context.render(bad,'case'));
}
assert(context.render({status:'blocked',blockers:['<script>']},'case').includes('&lt;script&gt;'));
assert(!context.render({status:'blocked',blockers:[]},'case').includes('641.013'));
console.log('8 dossier report display checks passed');
