"""配置项的健全性检查。

只断言「不变量」，不断言具体数值——.env 会覆盖默认值，
写死数值的断言在本机能过、在别人机器上会莫名其妙地红。
"""

from app.config import settings


def test_embedding_batch_size_is_positive():
    # 厂商硬上限，配成 0 或负数会让嵌入循环直接跳过所有文本、静默产出空文档
    assert settings.embedding_batch_size > 0


def test_chunk_overlap_smaller_than_chunk_size():
    # RecursiveCharacterTextSplitter 在 overlap >= chunk_size 时会报错，
    # 而且是在 worker 里报，用户只看到「处理失败」
    assert settings.chunk_overlap < settings.chunk_size


def test_allowed_extensions_is_a_normalized_set():
    allowed = settings.allowed_extension_set
    assert ".pdf" in allowed
    assert ".docx" in allowed
    # 全部小写且带点，否则大写扩展名（REPORT.PDF）会被误拒
    assert all(ext.startswith(".") and ext == ext.lower() for ext in allowed)


def test_stale_task_minutes_allows_progress():
    # 比一次正常摄取还短的超时会反复重投正在跑的文档
    assert settings.stale_task_minutes >= 5


def test_minio_bucket_is_not_empty():
    assert settings.minio_document_bucket.strip() != ""
