"""Write a migration for changes made to vault/db.py.

python tools/new_migration.py "add a thing"

Read what it writes. Autogeneration does not notice triggers, renames or data that has to move.
"""

import sys
import tempfile
from pathlib import Path

from alembic import command

from afterlife.vault.db import Database

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        db = Database(f"sqlite:///{(Path(folder) / 'empty.db').as_posix()}")
        db.migrate()
        with db.engine.begin() as connection:
            command.revision(Database.migrations(connection), message=sys.argv[1], autogenerate=True)
        db.close()
