"""Shared infrastructure for the FaxToFHIR api and worker.

Everything that does I/O and is used by more than one app lives here: the
Postgres schema and migrations, the hash-chained audit log, the job queue,
the object store adapter and logging setup. Pure domain logic stays in
:mod:`faxfhir_core`.
"""
