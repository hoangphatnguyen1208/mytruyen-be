import csv
import gzip
import sqlite3
import sys
import numpy as np

# Release the source read lock before formatting millions of floats.
db = sqlite3.connect(":memory:")
with sqlite3.connect(sys.argv[1]) as source:
    source.backup(db)
with db, gzip.open(sys.argv[2],"wt",encoding="utf8",newline="",compresslevel=1) as out:
    writer = csv.writer(out,lineterminator="\n")
    for book_id,digest,vector in db.execute("select id,hash,vector from seed"):
        writer.writerow([book_id,digest,"["+",".join(format(x,".9g") for x in np.frombuffer(vector,dtype=np.float32))+"]"])
