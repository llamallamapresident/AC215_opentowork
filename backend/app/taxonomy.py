"""The fixed tag vocabulary: contracts/taxonomy.json, mirrored into the `tags` table.

The file is the source of truth (it is a contract; see
docs/decisions/0002-tagging.md). The table is what the SQL joins against.
`sync()` makes the table match the file: every tag in the file is upserted
with active = true, every tag that has left the file is kept but set
inactive, so old event_tags rows still reference a known slug.

It runs from migration 0006 (so a fresh database is seeded by
`alembic upgrade head`) and again at backend startup (so editing the file
and restarting is enough to pick up a change).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

CONTRACTS_DIR = Path(os.environ.get("CONTRACTS_DIR", Path(__file__).resolve().parents[2] / "contracts"))
TAXONOMY_FILE = CONTRACTS_DIR / "taxonomy.json"

KINDS = ("category", "subcategory", "general")


def load(path: Path = TAXONOMY_FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def flatten(taxonomy: dict) -> list[dict]:
    """The nested file as one row per tag, in display order (categories with
    their subcategories right after them, then the general tags)."""
    rows: list[dict] = []

    def add(tag: dict, kind: str, *, parent: str | None = None, group: str | None = None,
            assigned_by: str | None = None, fallback: bool = False) -> None:
        rows.append({
            "slug": tag["slug"],
            "kind": kind,
            "label": tag["label"],
            "description": tag["description"],
            "parent_slug": parent,
            "tag_group": group,
            "assigned_by": assigned_by,
            "fallback": fallback,
            "sort_order": len(rows) + 1,
        })

    for category in taxonomy["categories"]:
        add(category, "category", fallback=bool(category.get("fallback")))
        for sub in category["subcategories"]:
            add(sub, "subcategory", parent=category["slug"])
    for tag in taxonomy["general"]:
        add(tag, "general", group=tag["group"], assigned_by=tag["assigned_by"])
    return rows


UPSERT_TAG_SQL = """
INSERT INTO tags (slug, kind, label, description, parent_slug, tag_group, assigned_by, fallback, sort_order, active)
VALUES (%(slug)s, %(kind)s, %(label)s, %(description)s, %(parent_slug)s, %(tag_group)s, %(assigned_by)s,
        %(fallback)s, %(sort_order)s, true)
ON CONFLICT (slug) DO UPDATE SET
    kind = EXCLUDED.kind,
    label = EXCLUDED.label,
    description = EXCLUDED.description,
    parent_slug = EXCLUDED.parent_slug,
    tag_group = EXCLUDED.tag_group,
    assigned_by = EXCLUDED.assigned_by,
    fallback = EXCLUDED.fallback,
    sort_order = EXCLUDED.sort_order,
    active = true
"""


def sync(conn, taxonomy: dict | None = None) -> dict:
    """Make the tags table match the file. Returns {"active": n, "retired": m}.

    `conn` is any psycopg connection (the app's dict_row one, or the raw one
    behind Alembic's engine). Categories come before their subcategories in
    flatten(), so the parent row always exists when the child is inserted.
    """
    rows = flatten(taxonomy or load())
    for row in rows:
        conn.execute(UPSERT_TAG_SQL, row)
    retired = conn.execute(
        "UPDATE tags SET active = false WHERE active AND NOT (slug = ANY(%s))",
        ([row["slug"] for row in rows],),
    ).rowcount
    return {"active": len(rows), "retired": retired}
