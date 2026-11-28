"""Plan ordered, collection-wide inventory routing rules."""

import hashlib
import json


MAX_RULES = 12


class InventoryRuleError(ValueError):
    pass


def normalize_rules(raw_rules, locations, finishes):
    if not isinstance(raw_rules, list) or not raw_rules:
        raise InventoryRuleError("Add at least one rule before previewing.")
    if len(raw_rules) > MAX_RULES:
        raise InventoryRuleError(f"Use no more than {MAX_RULES} rules in one plan.")

    location_ids = {str(row["location_id"]) for row in locations}
    finish_values = {str(value) for value in finishes if value not in (None, "")}
    normalized = []

    for number, raw in enumerate(raw_rules, start=1):
        if not isinstance(raw, dict):
            raise InventoryRuleError(f"Rule {number} is malformed.")

        set_code = str(raw.get("set_code", "")).strip().upper()[:12]
        name = str(raw.get("name", "")).strip()[:100]
        location = str(raw.get("location", "any"))
        finish = str(raw.get("finish", "any"))
        tradeable = str(raw.get("tradeable", "any"))
        count_scope = str(raw.get("count_scope", "matches"))
        action = str(raw.get("action", "mark_tradeable"))
        target_location = str(raw.get("target_location", ""))
        include_decks = raw.get("include_decks") is True
        keep_raw = raw.get("keep_copies", "")
        keep_copies = None

        if location not in {"any", "unassigned"} and location not in location_ids:
            raise InventoryRuleError(f"Rule {number} uses an unknown location.")
        if finish not in {"any", *finish_values}:
            raise InventoryRuleError(f"Rule {number} uses an unknown finish.")
        if tradeable not in {"any", "yes", "no"}:
            raise InventoryRuleError(f"Rule {number} has an invalid trade status filter.")
        if count_scope not in {"matches", "collection"}:
            raise InventoryRuleError(f"Rule {number} has an invalid copy-count scope.")
        if action not in {
            "move",
            "mark_tradeable",
            "clear_tradeable",
            "move_mark_tradeable",
            "move_clear_tradeable",
        }:
            raise InventoryRuleError(f"Rule {number} has an invalid action.")

        if keep_raw not in (None, ""):
            try:
                keep_copies = int(keep_raw)
            except (TypeError, ValueError):
                raise InventoryRuleError(
                    f"Rule {number} needs a whole number for its copy limit."
                )
            if keep_copies < 1 or keep_copies > 10000:
                raise InventoryRuleError(
                    f"Rule {number}'s copy limit must be from 1 to 10,000."
                )

        moves = action in {"move", "move_mark_tradeable", "move_clear_tradeable"}
        if moves and target_location not in {"unassigned", *location_ids}:
            raise InventoryRuleError(f"Rule {number} needs a valid destination.")
        if not moves:
            target_location = ""

        has_filter = bool(
            set_code
            or name
            or location != "any"
            or finish != "any"
            or tradeable != "any"
            or keep_copies is not None
        )
        if not has_filter:
            raise InventoryRuleError(
                f"Rule {number} needs a filter or a copy limit. "
                "This prevents accidentally applying an unrestricted action "
                "to every card."
            )

        normalized.append({
            "set_code": set_code,
            "name": name,
            "location": location,
            "finish": finish,
            "tradeable": tradeable,
            "keep_copies": keep_copies,
            "count_scope": count_scope,
            "include_decks": include_decks,
            "action": action,
            "target_location": target_location,
        })

    return normalized


def _drop_plan_tables(cursor):
    # Avoid executescript here: it commits an open SQLite transaction before
    # running the script, which would release the apply route's write lock.
    for table in (
        "inventory_organizer_state",
        "inventory_organizer_changes",
        "inventory_organizer_matches",
    ):
        cursor.execute(f"DROP TABLE IF EXISTS temp.{table}")


def _where_for_rule(rule):
    clauses = ["1 = 1"]
    params = []

    if rule["set_code"]:
        clauses.append("UPPER(COALESCE(s.set_code, '')) = ?")
        params.append(rule["set_code"])

    if rule["name"]:
        escaped = (
            rule["name"]
            .lower()
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        clauses.append("LOWER(COALESCE(s.card_name, '')) LIKE ? ESCAPE '\\'")
        params.append(f"%{escaped}%")

    if rule["location"] == "unassigned":
        clauses.append("s.location_id IS NULL")
    elif rule["location"] != "any":
        clauses.append("s.location_id = ?")
        params.append(int(rule["location"]))

    if rule["finish"] != "any":
        clauses.append("LOWER(COALESCE(s.finish, '')) = LOWER(?)")
        params.append(rule["finish"])

    if rule["tradeable"] == "yes":
        clauses.append("s.is_tradeable = 1")
    elif rule["tradeable"] == "no":
        clauses.append("s.is_tradeable = 0")

    if not rule["include_decks"]:
        clauses.append("COALESCE(s.in_deck, 0) = 0 AND s.deck_id IS NULL")

    return " AND ".join(clauses), params


def build_inventory_plan(cursor, rules):
    """Simulate ordered rules and return changed copies, preview and digest.

    SQLite temp tables keep the operation set-based instead of loading the
    whole collection into Python memory. Copy limits group by Oracle identity
    across printings and finishes.
    """
    _drop_plan_tables(cursor)

    cursor.execute("""
        CREATE TEMP TABLE inventory_organizer_state AS
        SELECT i.instance_id,
               i.scryfall_id,
               i.finish,
               i.location_id,
               COALESCE(i.is_tradeable, 0) AS is_tradeable,
               COALESCE(i.is_surplus, 0) AS is_surplus,
               COALESCE(i.in_deck, 0) AS in_deck,
               i.deck_id,
               cp.set_code,
               COALESCE(cd.name, cp.scryfall_id) AS card_name,
               COALESCE(cp.oracle_id, cp.scryfall_id) AS card_key
        FROM inventory i
        JOIN card_printings cp ON cp.scryfall_id = i.scryfall_id
        LEFT JOIN card_definitions cd ON cd.oracle_id = cp.oracle_id
    """)
    cursor.execute("""
        CREATE UNIQUE INDEX temp.idx_inventory_organizer_state_id
        ON inventory_organizer_state(instance_id)
    """)
    cursor.execute("""
        CREATE TEMP TABLE inventory_organizer_changes (
            instance_id INTEGER PRIMARY KEY,
            old_location_id INTEGER,
            old_tradeable INTEGER NOT NULL,
            new_location_id INTEGER,
            new_tradeable INTEGER NOT NULL
        )
    """)
    cursor.execute("""
        CREATE TEMP TABLE inventory_organizer_matches (
            instance_id INTEGER PRIMARY KEY
        )
    """)

    rule_results = []

    for index, rule in enumerate(rules, start=1):
        where_sql, params = _where_for_rule(rule)
        cursor.execute("DELETE FROM inventory_organizer_matches")

        if rule["keep_copies"] is None:
            cursor.execute(f"""
                INSERT INTO inventory_organizer_matches(instance_id)
                SELECT s.instance_id
                FROM inventory_organizer_state s
                WHERE {where_sql}
            """, params)

        elif rule["count_scope"] == "collection":
            cursor.execute(f"""
                INSERT INTO inventory_organizer_matches(instance_id)
                SELECT filtered.instance_id
                FROM (
                    SELECT s.instance_id,
                           s.card_key,
                           ROW_NUMBER() OVER (
                               PARTITION BY s.card_key ORDER BY s.instance_id
                           ) AS copy_number
                    FROM inventory_organizer_state s
                ) ranked
                JOIN inventory_organizer_state filtered
                    ON filtered.instance_id = ranked.instance_id
                WHERE ranked.copy_number > ?
                  AND {where_sql.replace('s.', 'filtered.')}
            """, [rule["keep_copies"], *params])

        else:
            cursor.execute(f"""
                INSERT INTO inventory_organizer_matches(instance_id)
                SELECT instance_id
                FROM (
                    SELECT s.instance_id,
                           ROW_NUMBER() OVER (
                               PARTITION BY s.card_key ORDER BY s.instance_id
                           ) AS copy_number
                    FROM inventory_organizer_state s
                    WHERE {where_sql}
                ) ranked
                WHERE copy_number > ?
            """, [*params, rule["keep_copies"]])

        matched_count = cursor.execute(
            "SELECT COUNT(*) FROM inventory_organizer_matches"
        ).fetchone()[0]

        if matched_count:
            cursor.execute("""
                INSERT OR IGNORE INTO inventory_organizer_changes
                    (instance_id, old_location_id, old_tradeable,
                     new_location_id, new_tradeable)
                SELECT s.instance_id,
                       s.location_id,
                       s.is_tradeable,
                       s.location_id,
                       s.is_tradeable
                FROM inventory_organizer_state s
                JOIN inventory_organizer_matches m USING (instance_id)
            """)

            location_expr = "location_id"
            tradeable_expr = "is_tradeable"

            if rule["action"] in {
                "move",
                "move_mark_tradeable",
                "move_clear_tradeable",
            }:
                location_expr = (
                    "NULL"
                    if rule["target_location"] == "unassigned"
                    else "?"
                )

            if rule["action"] in {"mark_tradeable", "move_mark_tradeable"}:
                tradeable_expr = "1"
            elif rule["action"] in {"clear_tradeable", "move_clear_tradeable"}:
                tradeable_expr = "0"

            update_params = []
            if location_expr == "?":
                update_params.append(int(rule["target_location"]))

            cursor.execute(f"""
                UPDATE inventory_organizer_state
                SET location_id = {location_expr},
                    is_tradeable = {tradeable_expr}
                WHERE instance_id IN (
                    SELECT instance_id FROM inventory_organizer_matches
                )
            """, update_params)

            cursor.execute("""
                UPDATE inventory_organizer_changes
                SET new_location_id = (
                        SELECT location_id
                        FROM inventory_organizer_state s
                        WHERE s.instance_id =
                              inventory_organizer_changes.instance_id
                    ),
                    new_tradeable = (
                        SELECT is_tradeable
                        FROM inventory_organizer_state s
                        WHERE s.instance_id =
                              inventory_organizer_changes.instance_id
                    )
                WHERE instance_id IN (
                    SELECT instance_id FROM inventory_organizer_matches
                )
            """)

        changed_after_rule = cursor.execute("""
            SELECT COUNT(*)
            FROM inventory_organizer_changes
            WHERE old_location_id IS NOT new_location_id
               OR old_tradeable != new_tradeable
        """).fetchone()[0]

        rule_results.append({
            "number": index,
            "matched": matched_count,
            "changed_so_far": changed_after_rule,
        })

    changes = cursor.execute("""
        SELECT instance_id,
               old_location_id,
               old_tradeable,
               new_location_id,
               new_tradeable
        FROM inventory_organizer_changes
        WHERE old_location_id IS NOT new_location_id
           OR old_tradeable != new_tradeable
        ORDER BY instance_id
    """).fetchall()

    digest_payload = [tuple(row) for row in changes]
    digest = hashlib.sha256(
        json.dumps(digest_payload, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    preview = cursor.execute("""
        SELECT s.card_name AS name,
               s.set_code,
               s.finish,
               c.old_location_id,
               old_loc.name AS old_location_name,
               c.new_location_id,
               new_loc.name AS new_location_name,
               c.old_tradeable,
               c.new_tradeable,
               COUNT(*) AS quantity
        FROM inventory_organizer_changes c
        JOIN inventory_organizer_state s USING (instance_id)
        LEFT JOIN locations old_loc
            ON old_loc.location_id = c.old_location_id
        LEFT JOIN locations new_loc
            ON new_loc.location_id = c.new_location_id
        WHERE c.old_location_id IS NOT c.new_location_id
           OR c.old_tradeable != c.new_tradeable
        GROUP BY s.card_name,
                 s.set_code,
                 s.finish,
                 c.old_location_id,
                 old_loc.name,
                 c.new_location_id,
                 new_loc.name,
                 c.old_tradeable,
                 c.new_tradeable
        ORDER BY LOWER(s.card_name), s.set_code, s.finish
    """).fetchall()

    route_summary = cursor.execute("""
        SELECT c.old_location_id,
               old_loc.name AS old_location_name,
               c.new_location_id,
               new_loc.name AS new_location_name,
               c.old_tradeable,
               c.new_tradeable,
               COUNT(*) AS quantity
        FROM inventory_organizer_changes c
        LEFT JOIN locations old_loc
            ON old_loc.location_id = c.old_location_id
        LEFT JOIN locations new_loc
            ON new_loc.location_id = c.new_location_id
        WHERE c.old_location_id IS NOT c.new_location_id
           OR c.old_tradeable != c.new_tradeable
        GROUP BY c.old_location_id,
                 old_loc.name,
                 c.new_location_id,
                 new_loc.name,
                 c.old_tradeable,
                 c.new_tradeable
        ORDER BY old_loc.name, new_loc.name, c.new_tradeable
    """).fetchall()

    return {
        "changes": changes,
        "change_count": len(changes),
        "digest": digest,
        "preview": [dict(row) for row in preview],
        "route_summary": [dict(row) for row in route_summary],
        "rules": rule_results,
    }