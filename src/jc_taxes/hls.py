"""Packed HLS account records: `data/hls/{muni}.parquet`.

`jct fetch` caches one `data/cache/{muni}/{account}.json.gz` per account (~70k
for Jersey City). Downstream stages read the packed file instead: one DVX object
rather than 70k (a Batch job pulling the cache dir spent most of an hour on
per-object fetches), and a fixed, sorted iteration order (a directory glob's
order is filesystem-dependent, and "first record wins" lookups depended on it).
"""
import gzip
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import md5
from pathlib import Path
from queue import Queue
from time import time

import click
import pyarrow as pa
import pyarrow.parquet as pq
from utz import err

from .paths import DATA, MUNIS, cache_dir

PACKED = DATA / "hls"
# Rows per row group, and per write: bounds memory to one batch of records.
BATCH = 5_000
SCHEMA = pa.schema([("account", pa.string()), ("json", pa.string())])


def packed_path(muni: str = "JerseyCity") -> Path:
    return PACKED / f"{muni}.parquet"


def pack(src: Path, out: Path) -> int:
    """Stream `src/*.json.gz` (sorted by account) into `out` (`account`, `json` columns)."""
    paths = sorted(src.glob("*.json.gz"))
    out.parent.mkdir(parents=True, exist_ok=True)
    with pq.ParquetWriter(out, SCHEMA, compression="zstd") as w:
        for i in range(0, len(paths), BATCH):
            accounts, texts = [], []
            for path in paths[i:i + BATCH]:
                with gzip.open(path, "rt") as f:
                    # Re-serialize compactly: stable bytes regardless of the cached file's formatting.
                    texts.append(json.dumps(json.load(f), separators=(",", ":"), ensure_ascii=False))
                accounts.append(path.name.removesuffix(".json.gz"))
            w.write_table(pa.table({"account": accounts, "json": texts}, schema=SCHEMA))
            err(f"  {min(i + BATCH, len(paths))}/{len(paths)}")
    return len(paths)


def iter_records(path: Path | None = None) -> Iterator[dict]:
    """Yield each packed account's parsed JSON, in account order (one row group in memory at a time)."""
    pf = pq.ParquetFile(path or packed_path())
    for batch in pf.iter_batches(columns=["json"], batch_size=BATCH):
        for text in batch.column(0).to_pylist():
            yield json.loads(text)


@click.group()
def hls():
    """HLS account records."""


@hls.command("pack")
@click.option("-m", "--muni", type=click.Choice(sorted(MUNIS)), default="JerseyCity", show_default=True)
def pack_cmd(muni: str):
    """Pack `data/cache/{muni}/*.json.gz` → `data/hls/{muni}.parquet`."""
    out = packed_path(muni)
    n = pack(cache_dir(muni), out)
    err(f"wrote {out}: {n} accounts ({out.stat().st_size / 1e6:.1f} MB)")


# Refresh checkpoints: R2 `{CKPT}/{muni}/{run}/part-NNNNN.parquet`, PART accounts each.
CKPT = "tmp/hls-refresh"
PART = 1_000


def _md5(path: Path) -> str:
    h = md5()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def recorded(path: Path) -> Path:
    """`path`'s content as its committed `.dvc` records it: the workspace file if its
    md5 matches, else the object fetched from the R2 DVC remote (Batch workspaces
    start without it, and a laptop's copy may be stale)."""
    from dvx.run.dvc_files import read_dvc_file
    from .r2 import R2_BUCKET, _client

    rec = read_dvc_file(path)
    if rec is None or not rec.md5:
        raise click.ClickException(f"{path}.dvc records no md5")
    if path.exists() and _md5(path) == rec.md5:
        return path
    dest = path.with_name(f".{path.name}.{rec.md5}")
    if not (dest.exists() and _md5(dest) == rec.md5):
        key = f".dvc/cache/files/md5/{rec.md5[:2]}/{rec.md5[2:]}"
        err(f"fetching recorded {path} ({rec.md5[:8]}) from R2")
        _client().download_file(R2_BUCKET, key, str(dest))
        if (got := _md5(dest)) != rec.md5:
            raise click.ClickException(f"{key}: md5 {got} ≠ recorded {rec.md5}")
    return dest


def chunks(pf: pq.ParquetFile, n: int) -> Iterator[pa.Table]:
    """`pf`'s rows (`account`, `json`) in consecutive tables of exactly `n` rows (the last may be shorter)."""
    buf: list[pa.RecordBatch] = []
    rows = 0
    for batch in pf.iter_batches(columns=["account", "json"], batch_size=n):
        buf.append(batch)
        rows += batch.num_rows
        while rows >= n:
            t = pa.Table.from_batches(buf)
            yield t.slice(0, n)
            rest = t.slice(n)
            buf, rows = rest.to_batches(), rest.num_rows
    if rows:
        yield pa.Table.from_batches(buf)


@hls.command("codes")
@click.option("-m", "--muni", type=click.Choice(sorted(MUNIS)), default="JerseyCity", show_default=True)
@click.option("-y", "--year", "years", multiple=True, type=int, help="Tax year(s) (default: all)")
def codes(muni: str, years: tuple[int, ...]):
    """Billed / paid per tax year and `TransCode`, with each code's most common descriptions (TSV)."""
    from collections import Counter, defaultdict

    tot: dict[tuple[int, int], list[float]] = defaultdict(lambda: [0.0, 0.0])
    accts: dict[tuple[int, int], set[str]] = defaultdict(set)
    descs: dict[int, Counter] = defaultdict(Counter)
    for data in iter_records(packed_path(muni)):
        acct = data.get("accountInquiryVM", {})
        for d in acct.get("Details") or []:
            year = d.get("TaxYear")
            if not year or (years and year not in years):
                continue
            k = (year, d.get("TransCode") or 0)
            tot[k][0] += d.get("Billed") or 0
            tot[k][1] -= d.get("Paid") or 0  # Paid is negative in source
            accts[k].add(acct.get("AccountNumber"))
            descs[k[1]][str(d.get("Description") or "").strip()] += 1
    print("year\tcode\tbilled\tpaid\taccounts\tdescriptions")
    for (year, code), (billed, paid) in sorted(tot.items()):
        top = "; ".join(f"{s} ({n})" for s, n in descs[code].most_common(3))
        print(f"{year}\t{code}\t{billed:.2f}\t{paid:.2f}\t{len(accts[year, code])}\t{top}")


@hls.command("refresh")
@click.option("-d", "--delay", default=0.5, show_default=True, help="Min delay between one worker's requests (sec)")
@click.option("-D", "--max-delay", default=1.0, show_default=True, help="Max delay between one worker's requests (sec)")
@click.option("-j", "--jobs", default=2, show_default=True, help="Concurrent workers")
@click.option("-l", "--limit", default=0, help="Only the first N accounts (testing; use with -o)")
@click.option("-m", "--muni", type=click.Choice(sorted(MUNIS)), default="JerseyCity", show_default=True)
@click.option("-o", "--output", default=None, help="Output parquet (default: the packed file)")
@click.option("-r", "--run", envvar="HLS_RUN", default=None, help="Checkpoint id; rerunning with the same id resumes (default: today, UTC)")
def refresh(delay: float, max_delay: float, jobs: int, limit: int, muni: str, output: str | None, run: str | None):
    """Re-fetch every packed account from HLS, in packed order, into a new packed file.

    Each PART accounts are checkpointed to R2, so an interrupted run (e.g. a Spot
    reclaim in Batch) resumes where it stopped. An account HLS rejects or keeps
    failing on keeps its prior record. Discovering accounts HLS added since the
    last enumeration is `jct enumerate-accounts`' job, not this one's.
    """
    from .api import HLSClient
    from .paths import ROOT
    from .r2 import R2_BUCKET, _client

    path = packed_path(muni)
    out = Path(output) if output else path
    prior = recorded(path)
    pf = pq.ParquetFile(prior)
    accounts = pq.read_table(prior, columns=["account"]).column(0).to_pylist()
    if limit:
        accounts = accounts[:limit]
    parts = [accounts[i:i + PART] for i in range(0, len(accounts), PART)]
    run = run or datetime.now(timezone.utc).date().isoformat()
    prefix = f"{CKPT}/{muni}/{run}"
    s3 = _client()
    done = {
        o["Key"]
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=R2_BUCKET, Prefix=f"{prefix}/")
        for o in page.get("Contents", [])
    }
    local = ROOT / "tmp" / "hls-refresh" / muni / run
    local.mkdir(parents=True, exist_ok=True)
    err(f"{len(accounts)} accounts, {len(parts)} parts; checkpoints R2 {prefix}/ ({len(done)} present)")

    idle: Queue = Queue()
    for _ in range(jobs):
        idle.put(HLSClient(muni=muni, cache_dir=local, min_delay=delay, max_delay=max_delay))

    def fetch(account: str) -> str | None:
        client = idle.get()
        try:
            d = client.fetch_raw(account)
        finally:
            idle.put(client)
        return None if d is None else json.dumps(d, separators=(",", ":"), ensure_ascii=False)

    def key(i: int) -> str:
        return f"{prefix}/part-{i:05d}.parquet"

    with ThreadPoolExecutor(jobs) as ex:
        for i, part in enumerate(parts):
            if key(i) in done:
                continue
            t0 = time()
            texts = list(ex.map(fetch, part))
            if texts.count(None) > len(part) // 2:
                # Not checkpointed: a rerun retries this part.
                raise click.ClickException(f"part {i}: {texts.count(None)} of {len(part)} accounts failed; is HLS refusing requests?")
            tmp = local / f"part-{i:05d}.parquet"
            pq.write_table(pa.table({"account": part, "json": texts}, schema=SCHEMA), tmp, compression="zstd")
            s3.upload_file(str(tmp), R2_BUCKET, key(i))
            tmp.unlink()
            err(f"  part {i + 1}/{len(parts)}: {texts.count(None)} of {len(part)} failed ({time() - t0:.0f}s)")
    while not idle.empty():
        idle.get().close()

    # Merge in packed order; failed accounts keep their prior record.
    kept = 0
    tmp_out = out.with_name(f".{out.name}.tmp")
    tmp_out.parent.mkdir(parents=True, exist_ok=True)
    with pq.ParquetWriter(tmp_out, SCHEMA, compression="zstd") as w:
        for i, (part, old) in enumerate(zip(parts, chunks(pf, PART))):
            tmp = local / f"part-{i:05d}.parquet"
            s3.download_file(R2_BUCKET, key(i), str(tmp))
            new = pq.read_table(tmp)
            tmp.unlink()
            old = old.slice(0, len(part))  # `-l` can end mid-chunk
            if new.column("account").to_pylist() != part or old.column("account").to_pylist() != part:
                raise click.ClickException(f"part {i}: accounts don't line up with the prior packed file")
            texts = [n if n is not None else o for n, o in zip(new.column("json").to_pylist(), old.column("json").to_pylist())]
            kept += new.column("json").null_count
            w.write_table(pa.table({"account": part, "json": texts}, schema=SCHEMA))
    tmp_out.replace(out)
    if prior != path:
        prior.unlink()
    err(f"wrote {out}: {len(accounts)} accounts, {kept} kept their prior record ({out.stat().st_size / 1e6:.1f} MB)")
    err(f"checkpoints left at R2 {prefix}/ (delete once the new file is pushed)")
