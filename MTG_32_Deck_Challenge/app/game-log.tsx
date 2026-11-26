'use client';
import {useState} from 'react';
import {Plus,Check,ChevronLeft,RotateCcw,Pencil,Trash2,RefreshCw} from 'lucide-react';
import type {Deck} from '../lib/seed';
import {formatGameDate,gameStats,localDate,resultLabels,results,validateGameInput,type Game,type GameInput,type GameResult} from '../lib/games';
import {readSiteJson,SiteResponseError} from '../lib/site-response';
type Draft=Omit<GameInput,'result'>&{id:string;deckId:number;revision?:number;result:GameResult|''};
type Props={deck:Deck;games:Game[];disabled:boolean;onChanged:()=>Promise<boolean>;onBusyChange:(busy:boolean)=>void};
const emptyOpponent=()=>({name:'',commander:'',won:false});
export default function GameLog({deck,games,disabled,onChanged,onBusyChange}:Props){
  const [draft,setDraft]=useState<Draft|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[reopen,setReopen]=useState(false),[notice,setNotice]=useState(''),[showRemoved,setShowRemoved]=useState(false),[removeId,setRemoveId]=useState<string|null>(null);
  const stats=gameStats(games);const visible=games.filter(g=>showRemoved||!g.deletedAt);
  function start(){setDraft({id:crypto.randomUUID(),deckId:deck.id,playedOn:localDate(),result:'',playerCount:4,startingPosition:null,turns:null,durationMinutes:null,opponents:Array.from({length:3},emptyOpponent),winCondition:'',notes:''});setError('');setNotice('');setReopen(false);}
  function edit(g:Game){setDraft({...g,opponents:Array.from({length:g.playerCount-1},(_,i)=>g.opponents[i]?{...g.opponents[i]}:emptyOpponent())});setError('');setNotice('');setReopen(false);}
  function setLoading(value:boolean){setBusy(value);onBusyChange(value);}
  function fail(e:unknown){setError(e instanceof Error?e.message:'The game could not be saved.');setReopen(e instanceof SiteResponseError&&e.reopen);}
  async function save(){
    if(!draft||busy)return;setError('');setNotice('');setReopen(false);
    let input:GameInput;try{input=validateGameInput(draft);}catch(e){fail(e);return;}
    setLoading(true);
    try{
      const exists=games.some(g=>g.id===draft.id);
      const response=await fetch('/api/games',{method:exists?'PUT':'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify({...input,id:draft.id,deckId:deck.id,revision:draft.revision})});
      await readSiteJson(response);setDraft(null);
      const refreshed=await onChanged();setNotice(refreshed?'Game saved. Record updated.':'Game saved. Refresh the tracker to reload its history.');
    }catch(e){fail(e);}finally{setLoading(false);}
  }
  async function change(g:Game,restore:boolean){
    if(busy)return;setError('');setNotice('');setLoading(true);setReopen(false);
    try{
      const response=await fetch('/api/games',{method:restore?'PATCH':'DELETE',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify({id:g.id,revision:g.revision})});
      await readSiteJson(response);await onChanged();setRemoveId(null);setNotice(restore?'Game restored. Record updated.':'Game removed from the record. Enable “Show removed games” to restore it.');
    }catch(e){fail(e);}finally{setLoading(false);}
  }
  function number(value:string){return value===''?null:Number(value);}
  const editing=draft&&games.some(g=>g.id===draft.id);
  return <section className="game-log" aria-label="Deck games">
    <div className="game-heading"><div><h3>Games & playtests</h3><p>Keep a record of this deck at the table.</p></div>{!draft&&<button type="button" className="primary" disabled={disabled||busy||deck.status==='Open'} onClick={start}><Plus size={15}/>Log game</button>}</div>
    <div className="game-stats"><div><b>{stats.total}</b><span>Games played</span></div><div><b>{stats.wins}–{stats.losses}–{stats.draws}</b><span>Wins · losses · draws</span></div><div><b>{stats.winRate===null?'—':stats.winRate+'%'}</b><span>Win rate</span></div></div>
    <p className="editor-hint">Win rate = wins ÷ completed games, including draws. {stats.unfinished} unfinished game{stats.unfinished===1?'':'s'} excluded. Logging games does not change lifecycle or milestone checks.</p>
    {deck.status==='Open'&&<p className="editor-hint">Assign this slot and save the deck before logging games.</p>}
    {notice&&<div className="game-notice" role="status"><Check size={15}/>{notice}</div>}
    {error&&<div className="error" role="alert">{error}{reopen&&<p><a href="https://nicholas-thirty-two-decks.redfox15.chatgpt.site/" target="_top">Reopen private tracker</a></p>}</div>}
    {draft?<div className="game-form">
      <div className="game-form-title"><h3>{editing?'Edit game':'Log a game'}</h3><button type="button" className="text-button" disabled={busy} onClick={()=>{setDraft(null);setError('');}}><ChevronLeft size={13}/>Back to history</button></div>
      <div className="form-row"><label>Game date<input aria-label="Game date" type="date" value={draft.playedOn} disabled={busy} onChange={e=>setDraft({...draft,playedOn:e.target.value})}/></label><label>Result<select aria-label="Game result" value={draft.result} disabled={busy} onChange={e=>setDraft({...draft,result:e.target.value as GameResult,opponents:draft.opponents.map(o=>({...o,won:e.target.value==='loss'?o.won:false}))})}><option value="">Choose result…</option>{results.map(r=><option key={r} value={r}>{resultLabels[r]}</option>)}</select></label></div>
      <div className="form-row"><label>Players, including you<input aria-label="Players, including you" type="number" min={2} max={16} value={draft.playerCount} disabled={busy} onChange={e=>{const count=Number(e.target.value);setDraft({...draft,playerCount:count,startingPosition:draft.startingPosition&&draft.startingPosition>count?null:draft.startingPosition,opponents:Array.from({length:Math.min(15,Math.max(0,count-1))},(_,i)=>draft.opponents[i]||emptyOpponent())});}}/></label><label>Starting position (optional)<input aria-label="Starting position" type="number" min={1} max={draft.playerCount} value={draft.startingPosition??''} disabled={busy} placeholder="e.g. 2" onChange={e=>setDraft({...draft,startingPosition:number(e.target.value)})}/></label></div>
      <div className="form-row"><label>Ending turn (optional)<input aria-label="Ending turn" type="number" min={1} max={1000} value={draft.turns??''} disabled={busy} placeholder="e.g. 8" onChange={e=>setDraft({...draft,turns:number(e.target.value)})}/></label><label>Minutes (optional)<input aria-label="Game duration in minutes" type="number" min={1} max={1440} value={draft.durationMinutes??''} disabled={busy} placeholder="e.g. 75" onChange={e=>setDraft({...draft,durationMinutes:number(e.target.value)})}/></label></div>
      <details className="game-opponents" open><summary>Opponents <span>Optional · names, decks, or both</span></summary>{draft.opponents.map((o,i)=><div className="opponent-row" key={i}><span>{i+1}</span><input aria-label={`Opponent ${i+1} name`} placeholder="Player / nickname" maxLength={100} disabled={busy} value={o.name} onChange={e=>setDraft({...draft,opponents:draft.opponents.map((v,j)=>j===i?{...v,name:e.target.value}:v)})}/><input aria-label={`Opponent ${i+1} commander or deck`} placeholder="Commander / deck" maxLength={200} disabled={busy} value={o.commander} onChange={e=>setDraft({...draft,opponents:draft.opponents.map((v,j)=>j===i?{...v,commander:e.target.value}:v)})}/>{draft.result==='loss'&&<label className="opponent-winner"><input type="checkbox" aria-label={`Opponent ${i+1} won`} disabled={busy} checked={o.won} onChange={e=>setDraft({...draft,opponents:draft.opponents.map((v,j)=>j===i?{...v,won:e.target.checked}:v)})}/>Winner</label>}</div>)}</details>
      <label className="game-field">How the game ended (optional)<input aria-label="Win condition" maxLength={300} placeholder="Combat, a combo, life drain…" value={draft.winCondition} disabled={busy} onChange={e=>setDraft({...draft,winCondition:e.target.value})}/></label>
      <label className="game-field">Game notes & next changes<textarea aria-label="Game notes" rows={5} maxLength={5000} placeholder="What worked? What stalled? Mulligans, missed land drops, cards to change…" value={draft.notes} disabled={busy} onChange={e=>setDraft({...draft,notes:e.target.value})}/></label>
      <p className="editor-hint">Save game adds to history immediately. Deck details and notes are saved separately.</p>
      <div className="game-save"><button type="button" className="outline" disabled={busy} onClick={()=>{setDraft(null);setError('');}}>Cancel game</button><button type="button" className="primary" disabled={busy||disabled} onClick={save}>{busy?'Saving…':editing?'Save game changes':'Save game'}<Check size={15}/></button></div>
    </div>:<>
      <div className="game-history-heading"><h3>Game history</h3><button type="button" className="text-button" disabled={busy} onClick={async()=>{setLoading(true);try{if(await onChanged())setError('');}finally{setLoading(false);}}}><RefreshCw size={12}/>Refresh</button>{games.some(g=>g.deletedAt)&&<label><input type="checkbox" checked={showRemoved} onChange={e=>setShowRemoved(e.target.checked)}/>Show removed games</label>}</div>
      {!visible.length&&<div className="empty-list">No games logged yet. Record a real game or playtest to start this deck’s history.</div>}
      {visible.map(g=><article key={g.id} className={'game-entry '+(g.deletedAt?'game-removed':'')}><div className="game-entry-top"><span className={'game-result '+g.result}>{resultLabels[g.result]}</span><b>{formatGameDate(g.playedOn)}</b><span>{g.playerCount} players</span>{g.deletedAt&&<small>Removed</small>}</div><p className="game-context">{[g.startingPosition?'Seat '+g.startingPosition:'',g.turns?'Ended turn '+g.turns:'',g.durationMinutes?g.durationMinutes+' min':''].filter(Boolean).join(' · ')||'No additional game details'}</p>
      {g.opponents.length>0&&<ul className="opponent-list">{g.opponents.map((o,i)=><li key={i}><b>{o.name||'Opponent'}</b>{o.commander&&<span> · {o.commander}</span>}{o.won&&<em>Winner</em>}</li>)}</ul>}
      {g.winCondition&&<p className="game-ending">Ending: {g.winCondition}</p>}{g.notes&&<p className="game-notes">{g.notes}</p>}
      {(g.recordedDeckName!==deck.name||g.recordedCommander!==deck.commander)&&<p className="editor-hint">Recorded as {g.recordedDeckName} · {g.recordedCommander||'Commander unrecorded'}</p>}
      <div className="game-entry-actions">{g.deletedAt?<button type="button" className="outline" disabled={busy} onClick={()=>change(g,true)}><RotateCcw size={13}/>Restore game</button>:<><button type="button" className="text-button" disabled={busy} onClick={()=>edit(g)}><Pencil size={12}/>Edit</button>{removeId===g.id?<><span>Remove from this deck’s record?</span><button type="button" className="outline" disabled={busy} onClick={()=>change(g,false)}>Remove game</button><button type="button" className="outline" onClick={()=>setRemoveId(null)}>Keep game</button></>:<button type="button" className="text-button" disabled={busy} onClick={()=>setRemoveId(g.id)}><Trash2 size={12}/>Remove</button>}</>}</div>
      </article>)}
    </>}
  </section>;
}
