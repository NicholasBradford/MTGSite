import { integer, sqliteTable, text } from "drizzle-orm/sqlite-core";
export const decks = sqliteTable("decks", {id: integer("id").primaryKey(), data: text("data").notNull(), revision: integer("revision").notNull().default(0)});
export const changes = sqliteTable("changes", {id: text("id").primaryKey(), deckId: integer("deck_id").notNull(), at: text("at").notNull(), detail: text("detail").notNull()});

// Game history lives separately from deck edits so older clients cannot overwrite it.
export const games = sqliteTable("games", {
  id:text("id").primaryKey(),
  deckId:integer("deck_id").notNull().references(()=>decks.id),
  data:text("data").notNull(),
  revision:integer("revision").notNull().default(0),
  createdAt:text("created_at").notNull(),
  updatedAt:text("updated_at").notNull(),
  deletedAt:text("deleted_at"),
});
