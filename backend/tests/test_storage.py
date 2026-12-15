from types import SimpleNamespace

import alibabacloud_oss_v2 as oss
import pytest

from app.core.config import Settings
from app.storage.oss import ObjectMissing, ObjectStorage, StorageUnavailable


def test_oss_upload_sets_private_acl_explicitly():
    writes = []
    storage = ObjectStorage(Settings(oss_bucket="test-bucket"))
    storage.client = SimpleNamespace(put_object=writes.append)

    storage.put("uploads/owner/asset/source", b"sample", "image/png")

    assert len(writes) == 1
    assert writes[0].acl == "private"
    assert writes[0].content_type == "image/png"


@pytest.mark.parametrize(("code", "status", "expected"), [
    ("NoSuchKey", 404, ObjectMissing),
    ("AccessDenied", 403, StorageUnavailable),
])
def test_oss_sdk_errors_distinguish_missing_objects(code, status, expected):
    def get_object(_request):
        raise oss.exceptions.OperationError(
            name="GetObject",
            error=oss.exceptions.ServiceError(
                code=code, status_code=status, request_id="test", message="Simulated OSS error",
                ec=None, timestamp=None, request_target=None,
            ),
        )

    storage = ObjectStorage(Settings(oss_bucket="test-bucket"))
    storage.client = SimpleNamespace(get_object=get_object)
    with pytest.raises(expected) as caught:
        storage.get("games/test/example.txt")
    assert type(caught.value) is expected
