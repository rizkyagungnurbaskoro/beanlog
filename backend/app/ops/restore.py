"""Restore entry point: ``python -m app.ops.restore --src BACKUP_DIR --dest /data``."""

import sys

from app.ops.backup import main

if __name__ == "__main__":
    sys.exit(main(mode="restore"))
