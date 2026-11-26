import assert from 'node:assert/strict';
import vm from 'node:vm';
import fs from 'node:fs';
import ts from 'typescript';
import {DatabaseSync} from 'node:sqlite';
const db=new DatabaseSync(':memory:');db.exec('PRAGMA foreign_keys=ON');
for(const file of fs.readdirSync(new URL('../drizzle/',import.meta.url)).filter(f=>f.endsWith('.sql')).sort())db.exec(fs.readFileSync(new URL('../drizzle/'+file,import.meta.url),'utf8').replaceAll('--> statement-breakpoint',''));
const binding={prepare(sql){return {bind(...args){return {async first(){return db.prepare(sql).get(...args)},async all(){return {results:db.prepare(sql).all(...args)}},run(){return {meta:{changes:Number(db.prepare(sql).run(...args).changes)}}}}},async all(){return {results:db.prepare(sql).all()}}}},async batch(statements){db.exec('BEGIN');try{const result=statements.map(s=>s.run());db.exec('COMMIT');return result;}catch(e){db.exec('ROLLBACK');throw e;}}};
function load(path,modules={}){const exports={};const code=ts.transpile(fs.readFileSync(new URL(path,import.meta.url),'utf8'),{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS});vm.runInNewContext(code,{exports,require:n=>{if(!(n in modules))throw Error(n);return modules[n]},Response,Request,URL,Error,Date,crypto,console,TextDecoder,Uint8Array,AbortSignal,fetch});return exports;}
const model=load('../lib/games.ts'),roster=load('../lib/seed.ts'),lists=load('../lib/decklists.ts');
const decks=load('../app/api/decks/route.ts',{'cloudflare:workers':{env:{DB:binding}},'../../../lib/seed':roster,'../../../lib/decklists':lists});
const api=load('../app/api/games/route.ts',{'cloudflare:workers':{env:{DB:binding}},'../../../lib/games':model});
const initial=await (await decks.GET()).json();const originalDeck=initial.decks.find(d=>d.id===11);
async function get(deckId){const r=await api.GET(new Request('https://tracker.test/api/games'+(deckId?'?deckId='+deckId:'')));assert.equal(r.status,200);assert.match(r.headers.get('Cache-Control'),/no-store/);return (await r.json()).games;}
async function write(method,value,headers={}){return api[method](new Request('https://tracker.test/api/games',{method,headers:{'Content-Type':'application/json',...headers},body:typeof value==='string'?value:JSON.stringify(value)}));}
const base={id:crypto.randomUUID(),deckId:11,playedOn:'2026-11-17',result:'win',playerCount:4,startingPosition:2,turns:8,durationMinutes:75,opponents:[{name:'Test opponent',commander:'Opponent commander',won:false}],winCondition:'Combat',notes:'Kept a two-land hand.\nTry more card draw next game.'};
assert.equal((await get()).length,0);assert.equal(model.gameStats([]).winRate,null);
let r=await write('POST',base);assert.equal(r.status,201,await r.clone().text());let saved=(await r.json()).game;
assert.equal(saved.recordedDeckName,originalDeck.name);assert.equal(saved.recordedCommander,originalDeck.commander);assert.equal(saved.notes,base.notes);assert.equal(saved.opponents[0].commander,base.opponents[0].commander);
assert.equal((await write('POST',base)).status,200);assert.equal((await get(11)).length,1);
let audit=await (await decks.GET()).json();assert.equal(audit.logs.length,initial.logs.length+1);assert.deepEqual(audit.decks,initial.decks);
for(const patch of [{playerCount:1},{playedOn:'2026-02-31'},{startingPosition:5},{turns:-1},{opponents:[{name:'Other winner',commander:'',won:true}]}])assert.equal((await write('POST',{...base,...patch,id:crypto.randomUUID()})).status,400);
assert.equal((await write('POST',{...base,id:crypto.randomUUID(),deckId:3})).status,400);
assert.equal((await write('POST',base,{Origin:'https://other.test'})).status,403);
assert.equal((await write('POST','{')).status,400);
r=await write('PUT',{...saved,result:'loss',opponents:[{name:'Test opponent',commander:'Other commander',won:true}]});assert.equal(r.status,200);saved=(await r.json()).game;assert.equal(saved.result,'loss');assert.equal(saved.opponents[0].won,true);
assert.equal((await write('PUT',{...saved,revision:0})).status,409);
r=await write('DELETE',{id:saved.id,revision:saved.revision});assert.equal(r.status,200);saved=(await r.json()).game;assert(saved.deletedAt);assert.equal(model.gameStats(await get(11)).total,0);
assert.equal((await write('PUT',saved)).status,409);
r=await write('PATCH',{id:saved.id,revision:saved.revision});assert.equal(r.status,200);saved=(await r.json()).game;assert.equal(saved.deletedAt,null);assert.equal(model.gameStats(await get(11)).losses,1);
for(const result of ['draw','unfinished','win'])assert.equal((await write('POST',{...base,id:crypto.randomUUID(),result})).status,201);
const stats=model.gameStats(await get(11));assert.equal(stats.total,4);assert.equal(stats.wins,1);assert.equal(stats.losses,1);assert.equal(stats.draws,1);assert.equal(stats.unfinished,1);assert.equal(stats.winRate,33);
const concurrent={...base,id:crypto.randomUUID()};const duplicate=await Promise.all([write('POST',concurrent),write('POST',concurrent)]);assert.deepEqual(duplicate.map(r=>r.status).sort(),[200,201]);
let latest=(await get(11)).find(g=>g.id===concurrent.id);
const edits=await Promise.all([write('PUT',{...latest,notes:'Session one'}),write('PUT',{...latest,notes:'Session two'})]);assert.deepEqual(edits.map(r=>r.status).sort(),[200,409]);
const after=await (await decks.GET()).json();assert.deepEqual(after.decks,initial.decks);assert.equal((await get(6)).length,0);
assert.equal(db.prepare('SELECT COUNT(*) AS n FROM games').get().n,5);
console.log('Games verified: migrations, create/read/edit, opponents and winner, date validation, win-rate math, soft removal/restoration, retry deduplication, concurrent edits, atomic audit history, and unchanged deck lifecycle/notes.');
