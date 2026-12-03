"""Build and query the local SQLite vector index."""
import hashlib
import json
import math
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

import sqlite_vec

ROOT = Path(__file__).parent
DOCUMENTS = ROOT / "corpus" / "documents.json"
INDEX = ROOT.parent / "data" / "practice3.sqlite3"
DIMENSIONS = 512


@contextmanager
def vector_db(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.enable_load_extension(True)
        try:
            sqlite_vec.load(db)
        finally:
            db.enable_load_extension(False)
        yield db


def embed(text):
    """Hash word prefixes to unit vectors, allowing common Russian inflections."""
    vector = [0.0] * DIMENSIONS
    for word in re.findall(r"[a-zа-я0-9]+", text.lower().replace("ё", "е")):
        if len(word) <= 2:
            continue
        key = word[:5] if len(word) > 5 else word
        digest = hashlib.blake2s(key.encode(), digest_size=4).digest()
        vector[int.from_bytes(digest, "little") % len(vector)] += 1
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norm for x in vector]


def build_index(path=INDEX):
    """Turn each document section into a versioned chunk with a stable ID."""
    raw = DOCUMENTS.read_bytes()
    signature = hashlib.sha256(raw + b"hash-prefix-v2-sqlite-vec").hexdigest()
    path.parent.mkdir(parents=True, exist_ok=True)
    with vector_db(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS index_version (signature TEXT)")
        if db.execute("SELECT signature FROM index_version").fetchone() == (signature,):
            return
        # Recheck after acquiring the write lock: another Streamlit session
        # may already have rebuilt the index while this one was waiting.
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT signature FROM index_version").fetchone() == (signature,):
            return
        # This table is a cache rebuilt entirely from the versioned corpus.
        db.execute("DROP TABLE IF EXISTS chunks")
        db.execute(f"""CREATE TABLE chunks (
            id TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            vector BLOB NOT NULL CHECK (typeof(vector) = 'blob' AND vec_length(vector) = {DIMENSIONS})
        )""")
        db.execute("DELETE FROM index_version")
        for document in json.loads(raw):
            fields = {k: document[k] for k in ("source", "version", "url", "current")}
            for section in document["sections"]:
                chunk = {**fields, **section, "id": f"{document['id']}-{section['id']}"}
                vector = embed(f"{section['heading']} {section['aliases']} {section['text']}")
                db.execute("INSERT INTO chunks VALUES (?, ?, ?)",
                           (chunk["id"], json.dumps(chunk), sqlite_vec.serialize_float32(vector)))
        db.execute("INSERT INTO index_version VALUES (?)", (signature,))


def search(question, minimum, path=INDEX):
    """Rank chunks by cosine similarity, retaining historical hits for inspection."""
    build_index(path)
    vector = embed(question)
    if not any(vector):
        return []
    with vector_db(path) as db:
        matches = db.execute("""
            WITH ranked AS (
                SELECT id, payload, 1.0 - vec_distance_cosine(vector, :vector) AS similarity
                FROM chunks
            )
            SELECT payload, similarity FROM ranked
            WHERE similarity >= :minimum
            ORDER BY similarity DESC, id
        """, {"vector": sqlite_vec.serialize_float32(vector), "minimum": minimum})
        return [{**json.loads(payload), "similarity": round(score, 4)} for payload, score in matches]
