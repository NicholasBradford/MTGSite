import { fetchArchidektDeck, parseDeckText } from '../../../lib/decklists';
export const dynamic = 'force-dynamic';
// Reading an external list is a GET; it does not write any tracker records.
export async function GET(req: Request) {
  const json=(body:unknown,status=200)=>Response.json(body,{status,headers:{'Cache-Control':'no-store'}});
  const url=new URL(req.url).searchParams.get('url');
  if(!url||url.length>1000)return json({error:'Add a valid Archidekt deck URL first.'},400);
  try{return json({snapshot:await fetchArchidektDeck(url)});}
  catch(e){return json({error:e instanceof Error?e.message:'The decklist could not be loaded.'},400);}
}

export async function POST(req: Request) {
  const json=(body:unknown,status=200)=>Response.json(body,{status,headers:{'Cache-Control':'no-store'}});
  const origin=req.headers.get('Origin');if(origin&&origin!==new URL(req.url).origin)return json({error:'Request origin is not allowed.'},403);
  if(!req.headers.get('Content-Type')?.startsWith('application/json'))return json({error:'Send a JSON import request.'},415);
  if(Number(req.headers.get('Content-Length')||0)>450000)return json({error:'Use a text or CSV decklist smaller than 200 KB.'},413);
  let body:any;try{const text=await req.text();if(text.length>450000)return json({error:'Import is too large.'},413);body=JSON.parse(text);}catch{return json({error:'Invalid import request.'},400);}
  try {
    if(body?.source==='archidekt'&&typeof body.url==='string'&&body.url.length<=1000){return json({snapshot:await fetchArchidektDeck(body.url)});}
    if(body?.source==='text'&&typeof body.text==='string')return json({snapshot:{entries:parseDeckText(body.text),source:'text',sourceUrl:'',sourceName:typeof body.name==='string'?body.name.slice(0,250):'Pasted decklist',importedAt:new Date().toISOString()}});
    return json({error:'Choose an Archidekt link or paste a decklist.'},400);
  }catch(e){return json({error:e instanceof Error?e.message:'The decklist could not be loaded.'},400);}
}
