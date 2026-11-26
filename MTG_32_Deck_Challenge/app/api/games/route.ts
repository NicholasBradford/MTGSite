import {env} from 'cloudflare:workers';
import {validateGameInput,resultLabels,type Game,type GameInput} from '../../../lib/games';
export const dynamic='force-dynamic';
const json=(body:unknown,status=200)=>Response.json(body,{status,headers:{'Cache-Control':'no-store'}});
const idValid=(v:unknown)=>typeof v==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(v);
function game(row:any):Game{return {...JSON.parse(row.data),id:row.id,deckId:row.deck_id,revision:row.revision,createdAt:row.created_at,updatedAt:row.updated_at,deletedAt:row.deleted_at};}
export async function GET(req:Request){
  try{
    const db=env.DB;if(!db)return json({error:'Game storage is unavailable.'},503);
    const deckId=new URL(req.url).searchParams.get('deckId');
    if(deckId!==null&&(!/^\d+$/.test(deckId)||Number(deckId)<1||Number(deckId)>32))return json({error:'Choose a valid deck.'},400);
    const sql='SELECT * FROM games'+(deckId!==null?' WHERE deck_id=?':'')+" ORDER BY json_extract(data,'$.playedOn') DESC, created_at DESC, id DESC";
    const query=db.prepare(sql);const rows=deckId!==null?await query.bind(Number(deckId)).all():await query.all();
    return json({games:rows.results.map(game)});
  }catch{return json({error:'Game history could not be loaded. Please retry.'},503);}
}
async function body(req:Request){
  const origin=req.headers.get('Origin');if(origin&&origin!==new URL(req.url).origin)throw {status:403,message:'Request origin is not allowed.'};
  if(!req.headers.get('Content-Type')?.startsWith('application/json'))throw {status:415,message:'Send JSON game details.'};
  const text=await req.text();if(text.length>40000)throw {status:413,message:'The game entry is too large.'};
  try{return JSON.parse(text);}catch{throw {status:400,message:'Invalid game details. No changes were saved.'};}
}
async function mutate(req:Request,action:'create'|'edit'|'remove'|'restore'){
  try{
    const d=await body(req);const db=env.DB;if(!db)return json({error:'Game storage is unavailable.'},503);
    if(!d||!idValid(d.id))return json({error:'Invalid game identifier.'},400);
    const existing:any=await db.prepare('SELECT * FROM games WHERE id=?').bind(d.id).first();
    if(action==='create'||action==='edit'){
      if(!Number.isInteger(d.deckId)||d.deckId<1||d.deckId>32)return json({error:'Choose a valid deck.'},400);
      let input:GameInput;try{input=validateGameInput(d);}catch(e){return json({error:e instanceof Error?e.message:'Check the game details.'},400);}
      const deck:any=await db.prepare('SELECT data FROM decks WHERE id=?').bind(d.deckId).first();
      if(!deck)return json({error:'Load the deck before logging a game.'},404);
      const currentDeck=JSON.parse(deck.data);
      if(action==='create'){
        if(currentDeck.status==='Open')return json({error:'Assign this open slot before logging a game.'},400);
        // Keep a stable client ID on retry so a slow response cannot create duplicate games.
        if(existing){
          if(existing.deck_id===d.deckId&&!existing.deleted_at&&JSON.stringify(validateGameInput(JSON.parse(existing.data)))===JSON.stringify(input))return json({game:game(existing),alreadySaved:true});
          return json({error:'This game already exists. Refresh the history before retrying.'},409);
        }
        const now=new Date().toISOString();const data={...input,recordedDeckName:currentDeck.name,recordedCommander:currentDeck.commander};
        const saved=await db.batch([
          db.prepare('INSERT OR IGNORE INTO games (id,deck_id,data,revision,created_at,updated_at,deleted_at) VALUES (?,?,?,0,?,?,NULL)').bind(d.id,d.deckId,JSON.stringify(data),now,now),
          db.prepare('INSERT INTO changes (id,deck_id,at,detail) SELECT ?,?,?,? WHERE changes()=1').bind(crypto.randomUUID(),d.deckId,now,`Game logged: ${resultLabels[input.result]} · ${input.playedOn} · ${input.playerCount} players`)
        ]);
        const row:any=await db.prepare('SELECT * FROM games WHERE id=?').bind(d.id).first();
        if(!saved[0].meta.changes&&(row.deck_id!==d.deckId||row.deleted_at||JSON.stringify(validateGameInput(JSON.parse(row.data)))!==JSON.stringify(input)))return json({error:'A game with this ID was saved in another session. Refresh the history.'},409);
        return json({game:game(row)},saved[0].meta.changes?201:200);
      }
      if(!existing||existing.deck_id!==d.deckId)return json({error:'This game could not be found.'},404);
      if(existing.deleted_at)return json({error:'Restore this removed game before editing it.'},409);
      if(!Number.isInteger(d.revision)||existing.revision!==d.revision)return json({error:'This game changed in another session. Refresh the history before editing again.'},409);
      const prior=JSON.parse(existing.data);const next={...prior,...input};
      if(JSON.stringify(prior)===JSON.stringify(next))return json({game:game(existing)});
      const now=new Date().toISOString();const saved=await db.batch([
        db.prepare('UPDATE games SET data=?,revision=revision+1,updated_at=? WHERE id=? AND revision=? AND deleted_at IS NULL').bind(JSON.stringify(next),now,d.id,d.revision),
        db.prepare('INSERT INTO changes (id,deck_id,at,detail) SELECT ?,?,?,? WHERE changes()=1').bind(crypto.randomUUID(),d.deckId,now,`Game updated: ${resultLabels[input.result]} · ${input.playedOn} · ${input.playerCount} players`)
      ]);
      if(!saved[0].meta.changes)return json({error:'Concurrent game edit detected. Refresh the history before retrying.'},409);
    }else{
      if(!existing)return json({error:'This game could not be found.'},404);
      if(!Number.isInteger(d.revision)||d.revision!==existing.revision)return json({error:'This game changed in another session. Refresh the history before retrying.'},409);
      if((action==='remove'&&existing.deleted_at)||(action==='restore'&&!existing.deleted_at))return json({game:game(existing)});
      const now=new Date().toISOString();const saved=await db.batch([
        db.prepare('UPDATE games SET deleted_at=?,revision=revision+1,updated_at=? WHERE id=? AND revision=?').bind(action==='remove'?now:null,now,d.id,d.revision),
        db.prepare('INSERT INTO changes (id,deck_id,at,detail) SELECT ?,?,?,? WHERE changes()=1').bind(crypto.randomUUID(),existing.deck_id,now,`Game ${action==='remove'?'removed':'restored'}: ${JSON.parse(existing.data).playedOn}`)
      ]);
      if(!saved[0].meta.changes)return json({error:'Concurrent game edit detected. Refresh the history.'},409);
    }
    return json({game:game(await db.prepare('SELECT * FROM games WHERE id=?').bind(d.id).first())});
  }catch(e:any){return json({error:e?.status?e.message:'The game update could not be confirmed. Refresh history before retrying.'},e?.status||503);}
}
export const POST=(req:Request)=>mutate(req,'create');
export const PUT=(req:Request)=>mutate(req,'edit');
export const DELETE=(req:Request)=>mutate(req,'remove');
export const PATCH=(req:Request)=>mutate(req,'restore');
