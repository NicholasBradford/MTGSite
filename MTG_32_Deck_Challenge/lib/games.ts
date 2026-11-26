export const results = ['win','loss','draw','unfinished'] as const;
export type GameResult = typeof results[number];
export const resultLabels: Record<GameResult,string> = {win:'Win',loss:'Loss',draw:'Draw',unfinished:'Unfinished'};
export type Opponent = { name:string; commander:string; won:boolean };
export type GameInput = {
  playedOn:string; result:GameResult; playerCount:number; startingPosition:number|null;
  turns:number|null; durationMinutes:number|null; opponents:Opponent[]; winCondition:string; notes:string;
};
export type Game = GameInput & {
  id:string; deckId:number; revision:number; createdAt:string; updatedAt:string; deletedAt:string|null;
  recordedDeckName:string; recordedCommander:string;
};
export function localDate(date=new Date()) {
  return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;
}
export function formatGameDate(value:string) {
  const [year,month,day]=value.split('-').map(Number);
  return new Date(year,month-1,day,12).toLocaleDateString(undefined,{month:'short',day:'numeric',year:'numeric'});
}
export function validateGameInput(value:any):GameInput {
  if(!value||typeof value!=='object')throw Error('Enter the game details first.');
  if(typeof value.playedOn!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value.playedOn)||!Number.isFinite(Date.parse(value.playedOn+'T12:00:00Z'))||new Date(value.playedOn+'T12:00:00Z').toISOString().slice(0,10)!==value.playedOn)throw Error('Choose a valid game date.');
  if(!results.includes(value.result))throw Error('Choose a game result.');
  if(!Number.isInteger(value.playerCount)||value.playerCount<2||value.playerCount>16)throw Error('Table size must be between 2 and 16 players, including you.');
  function optionalNumber(v:any,max:number,label:string):number|null {
    if(v===null||v===undefined||v==='')return null;
    if(!Number.isInteger(v)||v<1||v>max)throw Error(`${label} must be a whole number from 1 to ${max}.`);
    return v;
  }
  function text(v:any,max:number,label:string):string {
    if(typeof v!=='string'||v.length>max)throw Error(`${label} must be at most ${max} characters.`);
    return v.trim();
  }
  if(!Array.isArray(value.opponents)||value.opponents.length>value.playerCount-1)throw Error('The opponent count cannot exceed the other players at the table.');
  const opponents:Opponent[]=value.opponents.map((o:any)=>{
    if(!o||typeof o.won!=='boolean')throw Error('Check the opponent details.');
    return {name:text(o.name,100,'Opponent name'),commander:text(o.commander,200,'Opponent commander/deck'),won:o.won};
  }).filter((o:Opponent)=>o.name||o.commander||o.won);
  if(opponents.some(o=>o.won&&!o.name&&!o.commander))throw Error('Add a name or deck for the winning opponent.');
  if(value.result!=='loss'&&opponents.some(o=>o.won))throw Error('Mark an opponent as winner only when your deck lost.');
  return {
    playedOn:value.playedOn,result:value.result,playerCount:value.playerCount,
    startingPosition:optionalNumber(value.startingPosition,value.playerCount,'Starting position'),
    turns:optionalNumber(value.turns,1000,'Ending turn'),durationMinutes:optionalNumber(value.durationMinutes,1440,'Game duration'),
    opponents,winCondition:text(value.winCondition,300,'Win condition'),notes:text(value.notes,5000,'Game notes')
  };
}
export function gameStats(games:Game[]) {
  const active=games.filter(g=>!g.deletedAt);
  const wins=active.filter(g=>g.result==='win').length,losses=active.filter(g=>g.result==='loss').length,draws=active.filter(g=>g.result==='draw').length,unfinished=active.filter(g=>g.result==='unfinished').length;
  const completed=wins+losses+draws;
  return {total:active.length,wins,losses,draws,unfinished,completed,winRate:completed?Math.round(wins/completed*100):null};
}
