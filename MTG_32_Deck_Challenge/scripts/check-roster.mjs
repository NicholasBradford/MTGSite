import assert from 'node:assert/strict';
import fs from 'node:fs';
import ts from 'typescript';
const source = fs.readFileSync(new URL('../lib/seed.ts', import.meta.url), 'utf8');
const js = ts.transpile(source, { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 });
const { seed, stages } = await import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'));
assert.deepEqual(stages, ['Assigned','Brewing','Designed','Building','Goldfishing','Playtest','Active']);
assert.equal(seed.length, 32);
assert.deepEqual(seed.map(d=>d.id), Array.from({length:32}, (_,i)=>i+1));
const normalize = s => [...s].sort().join('');
const expected = new Set(Array.from({length:32}, (_,mask)=>normalize([...'WUBRG'].filter((_,i)=>mask&(1<<i)).join('') || 'C')));
assert.deepEqual(new Set(seed.map(d=>normalize(d.identity))), expected);
assert.equal(seed.filter(d=>d.status==='Open').length, 7);
for (const d of seed) {
  assert.equal(d.milestones.length, 0, 'Imported lifecycle must never imply milestone completion');
  assert([...stages,'Open','Paused','Review'].includes(d.status));
  if (d.status === 'Open') assert.equal(d.name + d.commander, '');
}
assert.equal(seed.find(d=>d.id===16).commander, 'Locutus');
assert.equal(seed.find(d=>d.id===16).status, 'Review');
assert.equal(seed.find(d=>d.id===31).status, 'Building');
assert.equal(seed.find(d=>d.id===11).status, 'Playtest');
assert.equal(seed.find(d=>d.id===32).review, true);
console.log('Roster verified: 32 distinct identities, permanent numbering, seven open slots, honest stages, no inferred milestones.');
