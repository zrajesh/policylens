"""The S3 adapter against the local S3-compatible server from ./init.sh (MinIO, or moto without Docker).

Uses throwaway credentials: the local servers accept any key pair, and nothing here reaches R2.
"""

import os
import uuid

import httpx
import pytest

from policylens.adapters.providers.storage import S3Storage
from policylens.adapters.resilience import Retry, RetryPolicy
from policylens.domain.errors import NotFound

pytestmark = pytest.mark.integration

ENDPOINT = os.environ.get("S3_ENDPOINT_URL", "http://localhost:9000")
LOCAL_KEY_ID = "localtestkey"
LOCAL_SECRET = "localtestsecret"  # noqa: S105 (throwaway local credential, accepted by any value)


@pytest.fixture()
async def store() -> S3Storage:
    bucket = f"it-{uuid.uuid4().hex[:12]}"
    storage = S3Storage(
        ENDPOINT, bucket, "us-east-1", LOCAL_KEY_ID, LOCAL_SECRET, Retry(RetryPolicy(timeout_s=5.0, retries=1))
    )
    # Create the bucket with a signed request through the same signer.
    async with httpx.AsyncClient(timeout=5) as http:
        response = await http.send(storage._signed("PUT", f"{ENDPOINT}/{bucket}"))
    if response.status_code >= 400 and response.status_code != 409:
        pytest.fail(f"could not create a bucket on {ENDPOINT}: HTTP {response.status_code}. Run ./init.sh")
    return storage


async def test_put_get_delete_round_trip(store: S3Storage) -> None:
    await store.put("users/u1/policies/p1.pdf", b"%PDF-1.7 synthetic", "application/pdf")
    assert await store.get("users/u1/policies/p1.pdf") == b"%PDF-1.7 synthetic"
    await store.delete("users/u1/policies/p1.pdf")
    await store.delete("users/u1/policies/p1.pdf")
    with pytest.raises(NotFound):
        await store.get("users/u1/policies/p1.pdf")


async def test_presigned_put_then_get_work_without_credentials(store: S3Storage) -> None:
    put_url = store.presign_put("users/u1/direct.pdf", "application/pdf", 300)
    async with httpx.AsyncClient(timeout=5) as http:
        uploaded = await http.put(put_url, content=b"%PDF-1.7 direct", headers={"Content-Type": "application/pdf"})
        assert uploaded.status_code == 200, uploaded.text
        fetched = await http.get(store.presign_get("users/u1/direct.pdf", 300))
    assert fetched.content == b"%PDF-1.7 direct"
