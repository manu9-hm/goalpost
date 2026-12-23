"""Download the bank's files, check them, and copy them into `raw` exactly as they are."""

import csv
import hashlib
import io
import urllib.request
from pathlib import Path

from .config import DATA, connect

# Pinned to one commit. The checksums also match a second, independent copy of the data
# (github.com/ldaniel/R_Bank_Berka) once Windows line endings are removed.
SOURCE = (
    "https://raw.githubusercontent.com/zhouxu-ds/loan-default-prediction/"
    "0e2351e8de14bab230cd9176678f103c8f05521c/data/{}.asc"
)
FILES = {
    "account": "215f4bfcb2520ab8d41154f22b5b294050cc142bb0c7362b05ab6da4742432eb",
    "card": "a4531f8d48f21ed54ba994701547170eac156260fe5c781ec8e2063e1976ba25",
    "client": "2b2f5253f21418c4e1366051a988d5e184dd18d3f2159d28dd9fd086819c15e9",
    "disp": "77e08c0988473998abe8b1802446c7c1c1eccb76841c34295baa9b9fdc98d4cc",
    "district": "d5422aa7326fde860b7285adee5e454d914f70900b66c6411528b2b8893ba0ce",
    "loan": "0cf9fbe7ec2ebb7a2547243d9af5f63f8c064e8f9982917cc000292bcee1fa1e",
    "order": "c1d909d5d8a56ce679646c3f56544053ecec4d9688e995758e7a58532e811d00",
    "trans": "111c70dc6626411d1d6547245c318b507e0c2892093f092d579468b71619bd3e",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def fetch(folder: Path = DATA) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, want in FILES.items():
        path = folder / f"{name}.asc"
        if path.exists() and digest(path.read_bytes()) == want:
            continue
        with urllib.request.urlopen(SOURCE.format(name), timeout=120) as response:  # noqa: S310
            data = response.read()
        if digest(data) != want:
            raise RuntimeError(f"{name}.asc does not match its checksum; refusing to load it")
        path.write_bytes(data)
        print(f"downloaded {name}.asc")


def load(folder: Path = DATA) -> dict[str, int]:
    """Load every column as text. dbt decides types and meaning, where they can be tested."""
    counts = {}
    with connect() as conn:
        conn.execute("create schema if not exists raw")
        for name in FILES:
            text = (folder / f"{name}.asc").read_text(encoding="utf-8")
            rows = csv.reader(io.StringIO(text), delimiter=";")
            header = [column.lower() for column in next(rows)]
            columns = ", ".join(f'"{column}" text' for column in header)
            conn.execute(f'drop table if exists raw."{name}" cascade')
            conn.execute(f'create table raw."{name}" ({columns})')
            with conn.cursor().copy(f'copy raw."{name}" from stdin') as copy:
                n = 0
                for row in rows:
                    copy.write_row(row)
                    n += 1
            counts[name] = n
    return counts
