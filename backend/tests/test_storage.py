import io

import boto3
import pytest
from botocore.stub import Stubber

from app import storage
from app.storage import MemoryStorage, S3Storage, StorageError, document_key


def make(bucket="bkt"):
    client = boto3.client(
        "s3",
        region_name="us-east-1",
        endpoint_url="http://localhost:9000",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    stub = Stubber(client)
    store = S3Storage(
        endpoint="http://localhost:9000",
        region="us-east-1",
        bucket=bucket,
        access_key_id="test",
        secret_access_key="test",
        client=client,
    )
    return store, stub


def test_put_sends_bucket_key_body_and_content_type():
    store, stub = make()
    stub.add_response(
        "put_object",
        {},
        {"Bucket": "bkt", "Key": "k.pdf", "Body": b"data", "ContentType": "application/pdf"},
    )
    with stub:
        store.put("k.pdf", b"data", "application/pdf")
        stub.assert_no_pending_responses()


def test_get_returns_object_bytes():
    store, stub = make()
    stub.add_response(
        "get_object", {"Body": io.BytesIO(b"hello")}, {"Bucket": "bkt", "Key": "k.pdf"}
    )
    with stub:
        assert store.get("k.pdf") == b"hello"


def test_missing_object_raises_storage_error():
    store, stub = make()
    stub.add_client_error("get_object", service_error_code="NoSuchKey", http_status_code=404)
    with stub:
        with pytest.raises(StorageError):
            store.get("nope.pdf")


def test_delete_calls_delete_object():
    store, stub = make()
    stub.add_response("delete_object", {}, {"Bucket": "bkt", "Key": "k.pdf"})
    with stub:
        store.delete("k.pdf")
        stub.assert_no_pending_responses()


def test_get_storage_is_none_until_fully_configured(monkeypatch):
    values = {
        "storage_endpoint": "http://localhost:9000",
        "storage_region": "us-east-1",
        "storage_bucket": "bkt",
        "storage_access_key_id": "test",
        "storage_secret_access_key": "test",
    }
    for name in values:
        monkeypatch.setattr(storage.settings, name, "")
    storage.get_storage.cache_clear()
    assert storage.get_storage() is None

    for name, value in values.items():
        monkeypatch.setattr(storage.settings, name, value)
        storage.get_storage.cache_clear()
        if name != "storage_secret_access_key":
            assert storage.get_storage() is None
    assert isinstance(storage.get_storage(), S3Storage)
    storage.get_storage.cache_clear()


def test_document_key_format():
    assert document_key("u1", "d1") == "documents/u1/d1.pdf"


def test_memory_storage_round_trip():
    store = MemoryStorage()
    store.put("a", b"x", "application/pdf")
    assert store.get("a") == b"x"
    store.delete("a")
    with pytest.raises(StorageError):
        store.get("a")
