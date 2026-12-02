"""Copy uploaded documents from the local folder into the configured file store.

Use once after switching FILE_STORAGE to "supabase", from the machine that still has the
files (STORAGE_DIR/documents). Safe to re-run: files already in the store are skipped, and
nothing is deleted locally.

    python -m ops.copy_files_to_storage            # dry run: report what would be copied
    python -m ops.copy_files_to_storage --apply    # copy
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import select

from config import get_settings
from core.database import session_scope
from core.models import Document
from integrations.file_store import LocalFileStore, build_file_store
from services.document_service import storage_key


def main(argv: list[str] | None = None) -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_known_args(argv)[1]
    apply = "--apply" in args
    settings = get_settings()
    if settings.file_storage == "local":
        print("FILE_STORAGE is local: nothing to copy. Set FILE_STORAGE=supabase first.", file=sys.stderr)
        return 1
    local, target = LocalFileStore(settings.storage_dir), build_file_store(settings)
    with session_scope() as s:
        rows = [(d.id, d.mime_type, storage_key(d.storage_path)) for d in s.scalars(select(Document))]
    keys = {}
    for doc_id, mime, key in rows:
        keys.setdefault(key, (doc_id, mime))
    copied = skipped = missing = 0
    for key, (doc_id, mime) in sorted(keys.items()):
        if target.exists(key):
            skipped += 1
            continue
        if not local.exists(key):
            missing += 1
            print(f"MISSING  document {doc_id}: {key} is not in {settings.documents_dir}")
            continue
        if apply:
            target.put(key, local.get(key), mime)
        copied += 1
        print(f"{'COPIED ' if apply else 'WOULD COPY'} document {doc_id}: {key}")
    print(f"\n{len(keys)} files: {copied} {'copied' if apply else 'to copy'}, {skipped} already stored, "
          f"{missing} missing locally.{'' if apply else ' Dry run; add --apply to copy.'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
