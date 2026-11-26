export type CardZone = 'main' | 'commander' | 'sideboard' | 'maybeboard';
export type CardEntry = { name: string; quantity: number; zone: CardZone };
export type DecklistSnapshot = {
  entries: CardEntry[];
  source: 'text' | 'archidekt';
  sourceUrl: string;
  sourceName: string;
  importedAt: string;
};
export const zones: CardZone[] = ['commander', 'main', 'sideboard', 'maybeboard'];
export const zoneNames: Record<CardZone, string> = { commander: 'Commander', main: 'Main deck', sideboard: 'Sideboard', maybeboard: 'Maybeboard' };
export function deckTotals(entries: CardEntry[]) {
  return entries.reduce((t, e) => {
    t[e.zone] += e.quantity;
    t.total += e.quantity;
    if (e.zone === 'main' || e.zone === 'commander') t.deck += e.quantity;
    return t;
  }, { main: 0, commander: 0, sideboard: 0, maybeboard: 0, total: 0, deck: 0 });
}
export function normalizeArchidektUrl(value: string): string {
  if (!value.trim()) return '';
  let u: URL;
  try { u = new URL(value.trim()); } catch { throw Error('Enter a full Archidekt deck URL, such as https://archidekt.com/decks/12345/deck_name.'); }
  if (u.protocol !== 'https:' || !['archidekt.com', 'www.archidekt.com'].includes(u.hostname) || u.username || u.password || u.port) {
    throw Error('Use an https://archidekt.com/decks/… link.');
  }
  const match = u.pathname.match(/^\/decks\/([1-9]\d{0,11})(?:\/[^/]*)?\/?$/);
  if (!match) throw Error('That is not an Archidekt deck URL. Open a deck and copy its /decks/… link.');
  return `https://archidekt.com/decks/${match[1]}`;
}
export function validateEntries(value: unknown): CardEntry[] {
  if (!Array.isArray(value) || value.length > 1000) throw Error('A decklist may contain at most 1,000 rows.');
  const entries = value.map(e => {
    if (!e || typeof e.name !== 'string' || !e.name.trim() || e.name.length > 250 || /[\u0000-\u001f]/.test(e.name) ||
      !Number.isInteger(e.quantity) || e.quantity < 1 || e.quantity > 1000 || !zones.includes(e.zone)) throw Error('Each card needs a name, a positive quantity, and a valid section.');
    return { name: e.name.trim(), quantity: e.quantity, zone: e.zone as CardZone };
  });
  if (deckTotals(entries).total > 10000) throw Error('A decklist may contain at most 10,000 cards.');
  return entries;
}
export function validateSnapshot(value: unknown): DecklistSnapshot | null {
  if (value === null || value === undefined) return null;
  const s = value as DecklistSnapshot;
  if (!['text', 'archidekt'].includes(s.source) || typeof s.sourceName !== 'string' || s.sourceName.length > 250 ||
      typeof s.sourceUrl !== 'string' || typeof s.importedAt !== 'string' || s.importedAt.length > 40 || !Number.isFinite(Date.parse(s.importedAt))) throw Error('Invalid decklist snapshot. Preview the import again.');
  const sourceUrl = normalizeArchidektUrl(s.sourceUrl);
  if (s.source === 'archidekt' && !sourceUrl) throw Error('An Archidekt snapshot needs its source URL.');
  const entries = validateEntries(s.entries);
  if (!entries.length) throw Error('The decklist is empty. Use Remove saved list to clear it.');
  return { entries, source: s.source, sourceUrl, sourceName: s.sourceName, importedAt: s.importedAt };
}
function mergeEntries(entries: CardEntry[]) {
  const merged = new Map<string, CardEntry>();
  for (const e of entries) {
    const key = `${e.zone}:${e.name.toLocaleLowerCase()}`;
    const old = merged.get(key);
    if (old) old.quantity += e.quantity;
    else merged.set(key, { ...e });
  }
  return validateEntries([...merged.values()]);
}
function zoneFrom(text: string, fallback: CardZone = 'main'): CardZone {
  const s = text.trim().toLowerCase().replace(/\{[^}]*\}/g,'').replace(/[\[\]#:_-]/g, ' ').trim();
  if (/^(commander|commanders|command zone)$/.test(s)) return 'commander';
  if (/^(sideboard|side board|companion)$/.test(s)) return 'sideboard';
  if (/^(maybeboard|maybe board|considering|considerations)$/.test(s)) return 'maybeboard';
  if (/^(main|main deck|maindeck|deck)$/.test(s)) return 'main';
  return fallback;
}
// RFC 4180-style quoting, including commas, doubled quotes and multiline text fields.
function csvRows(text: string): string[][] {
  const rows: string[][] = []; let row: string[] = [], field = '', quoted = false;
  for (let i=0; i<text.length; i++) {
    const c=text[i];
    if(c==='"') { if(quoted&&text[i+1]==='"'){field+='"';i++;}else if(quoted||field.trim()===''){quoted=!quoted;}else field+=c; }
    else if(c===','&&!quoted){row.push(field);field='';}
    else if((c==='\n'||c==='\r')&&!quoted){if(c==='\r'&&text[i+1]==='\n')i++;row.push(field);if(row.some(x=>x.trim()))rows.push(row);row=[];field='';}
    else field+=c;
  }
  if(quoted)throw Error('The CSV has an unclosed quoted field. Upload the complete export.');
  row.push(field);if(row.some(x=>x.trim()))rows.push(row);
  return rows;
}
export function parseDeckText(raw: string): CardEntry[] {
  if (typeof raw !== 'string' || raw.length > 200000) throw Error('Use a text or CSV decklist smaller than 200 KB.');
  const text=raw.replace(/^\uFEFF/, '').trim();
  if(!text)throw Error('Paste a decklist or choose a TXT/CSV file first.');
  const lines=text.split(/\r?\n/); const entries:CardEntry[]=[]; const errors:string[]=[];
  // A quantity/name CSV or a header with a name/card column is distinct from commas in card names.
  const first=lines.find(l=>l.trim())||'';
  const csv = /^(?:"?\d+"?\s*,|[^\n]*\b(?:quantity|qty|count|card name|card_name|name)\b[^\n]*,)/i.test(first);
  if(csv){
    const rows=csvRows(text);const header=rows[0].map(c=>c.trim().toLowerCase().replace(/[_\s-]/g,''));
    const nameIndex=header.findIndex(c=>['name','cardname','card'].includes(c));
    const hasHeader=nameIndex>=0;
    const qtyIndex=hasHeader?header.findIndex(c=>['quantity','qty','count','amount'].includes(c)):0;
    const categoryIndex=hasHeader?header.findIndex(c=>['category','categories','section','board'].includes(c)):-1;
    const commanderIndex=hasHeader?header.findIndex(c=>['commander','iscommander'].includes(c)):-1;
    rows.slice(hasHeader?1:0).forEach((row,i)=>{
      const name=(row[hasHeader?nameIndex:1]||'').trim();const q=(row[qtyIndex]||'').trim();
      if(!/^\d+$/.test(q)||!name){errors.push(`CSV row ${i+(hasHeader?2:1)}: expected quantity and card name.`);return;}
      const cats=categoryIndex>=0?(row[categoryIndex]||'').replace(/^\[|\]$/g,'').split(/[;,|]/).map(s=>s.trim().replace(/^['"]|['"]$/g,'')):[];
      let zone:CardZone='main';for(const c of cats){const z=zoneFrom(c);if(z!=='main')zone=z;}
      if(commanderIndex>=0&&/^(true|1|yes)$/i.test(row[commanderIndex]||''))zone='commander';
      entries.push({name,quantity:Number(q),zone});
    });
  }else{
    let zone:CardZone='main';
    lines.forEach((line,i)=>{
      const s=line.trim();if(!s||s.startsWith('//'))return;
      const next=zoneFrom(s, 'main');
      if(/^(?:\[|#\s*)?(?:commander[s]?|command zone|side\s?board|companion|maybe\s?board|considering|considerations|main\s?deck|main|deck)(?:\]|:)?$/i.test(s)){zone=next;return;}
      if(s.startsWith('#'))return;
      const m=s.match(/^(?:(SB|MB):\s*)?(\d+)\s*x?\s+(.+)$/i);
      if(!m){errors.push(`Line ${i+1}: use a quantity followed by a card name.`);return;}
      let name=m[3],cardZone:CardZone=m[1]?.toUpperCase()==='SB'?'sideboard':m[1]?.toUpperCase()==='MB'?'maybeboard':zone;
      const tag=name.match(/\s+\[([^\]]+)\]\s*$/);if(tag){for(const category of tag[1].split(',')){cardZone=zoneFrom(category,cardZone);}name=name.slice(0,tag.index).trim();}
      if(/\s+\*CMDR\*\s*$/i.test(name)){cardZone='commander';name=name.replace(/\s+\*CMDR\*\s*$/i,'');}
      // Arena/Archidekt text printing annotations are optional, not part of the name.
      name=name.replace(/\s+\([A-Za-z0-9]{2,10}\)\s+[A-Za-z0-9★*-]+(?:\s+\*F\*)?\s*$/,'').replace(/\s+\*F\*\s*$/,'').trim();
      entries.push({quantity:Number(m[2]),name,zone:cardZone});
    });
  }
  if(errors.length)throw Error(errors.slice(0,5).join(' ') + (errors.length>5?` And ${errors.length-5} more invalid rows.`:''));
  const valid=mergeEntries(entries);if(!valid.length)throw Error('No cards were found in that decklist.');return valid;
}
export function parseArchidektDeck(data: any): CardEntry[] {
  if (!data || !Array.isArray(data.cards) || data.cards.length > 1000) throw Error('Archidekt returned an unsupported deck format. Upload an export instead.');
  if(Array.isArray(data.customCards)&&data.customCards.length)throw Error('This deck includes custom cards. Upload a text export so every card is included.');
  const excluded=new Set((Array.isArray(data.categories)?data.categories:[]).filter((c:any)=>c.includedInDeck===false).map((c:any)=>c.name));
  const entries:CardEntry[]=data.cards.filter((e:any)=>!e.deletedAt).map((e:any)=>{
    const categories: string[]=Array.isArray(e.categories)?e.categories:[];
    let zone:CardZone=categories.some(c=>zoneFrom(c)==='commander')?'commander':'main';
    if(zone!=='commander'&&categories.some(c=>excluded.has(c)||zoneFrom(c)==='maybeboard'||zoneFrom(c)==='sideboard'))zone=categories.some(c=>zoneFrom(c)==='sideboard')?'sideboard':'maybeboard';
    return { name:e.card?.oracleCard?.name, quantity:e.quantity, zone };
  });
  const valid=mergeEntries(validateEntries(entries));if(!valid.length)throw Error('That Archidekt deck has no cards to import.');return valid;
}
export async function fetchArchidektDeck(value: string, request: typeof fetch = (input, init) => fetch(input, init)): Promise<DecklistSnapshot> {
  const sourceUrl=normalizeArchidektUrl(value);if(!sourceUrl)throw Error('Add an Archidekt deck link first.');
  const id=sourceUrl.split('/').pop();
  let response: Response;
  try {response=await request(`https://archidekt.com/api/decks/${id}/`,{headers:{Accept:'application/json'},redirect:'manual',signal:AbortSignal.timeout(15000)});}
  catch (e) {console.error('Archidekt request failed:', e instanceof Error ? e.message : 'Unknown request error');throw Error('Archidekt could not be reached. Try again or upload an export; your saved list is unchanged.');}
  if(!response.ok)throw Error(response.status===429?'Archidekt is rate limiting requests. Wait and try again.':'This deck could not be read from Archidekt. Private decks can be loaded by uploading or pasting an export.');
  if(!response.headers.get('content-type')?.includes('json'))throw Error('Archidekt did not return a decklist. Upload an export instead.');
  const reader=response.body?.getReader();if(!reader)throw Error('Archidekt returned an empty response.');
  const chunks:Uint8Array[]=[];let size=0;
  try{for(;;){const {done,value}=await reader.read();if(done)break;size+=value.byteLength;if(size>6000000){await reader.cancel();throw Error('This Archidekt deck is too large. Upload a text export instead.');}chunks.push(value);}}finally{reader.releaseLock();}
  const bytes=new Uint8Array(size);let offset=0;for(const c of chunks){bytes.set(c,offset);offset+=c.byteLength;}
  let data:any;try{data=JSON.parse(new TextDecoder().decode(bytes));}catch{throw Error('Archidekt returned an unreadable decklist. Upload an export instead.');}
  return { entries:parseArchidektDeck(data),source:'archidekt',sourceUrl,sourceName:typeof data.name==='string'?data.name.slice(0,250):'Archidekt deck',importedAt:new Date().toISOString() };
}
