# pip install pyarrow fsspec aiohttp requests pandas
import fsspec, pyarrow as pa, pyarrow.parquet as pq, requests

MANIFEST = "https://app.ideascore.online/api/public/downloads/m/eyJvIjoicGFuaWl0IiwiZiI6ImRzOmRsXzA2ZjljNjViMzNiNCIsInAiOiJmZWVkIiwiZSI6MTc5ODIxOTMwMSwicyI6ImRzbTphcHBsXzUxM2UxYzlkNDJhNTpvZGlzaGEtZW5lcmd5LWlubm92YXRpb24taGFja2F0aG9uLTIwMjc6ZGxfMDZmOWM2NWIzM2I0OjAifQ.R44K18hCpImMedcrlh_ay9nUCnV48dhEcFdNcSoY2y4"
files = requests.get(MANIFEST, timeout=60).json()["files"]   # path, size and url of every file
http = fsspec.filesystem("https")

def read(part="", columns=None):
    """Reads only the columns (and row groups) it needs, straight from storage."""
    tables = []
    for f in files:
        if f["path"].endswith(".parquet") and part in f["path"]:
            with http.open(f["url"], "rb", block_size=8 * 2**20) as fh:
                tables.append(pq.read_table(fh, columns=columns))
    return pa.concat_tables(tables).to_pandas()

train = read("/train/")
print(train.shape)