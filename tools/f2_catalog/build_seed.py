"""Build/resume a catalog seed keyed by the same content hash as PostgreSQL."""
import argparse
import csv
import gzip
import os
import sqlite3
import time

from services.f2llm.encoder import Encoder, fingerprint


def main():
    p = argparse.ArgumentParser()
    for arg in ("catalog", "model_directory", "cache"):
        p.add_argument(arg)
    p.add_argument("--threads", type=int, default=4)
    args = p.parse_args()
    encoder = Encoder(args.model_directory, args.threads)
    db = sqlite3.connect(args.cache)
    db.execute("create table if not exists seed(id integer primary key, hash text, vector blob)")
    known = dict(db.execute("select id, hash from seed"))
    todo = []
    with gzip.open(args.catalog, "rt", encoding="utf8", newline="") as stream:
        for id_text, text in csv.reader(stream):
            book_id = int(id_text)
            digest = fingerprint(text)
            if known.get(book_id) != digest:
                todo.append((book_id, digest, encoder.tokenizer.encode(text).ids))
    todo.sort(key=lambda row: len(row[2]))
    start = time.monotonic()
    i = 0
    while i < len(todo):
        length = len(todo[i][2])
        count = min(32, max(1, 4096 // length), max(1, 900000 // (length * length)))
        batch = todo[i:i+count]
        vectors = encoder.batch([row[2] for row in batch])
        db.executemany("insert or replace into seed values (?,?,?)",
                       [(book_id, digest, v.tobytes()) for (book_id, digest, _), v in zip(batch, vectors)])
        i += len(batch)
        if i // 128 != (i-len(batch)) // 128 or i == len(todo):
            db.commit()
        if i // 1024 != (i-len(batch)) // 1024 or i == len(todo):
            print(f"{i}/{len(todo)} in {time.monotonic()-start:.0f}s", flush=True)
    db.close()


if __name__ == "__main__":
    main()
