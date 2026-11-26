import assert from 'node:assert/strict';
import vm from 'node:vm';
import fs from 'node:fs';
import ts from 'typescript';
import { DatabaseSync } from 'node:sqlite';
const sqlite = new DatabaseSync(':memory:');
sqlite.exec(fs.readFileSync(new URL('../drizzle/0000_gigantic_gideon.sql', import.meta.url),'utf8').replaceAll('--> statement-breakpoint',''));
const binding = {
 prepare(sql) { return { bind(...values) { return {
  async first() { return sqlite.prepare(sql).get(...values); },
  async all() { return { results:sqlite.prepare(sql).all(...values) }; },
  run() { return {meta:{changes:Number(sqlite.prepare(sql).run(...values).changes)}}; }
 }; }, async all() {return {results:sqlite.prepare(sql).all()};} }; },
 async batch(statements) { sqlite.exec('BEGIN');try {const results=statements.map(s=>s.run());sqlite.exec('COMMIT');return results;}catch(e){sqlite.exec('ROLLBACK');throw e;} }
};
function loadTS(path, modules={}) {
 const code=ts.transpile(fs.readFileSync(new URL(path,import.meta.url),'utf8'),{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS});
 const exports={};vm.runInNewContext(code,{exports,require(name){if(!(name in modules))throw Error(name);return modules[name]},Response,Request,URL,crypto,console,TextDecoder,Uint8Array,AbortSignal,fetch});return exports;
}
const roster=loadTS('../lib/seed.ts');
const lists=loadTS('../lib/decklists.ts');
const handlers=loadTS('../app/api/decks/route.ts',{'cloudflare:workers':{env:{DB:binding}},'../../../lib/seed':roster,'../../../lib/decklists':lists});
const url='http://localhost/api/decks';
async function get() { const r=await handlers.GET();assert.equal(r.status,200);assert.match(r.headers.get('cache-control'),/no-store/);return r.json(); }
async function put(d, headers={}) {return handlers.PUT(new Request(url,{method:'PUT',headers:{'Content-Type':'application/json',...headers},body:typeof d==='string'?d:JSON.stringify(d)}));}
const before=await get();assert.equal(before.decks.length,32);
const open=before.decks.find(d=>d.id===3);assert.equal(open.status,'Open');
assert.equal((await put('{')).status,400);
assert.equal((await put({...open,review:'false'})).status,400);
assert.equal((await put({...open,name:'Assigned with no stage'})).status,400);
assert.equal((await put(open,{Origin:'https://untrusted.example'})).status,403);
assert.equal((await put({...open,status:'Active'})).status,400);
const note='Local integration check: build next after testing.\nPreserve this exact second line.';
const updated={...open,name:'Local test deck',commander:'Local test commander',status:'Brewing',notes:note};
let r=await put(updated);assert.equal(r.status,200,await r.text());
const after=await get();const deck=after.decks.find(d=>d.id===3);
assert.equal(deck.status,'Brewing');assert.equal(deck.notes,note);assert.deepEqual(deck.milestones,[]);assert.equal(deck.revision,open.revision+1);
assert.equal(after.logs.length,before.logs.length+1);assert(after.logs.some(l=>l.deck_id===3&&l.detail.includes(note)&&l.detail.includes('Open → Brewing')));
assert.equal((await put(updated)).status,409);
const concurrent={...deck,notes:'Concurrent save'};
const responses=await Promise.all([put(concurrent),put({...concurrent,notes:'Other concurrent save'})]);
assert.deepEqual(responses.map(r=>r.status).sort(),[200,409]);
const raced=await get();assert.equal(raced.logs.length,after.logs.length+1);
const latest=raced.decks.find(d=>d.id===3);
assert.equal((await put({...open,revision:latest.revision})).status,200);
const final=await get();const restored=final.decks.find(d=>d.id===3);
assert.equal(restored.status,'Open');assert.equal(restored.name,'');assert.equal(restored.notes,'');
console.log('API verified: persistence across reads, exact multiline notes, atomic history, invalid input, cross-origin rejection, stale and simultaneous edit protection. Test slot restored.');

// New decklist fields round-trip without changing lifecycle or existing notes.
const assigned=(await get()).decks.find(d=>d.id===6);
const snapshot={entries:[{name:'Sol Ring',quantity:1,zone:'main'},{name:'Island',quantity:10,zone:'main'}],source:'text',sourceName:'Test import',sourceUrl:'',importedAt:new Date().toISOString()};
assert.equal((await put({...assigned,archidektUrl:'https://archidekt.com/decks/1/test?ignored=1',decklist:snapshot})).status,200);
let withList=await get();let record=withList.decks.find(d=>d.id===6);
assert.equal(record.archidektUrl,'https://archidekt.com/decks/1');assert.deepEqual(record.decklist,snapshot);
assert.equal(record.status,assigned.status);assert.equal(record.notes,assigned.notes);assert.deepEqual(record.milestones,assigned.milestones);
assert(withList.logs.some(l=>l.deck_id===6&&l.detail.includes('11 cards')));
const oldClient={...record,notes:'An older client edited only notes'};delete oldClient.decklist;delete oldClient.archidektUrl;
assert.equal((await put(oldClient)).status,200);
record=(await get()).decks.find(d=>d.id===6);assert.deepEqual(record.decklist,snapshot);assert.equal(record.archidektUrl,'https://archidekt.com/decks/1');
assert.equal((await put({...record,archidektUrl:'javascript:alert(1)'})).status,400);
assert.equal((await put({...record,decklist:{...snapshot,entries:[{name:'Island',quantity:0,zone:'main'}]}})).status,400);
assert.equal((await put({...record,status:'Open',name:'',commander:'',milestones:[]})).status,400);
assert.equal((await put({...record,decklist:null,archidektUrl:''})).status,200);
record=(await get()).decks.find(d=>d.id===6);assert.equal(record.decklist,null);assert.equal(record.archidektUrl,'');
console.log('Decklist API verified: canonical links, persisted card snapshots, audit history, lifecycle preservation, safe URLs, explicit removal, and older-client compatibility.');
