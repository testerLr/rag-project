"""对象存储。

原始文件必须存档：换切片策略、换嵌入模型、解析逻辑修 bug 之后都要能拿原文件重跑，
没有存档就只能让用户重新上传一遍（设计文档 4.3）。

当前用本地文件系统实现。MinIO 客户端是同步的——没了之后文件系统直接 write/read，
省掉 asyncio.to_thread 的线程池开销，也省掉一个中间件。
"""

import os
import uuid
from pathlib import Path, PurePosixPath
from typing import Protocol

from app.config import settings


class StorageError(Exception):
    """对象存储失败。message 必须是中文人话，前端会原样展示。"""


class ObjectStore(Protocol):
    async def put(self, key: str, data: bytes, *, content_type: str | None = None) -> None: ...
    async def get(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...
    async def delete_prefix(self, prefix: str) -> None: ...


def build_object_key(kb_id: uuid.UUID, document_id: uuid.UUID, filename: str) -> str:
    """key 形如 `{kb_id}/{document_id}/{filename}`（设计文档 4.3）。

    文件名来自客户端，可以是 `../../etc/passwd` 这种东西。只取 basename
    并抹掉残留的分隔符，否则可以写到别人的前缀下。
    """
    safe = PurePosixPath(filename.replace("\\", "/")).name.replace("/", "_").strip()
    return f"{kb_id}/{document_id}/{safe or 'unnamed'}"


class FileSystemObjectStore:
    """把原 PDF 存进本地磁盘，键布局 `{kb_id}/{document_id}/{filename}`。

    比 MinIO 简单的部分是：没有 bucket 概念、没有网络调用、同步写盘即同步成功。
    复杂一点：Future，如果以后要分阶段上 S3 / 多实例 backend ——
    本地 Markdown 的路径就是重新迁移的麻烦，但单 dev / 单机生产足够用。
    """

    def __init__(self, *, root: str) -> None:
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        # 防 path traversal：拒绝 ../ 跳出 root 的 key
        resolved = (self._root / key).resolve()
        root_resolved = self._root.resolve()
        if not str(resolved).startswith(str(root_resolved) + os.sep) and resolved != root_resolved:
            raise StorageError(f"非法 key：{key}")
        return resolved

    async def put(self, key: str, data: bytes, *, content_type: str | None = None) -> None:
        path = self._resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    async def get(self, key: str) -> bytes:
        path = self._resolve(key)
        try:
            return path.read_bytes()
        except FileNotFoundError as exc:
            raise StorageError(f"文件不存在：{key}") from exc

    async def delete(self, key: str) -> None:
        path = self._resolve(key)
        try:
            path.unlink()
        except FileNotFoundError:
            # 与 MinIO 行为一致：删除不存在的内容静默成功
            pass

    async def delete_prefix(self, prefix: str) -> None:
        # 空 prefix 会递归删整个 root——直接拒绝。这是 Protocol 公共方法，
        # 任何调用方都能触发，地雷级别
        if not prefix:
            raise StorageError("prefix 不能为空")
        # 前缀匹配：删除 root 下所有以 prefix 开头的条目
        # 路径需要是安全的：prefix 不能含 ..
        if ".." in prefix.split("/"):
            raise StorageError(f"非法 prefix：{prefix}")
        root_resolved = self._root.resolve()
        target = (root_resolved / prefix).resolve()
        # 必须仍在 root 下面
        if not str(target).startswith(str(root_resolved) + os.sep):
            return  # prefix 在 root 之外，无操作
        if target.is_dir():
            for child in target.rglob("*"):
                if child.is_file():
                    child.unlink()
            # 删完文件后删空目录（包括 target 自己）
            for child in sorted(target.rglob("*"), reverse=True):
                if child.is_dir():
                    try:
                        child.rmdir()
                    except OSError:
                        pass
            try:
                target.rmdir()
            except OSError:
                pass
        elif target.is_file():
            target.unlink()


def build_object_store() -> FileSystemObjectStore:
    return FileSystemObjectStore(root=settings.storage_root)

