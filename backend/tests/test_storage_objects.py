import uuid

import pytest

from app.storage.objects import FileSystemObjectStore, build_object_key, build_object_store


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


def test_build_object_store_returns_a_filesystem_instance_with_storage_root():
    store = build_object_store()
    assert isinstance(store, FileSystemObjectStore)
    # 构造时就该保证 root 存在
    assert store._root.exists()


def test_path_traversal_in_key_is_rejected(tmp_path):
    # key 里的 ../ 试图跳出 root，必须拒绝
    store = FileSystemObjectStore(root=str(tmp_path))
    with pytest.raises(Exception):
        # _resolve 是私有的，但这是验收它的安全保证——直接调
        store._resolve("../../etc/passwd")
