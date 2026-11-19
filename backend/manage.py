"""
Document management CLI -- replaces ad-hoc ingestion scripts with a
proper command surface.

Usage (run from backend/):
    python manage.py ingest <path>       # a file or a directory
    python manage.py list
    python manage.py delete <filename>
    python manage.py rebuild             # re-ingest data/raw/ + knowledge/
    python manage.py check               # read-only: report orphaned/stale vector-store entries
    python manage.py metrics [--hours N] # read-only: operational usage summary
    python manage.py crawl-site [--out PATH] [--dry-run]  # build site_index.db from www.guc.edu.eg
"""

import argparse
import json
import sys
import time
from pathlib import Path

from app.config import RAW_DATA_DIR
from app.database import VectorDatabase
from app.knowledge.consistency import find_orphaned_vector_documents
from app.knowledge.database import KnowledgeDatabase
from app.knowledge.identity import compute_supersession, document_id_from_filename, superseded_document_ids
from ingest_document import KnowledgeBaseIngester


KNOWLEDGE_DIR = RAW_DATA_DIR.parent.parent / "knowledge"


def cmd_ingest(args):

    path = Path(args.path)

    if not path.exists():
        print(f"ERROR: path does not exist: {path}")
        return 1

    ingester = KnowledgeBaseIngester()
    start = time.monotonic()

    if path.is_dir():
        ingester.ingest_directory(path)
    else:
        ingester.ingest_file(path)

    print(f"\nDuration: {time.monotonic() - start:.1f}s")
    return 0


def cmd_list(_args):

    database = VectorDatabase()
    knowledge_database = KnowledgeDatabase()
    documents = database.list_documents()

    if not documents:
        print("No documents indexed.")
        return 0

    metadata_by_source = {
        metadata.source: metadata
        for metadata in knowledge_database.list_documents()
    }

    known_document_ids = {metadata.document_id for metadata in knowledge_database.list_documents()}
    orphans = set(find_orphaned_vector_documents(documents, known_document_ids))

    print(f"{'Document':<55} {'Type':<8} {'Chunks':>7}  {'Doc type':<12} {'Course':<9} {'Superseded':<11} {'Orphan'}")
    print("-" * 116)

    for document in documents:

        metadata = metadata_by_source.get(document["document"])

        print(
            f"{document['document']:<55} "
            f"{(document['file_type'] or '-'):<8} "
            f"{document['chunks']:>7}  "
            f"{(metadata.document_type if metadata else '-') or '-':<12} "
            f"{(metadata.course if metadata else '-') or '-':<9} "
            f"{('yes' if (metadata and metadata.superseded) else 'no'):<11} "
            f"{'ORPHAN' if document['document'] in orphans else ''}"
        )

    print("-" * 116)
    print(f"Total chunks: {database.count()}")

    if orphans:
        print(f"\n{len(orphans)} orphaned entr{'y' if len(orphans) == 1 else 'ies'} found "
              f"(no matching knowledge registry record -- run 'manage.py check' for details).")

    return 0


def cmd_check(_args):
    """
    Read-only diagnostic: reports vector-store documents with no
    matching KnowledgeDatabase registry entry -- either a legacy/stale
    duplicate from before Phase 8's symmetric ingestion (see
    app/knowledge/consistency.py), or something ingested outside
    KnowledgeBaseIngester. Never deletes anything itself -- review the
    output, then use 'manage.py delete <name>' deliberately.
    """

    database = VectorDatabase()
    knowledge_database = KnowledgeDatabase()

    documents = database.list_documents()
    known_document_ids = {metadata.document_id for metadata in knowledge_database.list_documents()}

    orphans = find_orphaned_vector_documents(documents, known_document_ids)

    if not orphans:
        print("No orphaned vector-store entries found. Every non-manual document has a matching knowledge registry record.")
        return 0

    print(f"Found {len(orphans)} orphaned vector-store document(s) with no knowledge registry match:")
    print()

    documents_by_name = {document["document"]: document for document in documents}

    for name in orphans:
        document = documents_by_name[name]
        print(f"  {name!r} -- {document['chunks']} chunks, file_type={document['file_type'] or 'none'}")

    print()
    print("These predate Phase 8's symmetric ingestion (which always writes both the vector")
    print("store and the knowledge registry together) or were added by some other means.")
    print("Review each one, then remove a confirmed stale duplicate with:")
    print("  manage.py delete \"<exact document name>\"")

    return 0


def cmd_delete(args):

    database = VectorDatabase()
    knowledge_database = KnowledgeDatabase()

    documents_before = {d["document"] for d in database.list_documents()}

    if args.filename not in documents_before:
        print(f"ERROR: no indexed document named '{args.filename}'")
        print("Run 'python manage.py list' to see indexed document names.")
        return 1

    database.delete_document(args.filename)
    knowledge_database.delete_document(document_id_from_filename(args.filename))
    print(f"Deleted: {args.filename}")

    # A deleted document might have been the "newer version" of another
    # -- recompute so the remaining sibling is correctly un-superseded.
    all_metadata = knowledge_database.list_documents()
    relationships = compute_supersession(all_metadata)
    superseded_ids = superseded_document_ids(relationships)

    for metadata in all_metadata:

        should_be_superseded = metadata.document_id in superseded_ids

        if metadata.superseded != should_be_superseded:
            knowledge_database.mark_superseded(metadata.document_id, should_be_superseded)

    return 0


def cmd_metrics(args):
    """
    Read-only operational summary from the analytics log -- the same
    aggregation `GET /admin/metrics` returns, printed for the operator
    without a browser or an admin token.
    """

    from app.core.analytics import AnalyticsDatabase

    summary = AnalyticsDatabase().summarize(since_hours=args.hours)

    print(json.dumps(summary, indent=2))
    return 0


def cmd_crawl_site(args):
    """
    Read the public GUC website's student-facing sections into
    site_index.db (shipped with each release; the server only reads it).
    Run on the developer's PC -- the site is slow from the server.
    """

    from app.config import SITE_INDEX_PATH
    from app.guc_sources.site_crawler import SITEMAP_URL, _default_fetch, crawl_site, select_urls

    urls = select_urls(_default_fetch(SITEMAP_URL))
    print(f"Selected {len(urls)} pages from the sitemap.")

    if args.dry_run:
        for url in urls:
            print(" ", url)
        return 0

    from app.ingestion.embeddings import EmbeddingModel

    start = time.monotonic()
    result = crawl_site(Path(args.out) if args.out else SITE_INDEX_PATH, EmbeddingModel())
    print(json.dumps(result, indent=2))
    print(f"Duration: {time.monotonic() - start:.1f}s")
    return 0


def cmd_rebuild(_args):

    ingester = KnowledgeBaseIngester()
    start = time.monotonic()

    for directory in (RAW_DATA_DIR, KNOWLEDGE_DIR):

        if directory.exists():
            print(f"\n--- Rebuilding from {directory} ---")
            ingester.ingest_directory(directory)

    print(f"\nDuration: {time.monotonic() - start:.1f}s")
    return 0


def main():

    parser = argparse.ArgumentParser(
        description="GUC Friend knowledge base management."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest_parser = subparsers.add_parser(
        "ingest", help="Ingest a file or directory."
    )
    ingest_parser.add_argument("path")
    ingest_parser.set_defaults(func=cmd_ingest)

    list_parser = subparsers.add_parser(
        "list", help="List indexed documents."
    )
    list_parser.set_defaults(func=cmd_list)

    delete_parser = subparsers.add_parser(
        "delete", help="Delete an indexed document by filename."
    )
    delete_parser.add_argument("filename")
    delete_parser.set_defaults(func=cmd_delete)

    rebuild_parser = subparsers.add_parser(
        "rebuild", help="Re-ingest everything in data/raw/ and knowledge/."
    )
    rebuild_parser.set_defaults(func=cmd_rebuild)

    check_parser = subparsers.add_parser(
        "check", help="Read-only: report vector-store entries with no matching knowledge registry record."
    )
    check_parser.set_defaults(func=cmd_check)

    metrics_parser = subparsers.add_parser(
        "metrics", help="Read-only: operational usage summary from the analytics log."
    )
    metrics_parser.add_argument("--hours", type=int, default=24, help="Look-back window in hours (default 24).")
    metrics_parser.set_defaults(func=cmd_metrics)

    crawl_parser = subparsers.add_parser(
        "crawl-site", help="Build site_index.db from the public GUC website (run on the developer's PC)."
    )
    crawl_parser.add_argument("--out", default=None, help="Output path (default: SITE_INDEX_PATH).")
    crawl_parser.add_argument("--dry-run", action="store_true", help="Only list the pages that would be read.")
    crawl_parser.set_defaults(func=cmd_crawl_site)

    args = parser.parse_args()

    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
