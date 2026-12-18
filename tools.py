import hashlib
import os
import re
import sqlite3
from datetime import datetime, timezone

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
from langchain_core.tools import tool


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_PATH = os.path.join(BASE_DIR, "it_system.db")
RUNBOOKS_DIR = os.path.join(BASE_DIR, "runbooks")
CHROMA_PATH = os.path.join(BASE_DIR, ".chroma_runbooks")
CHROMA_COLLECTION = "runbook_sections"
RUNBOOK_CHUNK_SIZE = 1200


@tool
def check_service_health(service_name: str) -> str:
    """Look up a service by name, ignoring case, and report its status, port, and error log.

    Use this to inspect a service's current recorded health. If the name is not
    found, the response lists the service names available in the local database.
    """
    if not os.path.isfile(DATABASE_PATH):
        return "The IT system database was not found. Run setup_env.py first."

    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.row_factory = sqlite3.Row
        service = connection.execute(
            "SELECT name, status, port, error_log FROM services WHERE name = ? COLLATE NOCASE",
            (service_name,),
        ).fetchone()

        if service is None:
            available = connection.execute(
                "SELECT name FROM services ORDER BY name COLLATE NOCASE"
            ).fetchall()
            names = ", ".join(row["name"] for row in available)
            return f"Service '{service_name}' was not found. Available services: {names or 'none'}"

        return (
            f"Service: {service['name']}\n"
            f"Status: {service['status']}\n"
            f"Port: {service['port']}\n"
            f"Error log: {service['error_log']}"
        )


@tool
def search_runbooks(query: str) -> str:
    """Retrieve the two most semantically relevant sections from Markdown runbooks.

    Use this to find documented troubleshooting instructions for a service
    error, port conflict, memory warning, or recovery task. The runbooks are
    chunked and embedded in a local Chroma collection; results include their
    source filenames and section headings.
    """
    if not os.path.isdir(RUNBOOKS_DIR):
        return "The runbooks directory was not found. Run setup_env.py first."

    if not query.strip():
        return "Provide a query to search the runbooks."

    sources = []
    for filename in sorted(os.listdir(RUNBOOKS_DIR)):
        if filename.lower().endswith(".md"):
            path = os.path.join(RUNBOOKS_DIR, filename)
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as runbook:
                    sources.append((filename, runbook.read()))

    chunks = _chunk_runbooks(sources)
    if not chunks:
        return "No Markdown runbook sections were found."

    fingerprint = hashlib.sha256(
        "\0".join(f"{filename}\0{content}" for filename, content in sources).encode("utf-8")
    ).hexdigest()
    client = chromadb.PersistentClient(path=CHROMA_PATH)
    embedding_function = DefaultEmbeddingFunction()

    try:
        collection = client.get_collection(
            name=CHROMA_COLLECTION,
            embedding_function=embedding_function,
        )
    except chromadb.errors.NotFoundError:
        collection = None

    if collection is None or collection.metadata.get("source_fingerprint") != fingerprint:
        if collection is not None:
            client.delete_collection(name=CHROMA_COLLECTION)
        collection = client.create_collection(
            name=CHROMA_COLLECTION,
            embedding_function=embedding_function,
            metadata={"source_fingerprint": fingerprint},
        )
        collection.add(
            ids=[chunk["id"] for chunk in chunks],
            documents=[chunk["text"] for chunk in chunks],
            metadatas=[chunk["metadata"] for chunk in chunks],
        )

    result_count = min(2, collection.count())
    if result_count == 0:
        return "No Markdown runbook sections were found."

    results = collection.query(
        query_texts=[query],
        n_results=result_count,
        include=["documents", "metadatas"],
    )
    matches = []
    for document, metadata in zip(results["documents"][0], results["metadatas"][0]):
        matches.append(
            f"[{metadata['source']} | {metadata['section']}]\n{document}"
        )
    return "\n\n".join(matches)


def _chunk_runbooks(sources):
    chunks = []
    for filename, content in sources:
        section_title = os.path.splitext(filename)[0].replace("_", " ")
        section_lines = []
        section_index = 0

        def add_section():
            nonlocal section_index
            section_text = "\n".join(section_lines).strip()
            if not section_text:
                return
            for chunk_index, text in enumerate(_split_section(section_text)):
                chunk_id = hashlib.sha256(
                    f"{filename}\0{section_index}\0{chunk_index}\0{text}".encode("utf-8")
                ).hexdigest()
                chunks.append(
                    {
                        "id": chunk_id,
                        "text": text,
                        "metadata": {
                            "source": filename,
                            "section": section_title,
                            "chunk": chunk_index,
                        },
                    }
                )
            section_index += 1

        for line in content.splitlines():
            heading = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
            if heading:
                add_section()
                section_title = heading.group(1).strip()
                section_lines = [line]
            else:
                section_lines.append(line)
        add_section()

    return chunks


def _split_section(section_text):
    lines = section_text.splitlines()
    chunks = []
    current_lines = []
    current_size = 0

    for line in lines:
        pieces = [line[index:index + RUNBOOK_CHUNK_SIZE] for index in range(0, len(line), RUNBOOK_CHUNK_SIZE)] or [""]
        for piece in pieces:
            piece_size = len(piece) + 1
            if current_lines and current_size + piece_size > RUNBOOK_CHUNK_SIZE:
                chunks.append("\n".join(current_lines).strip())
                current_lines = []
                current_size = 0
            current_lines.append(piece)
            current_size += piece_size

    if current_lines:
        chunks.append("\n".join(current_lines).strip())
    return [chunk for chunk in chunks if chunk]


@tool
def restart_and_heal_service(service_name: str, fix_summary: str) -> str:
    """Mark a known service as RUNNING and write an audit entry for the recovery.

    Use this only after a human operator has approved and performed the
    appropriate recovery. This updates the local demo database; it does not
    restart a real operating-system service. Unknown service names are not
    changed or audited.
    """
    if not os.path.isfile(DATABASE_PATH):
        return "The IT system database was not found. Run setup_env.py first."

    with sqlite3.connect(DATABASE_PATH) as connection:
        cursor = connection.execute(
            """UPDATE services
               SET status = ?, error_log = ?
               WHERE name = ? COLLATE NOCASE""",
            ("RUNNING", "INFO: Recovered via ResolveDesk AI", service_name),
        )
        if cursor.rowcount == 0:
            return f"Service '{service_name}' was not found; no changes were made."

        connection.execute(
            """INSERT INTO audit_logs (timestamp, action, approved_by)
               VALUES (?, ?, ?)""",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"), fix_summary, "Human Operator"),
        )

    return f"Service '{service_name}' marked RUNNING and recovery recorded in the audit log."


@tool
def get_audit_logs() -> str:
    """Fetch and format the five most recent service recovery audit entries.

    Use this to review recent recorded actions, timestamps, and approving
    human operators in the local IT system database.
    """
    if not os.path.isfile(DATABASE_PATH):
        return "The IT system database was not found. Run setup_env.py first."

    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.row_factory = sqlite3.Row
        logs = connection.execute(
            """SELECT id, timestamp, action, approved_by
               FROM audit_logs
               ORDER BY id DESC
               LIMIT 5"""
        ).fetchall()

    if not logs:
        return "No audit log entries found."

    return "\n".join(
        f"ID: {row['id']} | Timestamp: {row['timestamp']} | "
        f"Action: {row['action']} | Approved by: {row['approved_by']}"
        for row in logs
    )


ALL_TOOLS = [
    check_service_health,
    search_runbooks,
    restart_and_heal_service,
    get_audit_logs,
]