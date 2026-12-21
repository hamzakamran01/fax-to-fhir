"""Object store adapters. S3 calls are checked with botocore's Stubber (no network)."""

from __future__ import annotations

import io

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber

from faxfhir_core.providers import ObjectStore
from faxfhir_platform.storage import (
    InMemoryObjectStore,
    ObjectNotFoundError,
    S3ObjectStore,
    S3Settings,
)

SETTINGS = S3Settings(
    endpoint_url="http://127.0.0.1:8333",
    bucket="test-bucket",
    access_key="test-access",
    secret_key="test-secret",
)


@pytest.fixture
def stubbed() -> tuple[S3ObjectStore, Stubber]:
    client = boto3.client(
        "s3",
        endpoint_url=SETTINGS.endpoint_url,
        aws_access_key_id="x",
        aws_secret_access_key="x",
        region_name="us-east-1",
    )
    return S3ObjectStore(SETTINGS, client=client), Stubber(client)


def test_both_adapters_satisfy_the_protocol() -> None:
    assert isinstance(InMemoryObjectStore(), ObjectStore)
    assert isinstance(S3ObjectStore(SETTINGS), ObjectStore)


def test_put_sends_bucket_key_and_type(stubbed: tuple[S3ObjectStore, Stubber]) -> None:
    store, stub = stubbed
    stub.add_response(
        "put_object",
        {},
        {"Bucket": "test-bucket", "Key": "k", "Body": b"data", "ContentType": "image/png"},
    )
    with stub:
        store.put(key="k", data=b"data", content_type="image/png")
    stub.assert_no_pending_responses()


def test_get_returns_body(stubbed: tuple[S3ObjectStore, Stubber]) -> None:
    store, stub = stubbed
    body = StreamingBody(io.BytesIO(b"hello"), len(b"hello"))
    stub.add_response("get_object", {"Body": body}, {"Bucket": "test-bucket", "Key": "k"})
    with stub:
        assert store.get(key="k") == b"hello"


def test_missing_key_raises_not_found(stubbed: tuple[S3ObjectStore, Stubber]) -> None:
    store, stub = stubbed
    stub.add_client_error("get_object", service_error_code="NoSuchKey", http_status_code=404)
    with stub, pytest.raises(ObjectNotFoundError):
        store.get(key="missing")


def test_delete_is_safe_to_repeat(stubbed: tuple[S3ObjectStore, Stubber]) -> None:
    store, stub = stubbed
    stub.add_response("delete_object", {}, {"Bucket": "test-bucket", "Key": "k"})
    with stub:
        store.delete(key="k")
    stub.assert_no_pending_responses()

    memory = InMemoryObjectStore()
    memory.put(key="k", data=b"x", content_type="image/png")
    memory.delete(key="k")
    memory.delete(key="k")
    assert not memory.exists(key="k")


def test_exists_maps_404_to_false_and_other_errors_raise(
    stubbed: tuple[S3ObjectStore, Stubber],
) -> None:
    store, stub = stubbed
    stub.add_response("head_object", {}, {"Bucket": "test-bucket", "Key": "a"})
    stub.add_client_error("head_object", service_error_code="404", http_status_code=404)
    stub.add_client_error("head_object", service_error_code="AccessDenied", http_status_code=403)
    with stub:
        assert store.exists(key="a")
        assert not store.exists(key="b")
        with pytest.raises(Exception, match="AccessDenied"):
            store.exists(key="c")


def test_put_if_absent_skips_existing(stubbed: tuple[S3ObjectStore, Stubber]) -> None:
    store, stub = stubbed
    stub.add_response("head_object", {}, {"Bucket": "test-bucket", "Key": "a"})
    with stub:
        assert not store.put_if_absent(key="a", data=b"x", content_type="image/png")
    stub.assert_no_pending_responses()


def test_ping(stubbed: tuple[S3ObjectStore, Stubber]) -> None:
    store, stub = stubbed
    stub.add_response("head_bucket", {}, {"Bucket": "test-bucket"})
    stub.add_client_error("head_bucket", service_error_code="NoSuchBucket", http_status_code=404)
    with stub:
        assert store.ping()
        assert not store.ping()


def test_in_memory_store_round_trip() -> None:
    store = InMemoryObjectStore()
    assert not store.exists(key="k")
    assert store.put_if_absent(key="k", data=b"v", content_type="application/pdf")
    assert not store.put_if_absent(key="k", data=b"other", content_type="application/pdf")
    assert store.get(key="k") == b"v"
    assert store.content_type("k") == "application/pdf"
    assert store.put_count == 1
    with pytest.raises(ObjectNotFoundError):
        store.get(key="nope")
