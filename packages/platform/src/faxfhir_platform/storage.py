"""Object storage adapters implementing :class:`faxfhir_core.providers.ObjectStore`.

* :class:`S3ObjectStore`: boto3 against any S3 API (SeaweedFS locally, AWS S3 in
  production). Path-style addressing so a single local endpoint works.
* :class:`InMemoryObjectStore`: a dict, for unit tests and local experiments.

Keys come from :mod:`faxfhir_core.storage_keys` (content-addressed). Because the
same key always holds the same bytes, :meth:`put_if_absent` can skip uploads
that already happened, which makes retried stages cheap.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

_NOT_FOUND = {"404", "NoSuchKey", "NotFound"}


class ObjectNotFoundError(KeyError):
    """The key does not exist."""


@dataclass(frozen=True, slots=True)
class S3Settings:
    endpoint_url: str | None
    """None means the AWS default endpoint for the region."""
    bucket: str
    access_key: str | None = None
    secret_key: str | None = None
    region: str = "us-east-1"


class S3ObjectStore:
    def __init__(self, settings: S3Settings, *, client: Any | None = None) -> None:
        self.bucket = settings.bucket
        self._client = client or boto3.client(
            "s3",
            endpoint_url=settings.endpoint_url,
            aws_access_key_id=settings.access_key,
            aws_secret_access_key=settings.secret_key,
            region_name=settings.region,
            config=Config(
                s3={"addressing_style": "path"},
                retries={"max_attempts": 5, "mode": "standard"},
                connect_timeout=5,
                read_timeout=30,
            ),
        )

    def put(self, *, key: str, data: bytes, content_type: str) -> None:
        self._client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def get(self, *, key: str) -> bytes:
        try:
            response = self._client.get_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if _error_code(exc) in _NOT_FOUND:
                raise ObjectNotFoundError(key) from None
            raise
        body: bytes = response["Body"].read()
        return body

    def exists(self, *, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if _error_code(exc) in _NOT_FOUND:
                return False
            raise
        return True

    def put_if_absent(self, *, key: str, data: bytes, content_type: str) -> bool:
        """Upload unless the key exists. Returns True if this call uploaded."""
        if self.exists(key=key):
            return False
        self.put(key=key, data=data, content_type=content_type)
        return True

    def delete(self, *, key: str) -> None:
        """S3 answers a missing key like a deleted one. On a versioned bucket old
        versions stay until a lifecycle rule expires them (docs/SECURITY.md)."""
        self._client.delete_object(Bucket=self.bucket, Key=key)

    def ping(self) -> bool:
        """Readiness check: the bucket is reachable with these credentials."""
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except Exception:  # any failure means not ready
            return False
        return True


def _error_code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", ""))


class InMemoryObjectStore:
    """Thread-safe dict-backed store with the same contract as :class:`S3ObjectStore`."""

    def __init__(self) -> None:
        self._objects: dict[str, tuple[bytes, str]] = {}
        self._lock = threading.Lock()
        self.put_count = 0

    def put(self, *, key: str, data: bytes, content_type: str) -> None:
        with self._lock:
            self._objects[key] = (bytes(data), content_type)
            self.put_count += 1

    def get(self, *, key: str) -> bytes:
        with self._lock:
            if key not in self._objects:
                raise ObjectNotFoundError(key)
            return self._objects[key][0]

    def exists(self, *, key: str) -> bool:
        with self._lock:
            return key in self._objects

    def put_if_absent(self, *, key: str, data: bytes, content_type: str) -> bool:
        with self._lock:
            if key in self._objects:
                return False
            self._objects[key] = (bytes(data), content_type)
            self.put_count += 1
            return True

    def delete(self, *, key: str) -> None:
        with self._lock:
            self._objects.pop(key, None)

    def content_type(self, key: str) -> str:
        with self._lock:
            return self._objects[key][1]

    def ping(self) -> bool:
        return True
