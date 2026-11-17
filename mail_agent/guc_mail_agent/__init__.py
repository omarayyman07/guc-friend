"""
GUC Friend mail sync agent.

A small, deterministic service that runs on the student's own Windows
computer: it reads their GUC Inbox over EWS (read-only), and pushes the
email text to GUC Friend with a revocable ingest token. The GUC password
stays in Windows Credential Manager on this computer and is never sent
to GUC Friend.
"""

__version__ = "1.0.0"
