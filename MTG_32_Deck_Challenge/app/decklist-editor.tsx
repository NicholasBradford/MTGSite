'use client';
import { useRef, useState } from 'react';
import type { Deck } from '../lib/seed';
import { readSiteJson, SiteResponseError } from '../lib/site-response';
import { parseDeckText, validateSnapshot, deckTotals, normalizeArchidektUrl, zoneNames, zones, type DecklistSnapshot } from '../lib/decklists';
import { ArrowUpRight, Download, RefreshCw, Upload, Link2, Check } from 'lucide-react';

type Props = { deck: Deck; onChange: (patch: Partial<Deck>) => void; disabled: boolean };
export default function DecklistEditor({ deck, onChange, disabled }: Props) {
  const [mode,setMode]=useState<'archidekt'|'text'>('archidekt');
  const [text,setText]=useState(''),[fileName,setFileName]=useState('Pasted decklist');
  const [preview,setPreview]=useState<DecklistSnapshot|null>(null),[loading,setLoading]=useState(false),[error,setError]=useState(''),[reopen,setReopen]=useState(false);
  const [search,setSearch]=useState(''),[remove,setRemove]=useState(false);
  const fileInput=useRef<HTMLInputElement>(null);
  let link='';try{link=normalizeArchidektUrl(deck.archidektUrl||'');}catch{}
  const snapshot=deck.decklist, totals=deckTotals(snapshot?.entries||[]), previewTotals=deckTotals(preview?.entries||[]);
  async function load(source:'archidekt'|'text') {
    setLoading(true);setError('');setReopen(false);setPreview(null);
    try {
      if(source==='text') {
        setPreview({entries:parseDeckText(text),source:'text',sourceUrl:'',sourceName:fileName,importedAt:new Date().toISOString()});
      } else {
        const url=normalizeArchidektUrl(deck.archidektUrl||'');
        if(!url)throw Error('Add an Archidekt deck URL first.');
        const r=await fetch('/api/decklists?'+new URLSearchParams({url}),{method:'GET',headers:{Accept:'application/json'},credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(25000)});
        const data=await readSiteJson<{snapshot:DecklistSnapshot}>(r);
        const imported=validateSnapshot(data.snapshot);
        if(!imported)throw Error('No decklist was returned. Please retry.');
        setPreview(imported);
      }
    } catch(e){setError(e instanceof Error?e.message:'The import could not be loaded.');setReopen(e instanceof SiteResponseError&&e.reopen);}
    finally{setLoading(false);}
  }
  async function readFile(file?:File) {
    if(!file)return;
    setError('');setPreview(null);
    if(file.size>200000){setError('Choose a TXT or CSV file smaller than 200 KB.');return;}
    try{setText(await file.text());setFileName(file.name);setMode('text');}catch{setError('That file could not be read. Try again.');}
    if(fileInput.current)fileInput.current.value='';
  }
  function download() {
    if(!snapshot)return;
    const data=zones.map(zone=>`${zoneNames[zone]}\n${snapshot.entries.filter(e=>e.zone===zone).map(e=>`${e.quantity} ${e.name}`).join('\n')}`).join('\n\n');
    const a=document.createElement('a');const url=URL.createObjectURL(new Blob([data],{type:'text/plain'}));a.href=url;a.download=(deck.name||'decklist').replace(/[^a-z0-9_-]/gi,'_')+'.txt';a.click();URL.revokeObjectURL(url);
  }
  return <section className="decklist-editor" aria-label="Decklist and Archidekt">
    <div className="list-section-heading"><div><h3>Decklist & Archidekt</h3><p>Link your list, then load a saved copy to view here.</p></div><Link2 size={20}/></div>
    <label className="decklist-field">Archidekt deck URL
      <input aria-label="Archidekt deck URL" type="text" inputMode="url" maxLength={1000} placeholder="https://archidekt.com/decks/…" value={deck.archidektUrl||''} disabled={disabled||loading} onChange={e=>{onChange({archidektUrl:e.target.value});setPreview(null);setError('');}}/>
    </label>
    <div className="list-actions">
      {link&&<a className="outline" href={link} target="_blank" rel="noopener noreferrer">Open on Archidekt <ArrowUpRight size={14}/></a>}
      <button type="button" className="outline" disabled={disabled||loading||!link} onClick={()=>load('archidekt')}><RefreshCw size={14}/>{loading&&mode==='archidekt'?'Loading…':snapshot?.source==='archidekt'?'Refresh from Archidekt':'Load from Archidekt'}</button>
    </div>
    <p className="editor-hint">Save changes to keep the link. Loading previews a snapshot; later Archidekt edits appear when you refresh. For private decks, upload or paste an export.</p>
    <div className="import-switch" aria-label="Decklist import source">
      <button type="button" aria-pressed={mode==='archidekt'} onClick={()=>{setMode('archidekt');setPreview(null);setError('');}}>Archidekt link</button>
      <button type="button" aria-pressed={mode==='text'} onClick={()=>{setMode('text');setPreview(null);setError('');}}>Paste / upload</button>
    </div>
    {mode==='text'&&<div className="text-import">
      <label className="decklist-field">Paste decklist
        <textarea aria-label="Paste decklist" rows={6} maxLength={200000} disabled={disabled||loading} placeholder={'Commander\n1 Your Commander\n\nMain Deck\n1 Sol Ring\n10 Island'} value={text} onChange={e=>{setText(e.target.value);setFileName('Pasted decklist');setPreview(null);}}/>
      </label>
      <input ref={fileInput} className="file-input" type="file" accept=".txt,.csv,text/plain,text/csv" aria-label="Upload decklist file" onChange={e=>readFile(e.target.files?.[0])}/>
      <div className="list-actions"><button type="button" className="outline" disabled={disabled||loading} onClick={()=>fileInput.current?.click()}><Upload size={14}/>Choose TXT / CSV</button><button type="button" className="outline" disabled={disabled||loading||!text.trim()} onClick={()=>load('text')}>{loading?'Reading…':'Preview import'}</button></div>
      <p className="editor-hint">Quantity + name per line, Arena-style text, or CSV with quantity/name columns. Commander, Sideboard, and Maybeboard sections stay separate. Invalid rows must be corrected before importing.</p>
    </div>}
    {error&&<div className="error" role="alert">{error}{reopen&&<p><a href="https://nicholas-thirty-two-decks.redfox15.chatgpt.site/" target="_top">Reopen private tracker</a></p>}</div>}
    {preview&&<div className="import-preview" role="status">
      <span className="tiny">IMPORT PREVIEW · UNSAVED</span><h3>{preview.sourceName}</h3>
      <p><b>{previewTotals.deck} cards</b> including {previewTotals.commander} commander{previewTotals.commander===1?'':'s'} · {previewTotals.sideboard} sideboard · {previewTotals.maybeboard} maybeboard</p>
      <div className="preview-cards">{preview.entries.map((e,i)=><div key={i}><span>{e.quantity}</span><b>{e.name}</b><small>{zoneNames[e.zone]}</small></div>)}</div>
      <p className="editor-hint">{snapshot?`Replaces the current ${totals.deck}-card snapshot. `:''}Deck name, commander field, lifecycle, notes, and milestone checks stay as they are.</p>
      <div className="list-actions"><button type="button" className="primary" disabled={disabled} onClick={()=>{onChange({decklist:preview});setPreview(null);setSearch('');setRemove(false);}}><Check size={15}/>Use this decklist</button><button type="button" className="outline" onClick={()=>setPreview(null)}>Discard preview</button></div>
    </div>}
    <div className="saved-list-header"><h3>Current decklist {snapshot&&<span>{totals.deck} cards</span>}</h3>{snapshot&&<button type="button" className="outline" onClick={download}><Download size={13}/>TXT</button>}</div>
    {!snapshot?<p className="empty-list">No decklist loaded. A link alone does not import cards.</p>:<>
      <p className="list-provenance">{snapshot.source==='archidekt'?<a href={snapshot.sourceUrl} target="_blank" rel="noopener noreferrer">{snapshot.sourceName} <ArrowUpRight size={11}/></a>:snapshot.sourceName} · Loaded {new Date(snapshot.importedAt).toLocaleString()}</p>
      {snapshot.source==='archidekt'&&snapshot.sourceUrl!==link&&<p className="editor-hint">This snapshot came from a different link. Loading the current link will preview a replacement.</p>}
      <p className="editor-hint">{totals.commander} commander{totals.commander===1?'':'s'} · {totals.main} main deck · {totals.sideboard} sideboard · {totals.maybeboard} maybeboard. Card count does not verify deck legality or readiness.</p>
      <input aria-label="Search saved decklist" placeholder="Find a card in this list…" value={search} onChange={e=>setSearch(e.target.value)}/>
      <div className="saved-cards">{zones.map(zone=>{const rows=snapshot.entries.filter(e=>e.zone===zone&&e.name.toLowerCase().includes(search.toLowerCase()));return rows.length?<section key={zone}><h4>{zoneNames[zone]}</h4>{rows.map((e,i)=><div className="saved-card" key={i}><span>{e.quantity}</span><span>{e.name}</span></div>)}</section>:null;})}{!snapshot.entries.some(e=>e.name.toLowerCase().includes(search.toLowerCase()))&&<p className="editor-hint">No cards match.</p>}</div>
      {remove?<div className="remove-list"><p>Remove this saved snapshot? The Archidekt link stays available.</p><button type="button" className="outline" onClick={()=>{onChange({decklist:null});setRemove(false);}}>Remove saved list</button><button type="button" className="outline" onClick={()=>setRemove(false)}>Keep list</button></div>:<button type="button" className="text-button" disabled={disabled} onClick={()=>setRemove(true)}>Remove saved list…</button>}
    </>}
    <p className="list-save-hint"><Check size={14}/>Use Save changes below to keep your link and decklist.</p>
  </section>;
}
