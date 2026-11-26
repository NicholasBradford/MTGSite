import assert from 'node:assert/strict';
import vm from 'node:vm';
import fs from 'node:fs';
import ts from 'typescript';
function module(path,dependencies={}){const exports={};const code=ts.transpile(fs.readFileSync(new URL(path,import.meta.url),'utf8'),{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS});vm.runInNewContext(code,{exports,require:n=>dependencies[n],URL,Response,Request,Error});return exports;}
const {readSiteJson,SiteResponseError}=module('../lib/site-response.ts');
assert.equal((await readSiteJson(Response.json({snapshot:{entries:[]}}))).snapshot.entries.length,0);
for(const response of [new Response('<!DOCTYPE html><h1>Log in to access</h1>',{status:403,headers:{'Content-Type':'text/html'}}),new Response('<!DOCTYPE html><h1>Gateway error</h1>',{status:502,headers:{'Content-Type':'text/html'}})]){
 await assert.rejects(()=>readSiteJson(response),e=>e instanceof SiteResponseError&&e.reopen&&!e.message.includes('Unexpected token')&&!e.message.includes('DOCTYPE'));
}
await assert.rejects(()=>readSiteJson(new Response('{',{headers:{'Content-Type':'application/json'}})),/incomplete deck data/);
await assert.rejects(()=>readSiteJson(Response.json({error:'Private deck unavailable'},{status:400})),/Private deck unavailable/);
let received='';
const route=module('../app/api/decklists/route.ts',{'../../../lib/decklists':{fetchArchidektDeck:async url=>{received=url;return {source:'archidekt',entries:[{quantity:1,name:'Test Card',zone:'main'}]};}}});
let r=await route.GET(new Request('https://tracker.test/api/decklists?'+new URLSearchParams({url:'https://archidekt.com/decks/26450631/death_as_a_reagent'})));
assert.equal(r.status,200);assert.match(r.headers.get('Cache-Control'),/no-store/);assert.match(received,/26450631/);assert.equal((await r.json()).snapshot.entries.length,1);
assert.equal((await route.GET(new Request('https://tracker.test/api/decklists'))).status,400);
console.log('Import responses verified: read-only GET, exact deck link, HTML/auth gates, server failures, malformed JSON, and useful error messages.');
