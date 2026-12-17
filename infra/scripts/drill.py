"""Backup and restore drill, with several workers (PLAN 8.11, docs/RUNBOOK.md section 7).

    just drill                       # or: python infra/scripts/drill.py --workers 1 3

For each worker count: a fresh database and object store, the same synthetic faxes, and
that many real worker containers until nothing is left to do. Then, for the last one:

1. back up as the runbook says: pg_dump of the database, a copy of the object store volume
2. delete both, as if the machine was lost
3. restore into new containers and check that nothing is missing

Everything runs in its own containers, network and volumes (prefix ``faxfhir-drill``) and
is removed at the end. The stack from `just up` is not touched. No model, no EHR and no
network: the offline rules read the faxes, and documents stop before the EHR match.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.ingest import ingest_bytes
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import make_engine, make_session_factory, session_scope
from faxfhir_platform.db.migrate import upgrade
from faxfhir_platform.storage import S3ObjectStore, S3Settings

PREFIX = "faxfhir-drill"
POSTGRES = "postgres:16.16"
SEAWEED = "chrislusf/seaweedfs:4.56"
PG_PORT, S3_PORT = 55560, 55561
BUCKET = "faxfhir-documents"
WAIT_SECONDS = 600.0
PASSWORD = secrets.token_hex(16)
"""For both throwaway services. Only this run knows it."""

UNFINISHED = "stage <> 'match' AND state IN ('queued', 'running')"
"""The match stage needs an EHR, so its jobs stay queued. They must survive the restore."""

TABLE_CONTENT = """
    SELECT count(*), coalesce(md5(string_agg(md5(t::text), '' ORDER BY md5(t::text))), '-')
    FROM "{}" t
"""
"""Filled in with table names from the catalog, never with anybody's input."""


def say(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def docker(*args: str, stdin: bytes | None = None) -> bytes:
    done = subprocess.run(  # noqa: S603  (fixed program, arguments from this file)
        ["docker", *args],  # noqa: S607
        input=stdin,
        capture_output=True,
        check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(
            f"docker {args[0]} failed: {done.stderr.decode(errors='replace')[-600:]}"
        )
    return done.stdout


def wait_until(what: str, ready: Callable[[], bool], seconds: float = 60.0) -> None:
    deadline = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > deadline:
            raise TimeoutError(f"gave up waiting for {what}")
        time.sleep(0.5)


def remove_everything() -> None:
    names = docker("ps", "-aq", "--filter", f"name=^{PREFIX}-").decode().split()
    if names:
        docker("rm", "-f", *names)
    for kind in ("volume", "network"):
        found = docker(kind, "ls", "-q", "--filter", f"name=^{PREFIX}-").decode().split()
        if found:
            docker(kind, "rm", *found)


class Stack:
    """One Postgres and one object store, reachable from here and from the workers."""

    def __init__(self, name: str) -> None:
        self.name = f"{PREFIX}-{name}"
        self.volume = f"{self.name}-s3"
        self.pg = f"{self.name}-pg"
        self.s3 = f"{self.name}-seaweed"
        self.url = f"postgresql://faxfhir:{PASSWORD}@127.0.0.1:{PG_PORT}/faxfhir"
        self.factory: sessionmaker[Session] = make_session_factory(make_engine(self.url))
        self.client = boto3.client(
            "s3",
            endpoint_url=f"http://127.0.0.1:{S3_PORT}",
            aws_access_key_id="faxfhir",
            aws_secret_access_key=PASSWORD,
            region_name="us-east-1",
            config=Config(s3={"addressing_style": "path"}, connect_timeout=2, read_timeout=20),
        )
        self.store = S3ObjectStore(S3Settings(endpoint_url=None, bucket=BUCKET), client=self.client)

    def start(self) -> None:
        docker("network", "create", self.name)
        docker("volume", "create", self.volume)
        network = ("--network", self.name)
        docker(
            *("run", "-d", "--name", self.pg, *network, "-p", f"127.0.0.1:{PG_PORT}:5432"),
            *("-e", "POSTGRES_USER=faxfhir", "-e", f"POSTGRES_PASSWORD={PASSWORD}", POSTGRES),
        )
        identity = {
            "name": "faxfhir",
            "credentials": [{"accessKey": "faxfhir", "secretKey": PASSWORD}],
            "actions": ["Admin", "Read", "Write", "List"],
        }
        serve = (
            f"echo '{json.dumps({'identities': [identity]})}' > /tmp/s3.json && exec weed server"
            " -dir=/data -ip.bind=0.0.0.0 -volume.max=0 -master.volumeSizeLimitMB=1024"
            " -s3 -s3.port=8333 -s3.config=/tmp/s3.json"
        )
        docker(
            *("run", "-d", "--name", self.s3, *network, "-p", f"127.0.0.1:{S3_PORT}:8333"),
            *("-v", f"{self.volume}:/data", "--entrypoint", "/bin/sh", SEAWEED, "-c", serve),
        )
        wait_until("Postgres", self._database_answers)
        wait_until("the object store", self._store_answers)

    def _database_answers(self) -> bool:
        try:
            with session_scope(self.factory) as session:
                session.execute(text("SELECT 1"))
            return True
        except DBAPIError:
            return False

    def _store_answers(self) -> bool:
        try:
            if BUCKET not in {b["Name"] for b in self.client.list_buckets()["Buckets"]}:
                self.client.create_bucket(Bucket=BUCKET)
            # The bucket answers before the first volume can take a file.
            self.client.put_object(Bucket=BUCKET, Key="drill/ready", Body=b"ready")
            return True
        except (BotoCoreError, ClientError):
            return False

    def start_workers(self, image: str, count: int) -> None:
        env = {
            "FAXFHIR_DATABASE_URL": f"postgresql://faxfhir:{PASSWORD}@{self.pg}:5432/faxfhir",
            "FAXFHIR_S3_ENDPOINT_URL": f"http://{self.s3}:8333",
            "FAXFHIR_S3_BUCKET": BUCKET,
            "FAXFHIR_S3_ACCESS_KEY": "faxfhir",
            "FAXFHIR_S3_SECRET_KEY": PASSWORD,
            "FAXFHIR_LLM_PROVIDER": "rules",
            "FAXFHIR_OCR_PROVIDER": "local",
            # One OCR thread each: Tesseract would otherwise take four cores per worker.
            "OMP_THREAD_LIMIT": "1",
        }
        flags = [part for key, value in env.items() for part in ("-e", f"{key}={value}")]
        for n in range(1, count + 1):
            name = f"{self.name}-worker{n}"
            docker(
                "run", "-d", "--name", name, "--network", self.name, *flags, image, "faxfhir-worker"
            )

    def no_work_left(self) -> bool:
        gone = ("ps", "-aq", "--filter", f"name=^{self.name}-worker", "--filter", "status=exited")
        if docker(*gone).strip():
            raise RuntimeError("a worker stopped by itself")
        return self.number(f"SELECT count(*) FROM jobs WHERE {UNFINISHED}") == 0  # noqa: S608

    def number(self, sql: str) -> int:
        with session_scope(self.factory) as session:
            return int(session.execute(text(sql)).scalar_one())

    def snapshot(self) -> dict[str, str]:
        """Row count and content hash of every table."""
        found: dict[str, str] = {}
        with session_scope(self.factory) as session:
            tables = session.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
            ).scalars()
            for table in list(tables):
                row = session.execute(text(TABLE_CONTENT.format(table))).one()
                found[table] = f"{row[0]} rows {row[1]}"
        return found

    def objects(self) -> dict[str, str]:
        """sha256 of every stored file."""
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=BUCKET)
        keys = [item["Key"] for page in pages for item in page.get("Contents", [])]
        return {key: hashlib.sha256(self.store.get(key=key)).hexdigest() for key in keys}

    def destroy(self) -> None:
        self.factory.kw["bind"].dispose()
        remove_everything()


def process(stack: Stack, image: str, workers: int, faxes: list[bytes]) -> None:
    upgrade(stack.url)
    for data in faxes:
        ingest_bytes(
            session_factory=stack.factory,
            store=stack.store,
            data=data,
            source="upload",
            actor="system:drill",
        )
    began = time.monotonic()
    stack.start_workers(image, workers)
    wait_until("the first stage", lambda: stack.number("SELECT count(*) FROM stage_runs") > 0)
    started = time.monotonic()
    wait_until(
        "the queue to drain",
        stack.no_work_left,
        WAIT_SECONDS,
    )
    pages = stack.number("SELECT count(*) FROM pages")
    working = time.monotonic() - started
    say(
        f"{workers} worker(s): {len(faxes)} faxes, {pages} pages, {started - began:.0f} s until "
        f"the first stage ended, then {working:.0f} s ({len(faxes) * 60 / working:.1f} a minute)"
    )
    problems = {
        "failed stages": "SELECT count(*) FROM stage_runs WHERE outcome <> 'succeeded'",
        "stages that ran twice": "SELECT count(*) - count(DISTINCT (document_id, stage))"
        " FROM stage_runs",
        "dead letters": "SELECT count(*) FROM inbound_documents WHERE state = 'DEAD_LETTER'",
    }
    for what, sql in problems.items():
        check(f"no {what}", stack.number(sql) == 0)
    logs = [
        docker("logs", f"{stack.name}-worker{n}").count(b"job succeeded")
        for n in range(1, workers + 1)
    ]
    say(f"     stages finished by each worker: {logs}")


failures: list[str] = []


def check(what: str, ok: bool) -> None:
    say(f"{'ok  ' if ok else 'FAIL'} {what}")
    if not ok:
        failures.append(what)


def back_up(stack: Stack, folder: Path) -> tuple[bytes, bytes]:
    dump = docker("exec", stack.pg, "pg_dump", "-U", "faxfhir", "-Fc", "faxfhir")
    # A volume is copied while its server is stopped, or the copy can miss the last files.
    docker("stop", stack.s3)
    files = docker(
        *("run", "--rm", "--name", f"{PREFIX}-copy", "-v", f"{stack.volume}:/data:ro"),
        *("--entrypoint", "tar", POSTGRES, "-C", "/data", "-cf", "-", "."),
    )
    (folder / "faxfhir.dump").write_bytes(dump)
    (folder / "s3.tar").write_bytes(files)
    return (folder / "faxfhir.dump").read_bytes(), (folder / "s3.tar").read_bytes()


def restore(name: str, dump: bytes, files: bytes) -> Stack:
    stack = Stack(name)
    docker("volume", "create", stack.volume)
    docker(
        *("run", "--rm", "-i", "--name", f"{PREFIX}-copy", "-v", f"{stack.volume}:/data"),
        *("--entrypoint", "tar", POSTGRES, "-C", "/data", "-xf", "-"),
        stdin=files,
    )
    stack.start()
    docker(
        *("exec", "-i", stack.pg, "pg_restore", "-U", "faxfhir", "-d", "faxfhir"),
        *("--clean", "--if-exists", "--exit-on-error"),
        stdin=dump,
    )
    return stack


def audit_is_locked(stack: Stack) -> bool:
    try:
        with session_scope(stack.factory) as session:
            session.execute(text("UPDATE audit_events SET actor = 'x'"))
    except DBAPIError:
        return True
    return False


def drill(stack: Stack, image: str, faxes: list[bytes]) -> None:
    workers = docker("ps", "-q", "--filter", f"name=^{stack.name}-worker").decode().split()
    docker("stop", *workers)
    rows, objects = stack.snapshot(), stack.objects()
    with tempfile.TemporaryDirectory() as folder:
        began = time.monotonic()
        dump, files = back_up(stack, Path(folder))
        say(
            f"backup: {len(dump) / 1e6:.1f} MB database, {len(files) / 1e6:.1f} MB files, "
            f"{time.monotonic() - began:.0f} s"
        )
        stack.destroy()
        began = time.monotonic()
        restored = restore("restored", dump, files)
        say(f"restore into new containers: {time.monotonic() - began:.0f} s")

    check(f"all {len(rows)} tables have the same rows", restored.snapshot() == rows)
    check(f"all {len(objects)} files have the same bytes", restored.objects() == objects)
    with session_scope(restored.factory) as session:
        audit = verify_chain(session)
        originals = session.execute(text("SELECT storage_key, sha256 FROM inbound_documents"))
        intact = all(objects.get(row.storage_key) == row.sha256 for row in originals)
    check(f"audit chain intact ({audit.checked} events)", audit.ok and audit.checked > 0)
    check("audit rows still cannot be changed", audit_is_locked(restored))
    check("every document has its original file", intact)
    upgrade(restored.url)
    check("migrations have nothing to do", restored.snapshot() == rows)

    def send(data: bytes) -> bool:
        return ingest_bytes(
            session_factory=restored.factory,
            store=restored.store,
            data=data,
            source="upload",
            actor="system:drill",
        ).duplicate

    check("a fax sent again is recognized", send(faxes[0]))
    # A comment after the end of the file: the same fax with a new checksum.
    check("a new fax is accepted", not send(faxes[0] + b"\n% drill\n"))
    restored.start_workers(image, 1)
    wait_until(
        "the new fax",
        restored.no_work_left,
        WAIT_SECONDS,
    )
    queued = "SELECT count(*) FROM jobs WHERE stage = 'match' AND state = 'queued'"
    check("the restored stack processes it", restored.number(queued) == len(faxes) + 1)
    restored.destroy()


def main() -> int:
    parser = argparse.ArgumentParser(description="Backup and restore drill with several workers.")
    parser.add_argument("--image", default="faxfhir/worker:dev")
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 3])
    parser.add_argument("--count", type=int, default=12, help="how many faxes")
    parser.add_argument("--faxes", type=Path, default=Path("data/docs/42/clean"))
    args = parser.parse_args()
    paths = sorted(args.faxes.glob("*.pdf"))[: args.count]
    if not paths:
        sys.stderr.write(f"no PDF files in {args.faxes} (run `just data-build`)\n")
        return 2
    faxes = [path.read_bytes() for path in paths]
    remove_everything()
    try:
        for n, workers in enumerate(args.workers, start=1):
            stack = Stack(f"run{n}")
            stack.start()
            process(stack, args.image, workers, faxes)
            if n < len(args.workers):
                stack.destroy()
        drill(stack, args.image, faxes)
    finally:
        remove_everything()
    say(f"{len(failures)} problem(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
