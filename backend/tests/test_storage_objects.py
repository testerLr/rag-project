import uuid

import pytest

from app.storage.objects import MinioObjectStore, build_object_key


def test_build_object_key_follows_the_designed_layout():
    kb_id = uuid.UUID("11111111-1111-1111-1111-111111111111")
    doc_id = uuid.UUID("22222222-2222-2222-2222-222222222222")
    assert build_object_key(kb_id, doc_id, "手册.pdf") == f"{kb_id}/{doc_id}/手册.pdf"


@pytest.mark.parametrize(
    ("supplied", "expected_tail"),
    [
        ("../../etc/passwd", "passwd"),
        ("..\\..\\windows\\system32\\cfg", "cfg"),
        ("/absolute/path/report.pdf", "report.pdf"),
        ("", "unnamed"),
        ("...", "..."),
    ],
)
def test_build_object_key_strips_path_traversal(supplied, expected_tail):
    # 客户端可以随便传文件名。不过一遍，别人就能写到别的前缀下
    key = build_object_key(uuid.uuid4(), uuid.uuid4(), supplied)
    assert key.endswith("/" + expected_tail)
    assert ".." not in key.split("/")[-1] or expected_tail == "..."


def test_minio_store_requires_a_bucket():
    with pytest.raises(ValueError):
        MinioObjectStore(
            endpoint="localhost:9000",
            access_key="a",
            secret_key="b",
            bucket="",
        )
