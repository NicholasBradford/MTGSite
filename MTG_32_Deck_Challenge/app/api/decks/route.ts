import { env } from "cloudflare:workers";
import { seed, stages } from "../../../lib/seed";
import { normalizeArchidektUrl, validateSnapshot, deckTotals } from "../../../lib/decklists";

export const dynamic = "force-dynamic";
const json = (body: unknown, status = 200) => Response.json(body, {
  status, headers: { "Cache-Control": "no-store" }
});
const fields = ["name", "commander", "role", "notes", "status", "milestones", "review", "archidektUrl", "decklist"] as const;

// This shared workspace is protected by the Sites owner-only access boundary.
// No credentials or identity headers are supplied by browser code.
export async function GET() {
  try {
    const db = env.DB;
    if (!db) return json({ error: "Storage unavailable. Please try again." }, 503);
    await db.batch(seed.map(d => db.prepare(
      "INSERT OR IGNORE INTO decks (id,data,revision) VALUES (?,?,0)"
    ).bind(d.id, JSON.stringify(d))));
    const rows = await db.prepare("SELECT data,revision FROM decks ORDER BY id").all();
    const logs = await db.prepare("SELECT * FROM changes ORDER BY at DESC, id DESC").all();
    return json({
      decks: rows.results.map((r: any) => ({ ...JSON.parse(r.data), revision: r.revision })),
      logs: logs.results
    });
  } catch {
    return json({ error: "Your tracker could not be loaded. Please retry." }, 503);
  }
}

export async function PUT(req: Request) {
  const origin = req.headers.get("Origin");
  if (origin && origin !== new URL(req.url).origin) return json({ error: "Request origin is not allowed." }, 403);
  if (!req.headers.get("Content-Type")?.startsWith("application/json")) return json({ error: "Send a JSON deck record." }, 415);
  if (Number(req.headers.get("Content-Length") || 0) > 400000) return json({ error: "Deck update is too large." }, 413);
  let d: any;
  try { const text = await req.text(); if (text.length > 400000) return json({error:"Deck update is too large."},413); d = JSON.parse(text); } catch { return json({ error: "Invalid JSON. No changes were saved." }, 400); }
  if (!d || !Number.isInteger(d.id) || d.id < 1 || d.id > 32 || !Number.isInteger(d.revision) || d.revision < 0 ||
      ![...stages, "Open", "Paused", "Review"].includes(d.status) ||
      !["name", "commander", "role", "notes"].every(k => typeof d[k] === "string" && d[k].length <= (k === "notes" ? 10000 : k === "commander" ? 300 : 200)) ||
      typeof d.review !== "boolean" || !Array.isArray(d.milestones) || d.milestones.length > 7 ||
      new Set(d.milestones).size !== d.milestones.length || !d.milestones.every((s: any) => stages.includes(s))) {
    return json({ error: "Check the deck fields. No changes were saved." }, 400);
  }
  if (d.status !== "Open" && !d.name.trim() && !d.commander.trim()) {
    return json({ error: "Add a deck name or commander before assigning this slot." }, 400);
  }
  if (d.status === "Open" && (d.name.trim() || d.commander.trim() || d.milestones.length)) {
    return json({ error: "Choose a lifecycle stage for this deck. Open slots have no assigned deck, commander, or completed milestones." }, 400);
  }
  let decklistUpdate: {archidektUrl?:string;decklist?:ReturnType<typeof validateSnapshot>} = {};
  try {
    if ("archidektUrl" in d) {
      if (typeof d.archidektUrl !== 'string' || d.archidektUrl.length > 1000) throw Error('Enter a valid Archidekt deck link.');
      decklistUpdate.archidektUrl = normalizeArchidektUrl(d.archidektUrl);
    }
    if ("decklist" in d) decklistUpdate.decklist = validateSnapshot(d.decklist);
  } catch(e) { return json({error:e instanceof Error?e.message:'Invalid decklist.'},400); }
  try {
    const db = env.DB;
    if (!db) return json({ error: "Storage unavailable. Please try again." }, 503);
    const row: any = await db.prepare("SELECT data,revision FROM decks WHERE id=?").bind(d.id).first();
    if (!row || row.revision !== d.revision) return json({ error: "This deck changed in another session. Close the editor and refresh before saving again." }, 409);
    const old = JSON.parse(row.data);
    const next = {
      ...old, ...Object.fromEntries(fields.filter(k => k !== "archidektUrl" && k !== "decklist").map(k => [k, d[k]])), ...decklistUpdate,
      name: d.name.trim(), commander: d.commander.trim(), role: d.role.trim(),
      revision: d.revision + 1
    };
    if(next.status === 'Open' && (next.archidektUrl || next.decklist)) return json({error:'Choose a lifecycle stage before saving a decklist or link in this open slot.'},400);
    const changed = fields.filter(k => JSON.stringify(old[k]) !== JSON.stringify(next[k]));
    if (!changed.length) return json({ ok: true, revision: row.revision });
    const detail = changed.map(k => {
      if (k === 'archidektUrl') return `Archidekt link: ${next.archidektUrl || 'removed'}`;
      if (k === 'decklist') {
        if(!next.decklist) return 'Decklist removed';
        const t=deckTotals(next.decklist.entries);
        return `Decklist: ${t.deck} cards including commanders; ${t.sideboard} sideboard; ${t.maybeboard} maybeboard · ${next.decklist.source === 'archidekt' ? 'Archidekt: '+next.decklist.sourceUrl : 'Text/CSV import'}`;
      }
      if (k === "status") return `Status: ${old.status} → ${next.status}`;
      if (k === "notes") return `Notes: ${next.notes || "cleared"}`;
      if (k === "milestones") return `Verified milestones: ${next.milestones.join(", ") || "none"}`;
      if (k === "review") return `Review flag: ${next.review ? "on" : "resolved"}`;
      return `${k}: ${old[k] || "unset"} → ${next[k] || "cleared"}`;
    }).join(" · ");
    // D1 batch is transactional. The guarded update and its audit event succeed together.
    const results = await db.batch([
      db.prepare("UPDATE decks SET data=?,revision=revision+1 WHERE id=? AND revision=?")
        .bind(JSON.stringify(next), d.id, d.revision),
      db.prepare("INSERT INTO changes (id,deck_id,at,detail) SELECT ?,?,?,? WHERE changes()=1")
        .bind(crypto.randomUUID(), d.id, new Date().toISOString(), detail)
    ]);
    if (!results[0].meta.changes) return json({ error: "Concurrent edit detected. Close the editor and refresh before saving again." }, 409);
    return json({ ok: true, revision: next.revision });
  } catch {
    return json({ error: "The update could not be confirmed. Refresh the tracker before retrying." }, 503);
  }
}
