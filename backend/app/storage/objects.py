"""MinIO 对象存储。

原始文件必须存档：换切片策略、换嵌入模型、解析逻辑修 bug 之后都要能拿原文件重跑，
没有存档就只能让用户重新上传一遍（设计文档 4.3）。

minio 的 Python SDK 是同步的，全部调用经 asyncio.to_thread 扔进线程池——
直接调会把 worker 的事件循环卡住，摄取期间 API 一起变慢。
"""

import asyncio
import uuid
from pathlib import PurePosixPath
from typing import Protocol

from minio import Minio
from minio.error import S3Error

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


class MinioObjectStore:
    def __init__(
        self,
        *,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        secure: bool = False,
    ) -> None:
        if not bucket.strip():
            raise ValueError("bucket 不能为空")
        self._client = Minio(
            endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
        )
        self._bucket = bucket

    async def ensure_bucket(self) -> None:
        """启动时调一次。bucket 不存在就建，已存在则不动。"""

        def _ensure() -> None:
            if not self._client.bucket_exists(self._bucket):
                self._client.make_bucket(self._bucket)

        try:
            await asyncio.to_thread(_ensure)
        except S3Error as exc:
            raise StorageError(f"对象存储不可用：{exc}") from exc

    async def put(self, key: str, data: bytes, *, content_type: str | None = None) -> None:
        import io

        def _put() -> None:
            self._client.put_object(
                self._bucket,
                key,
                io.BytesIO(data),
                length=len(data),
                content_type=content_type or "application/octet-stream",
            )

        try:
            await asyncio.to_thread(_put)
        except S3Error as exc:
            raise StorageError(f"保存原始文件失败：{exc}") from exc

    async def get(self, key: str) -> bytes:
        def _get() -> bytes:
            response = self._client.get_object(self._bucket, key)
            try:
                return response.read()
            finally:
                response.close()
                response.release_conn()

        try:
            return await asyncio.to_thread(_get)
        except S3Error as exc:
            raise StorageError(f"读取原始文件失败：{exc}") from exc

    async def delete(self, key: str) -> None:
        def _delete() -> None:
            self._client.remove_object(self._bucket, key)

        try:
            await asyncio.to_thread(_delete)
        except S3Error as exc:
            raise StorageError(f"删除原始文件失败：{exc}") from exc

    async def delete_prefix(self, prefix: str) -> None:
        """删除某个前缀下的全部对象。删知识库时用，前缀是 `{kb_id}/`。"""

        def _delete_prefix() -> None:
            for obj in self._client.list_objects(self._bucket, prefix=prefix, recursive=True):
                self._client.remove_object(self._bucket, obj.object_name)

        try:
            await asyncio.to_thread(_delete_prefix)
        except S3Error as exc:
            raise StorageError(f"删除原始文件失败：{exc}") from exc


def build_object_store() -> MinioObjectStore:
    return MinioObjectStore(
        endpoint=settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        bucket=settings.minio_document_bucket,
        secure=settings.minio_secure,
    )
