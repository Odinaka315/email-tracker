"""
On PostgreSQL, fill the "index" column from a sequence for databases built with
create_all() as well as those built by Alembic.
"""
from sqlalchemy import text

TABLES = ("tracked_emails", "open_events", "click_events")


def ensure_index_sequences(connection) -> None:
    if connection.dialect.name != "postgresql":
        return
    for table in TABLES:
        seq = f"{table}_index_seq"
        has_default = connection.execute(
            text(
                "SELECT column_default FROM information_schema.columns "
                "WHERE table_schema = current_schema() "
                "AND table_name = :t AND column_name = 'index'"
            ),
            {"t": table},
        ).scalar()
        if has_default:
            continue
        connection.execute(text(f"CREATE SEQUENCE IF NOT EXISTS {seq}"))
        connection.execute(text(f"""ALTER TABLE {table} ALTER COLUMN "index" SET DEFAULT nextval('{seq}')"""))
        # Continue after the highest number in use, then number the empty rows
        connection.execute(text(f"""SELECT setval('{seq}', COALESCE((SELECT MAX("index") FROM {table}), 0) + 1, false)"""))
        connection.execute(text(f"""UPDATE {table} SET "index" = nextval('{seq}') WHERE "index" IS NULL"""))
        connection.execute(text(f"""ALTER SEQUENCE {seq} OWNED BY {table}."index" """))
