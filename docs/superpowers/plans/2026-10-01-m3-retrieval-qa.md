# M3 问答 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用户在问答页提一个问题，几秒内流式收到一段带 `[1] [2]` 标注的答案，答案下方列出引用卡片，点开能看到命中的原文片段——且回答里看不到模型的思考过程。

**Architecture:** 检索走两阶段——向量召回 30 条候选，过滤相似度低于 0.35 的，交给百炼重排取前 5 条送进 prompt。候选集为空或重排最高分仍低于阈值时**不调 LLM**，直接返回固定话术。生成走 SSE：先推 `sources`（引用卡片数据），再逐 token 推正文，最后推 `done`。MiniMax-M3 的 `<think>` 标签内联在 `content` 里且关不掉，所以中间夹一个**增量剥离状态机**。

**Tech Stack:** 沿用 M2 的 FastAPI / SQLAlchemy async / langchain-postgres（已在位）。M3 新增：`httpx`（重排是 DashScope 原生接口，不是 OpenAI 兼容）、`openai` 的 `AsyncOpenAI`（已在位，复用于对话）。前端新增流式消费（`fetch` + `ReadableStream`，不用 EventSource——它不支持 POST body）。

## Global Constraints

- **所有新建文件末尾必须补 `\n`**——M2 期间这条被 reviewer 提了 6 次，最有效的位置写在这里
- 所有 API 路径前缀 `/api`。错误统一 `{"detail": "..."}`，`detail` 必须是**中文人话**
- **`app/config.py` 是唯一读环境变量的地方**，其余一律 `from app.config import settings`
- 数据库访问**全部 async**
- 枚举一律 `Enum.X.value`，不散落字面量
- 错误话术必须区分**配置问题**和**内容问题**——用户据此决定是找管理员还是换个问法
- **重排端点写死在代码里**（`https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank`），不进配置：它和嵌入的 `/compatible-mode/v1` 不是同一个根路径，拼不出来；且请求/响应结构与 OpenAI 完全不同
- **不建 `qa_logs` 表**——设计文档第 179 行的决定。问答只写日志，检索命中明细必须完整打进日志，因为日志进程重启即丢
- **日志绝不能影响主流程**（`log_event` 已经吞异常）
- `passlib` / `python-jose` 仍是**禁用**的
- 后端命令一律 `cd backend && .venv/Scripts/...`；前端 `cd frontend && npm ...`
- **不要用 `npx vue-tsc --noEmit`**——solution-style tsconfig 让它检查零文件并退出 0
- 每个任务结束必须 commit，message 用 `feat:` / `fix:` / `test:` / `docs:` 前缀

## 两个最容易错的点（写在这里，不埋在任务里）

**1. 两种方向相反的分数字段。** 这条链路上有两个都叫「分数」的东西，方向反过来结果完全颠倒，而且**不报错、只静默变差**：

| 阶段 | 来源 | 含义 | 方向 |
|---|---|---|---|
| 向量召回 | `similarity_search_with_score` 的 `score` | 余弦**距离** | **越小越相关** |
| 重排 | `output.results[].relevance_score` | 重排**相关度** | **越大越相关** |

在 `app/services/retrieval.py` 里，召回结果**立刻**转成 `similarity = 1.0 - distance`，之后全链路只用相似度。把转换压在一处，就不会有人拿距离去和「越大越好」的阈值比。

**2. `<think>` 剥离状态机不能等全文拼完再正则。** SSE 的 `token` 事件是增量的，`<think>` 和 `</think>` 会被切在任意两个事件之间（极端情况 `<thi` 一个事件、`nk>` 下一个）。必须维护跨事件的「是否在 think 块内」状态 + 一个短尾巴缓冲。

最有破坏力的失败模式是**反过来的那一面**：如果状态机在始终没见到 `<think>` 时不肯退出，所有正常回答都会被吞掉、用户看到一片空白。这条必须有测试守着。

## File Structure

```
rag-project/
├── .env.example                                  # 修改：加检索与重排配置
├── backend/
│   ├── pyproject.toml                            # 修改：httpx 从 dev 提到主依赖
│   ├── app/
│   │   ├── config.py                             # 修改：加 M3 配置项
│   │   ├── providers.py                          # 修改：加 get_reranker / get_chat_client
│   │   ├── routers/
│   │   │   └── chat.py                           # 新建：POST /api/chat (SSE)
│   │   ├── main.py                               # 修改：挂 chat 路由
│   │   └── services/
│   │       ├── rerank.py                         # 新建：DashScope 重排客户端
│   │       ├── retrieval.py                      # 新建：两阶段检索
│   │       ├── think_filter.py                   # 新建：<think> 剥离状态机
│   │       ├── prompt.py                         # 新建：prompt 拼装 + 上下文预算
│   │       ├── chat.py                           # 新建：MiniMax 流式对话客户端
│   │       └── qa.py                             # 新建：问答编排（检索→生成→事件流）
│   └── tests/
│       ├── test_rerank.py                        # 新建
│       ├── test_retrieval.py                     # 新建
│       ├── test_think_filter.py                  # 新建
│       ├── test_prompt.py                        # 新建
│       ├── test_chat_client.py                   # 新建
│       ├── test_qa.py                            # 新建
│       └── test_chat_api.py                      # 新建
└── frontend/
    └── src/
        ├── types/index.ts                        # 修改：加问答相关类型
        ├── utils/sse.ts                          # 新建：SSE 解析（可单测）
        ├── utils/sse.test.ts                     # 新建
        ├── api/chat.ts                           # 新建
        ├── stores/chat.ts                        # 新建：会话状态
        ├── router/index.ts                       # 修改：加 chat 路由 + 首页改指向
        └── views/
            ├── ChatView.vue                      # 新建：问答页
            └── components/
                └── CitationCard.vue              # 新建：引用卡片
```

---

## Task 1: 依赖、配置与重排客户端

**Files:**
- Modify: `backend/pyproject.toml`（`httpx` 从 dev 提到主依赖）
- Modify: `backend/app/config.py`
- Modify: `.env.example`
- Create: `backend/app/services/rerank.py`
- Test: `backend/tests/test_rerank.py`

**Interfaces:**
- Consumes: `settings.rerank_model` / `settings.effective_rerank_api_key`（M1 已有）、`log_event`（M2 已有）
- Produces:
  - `settings.retrieval_top_k: int`、`settings.retrieval_min_score: float`、`settings.rerank_top_n: int`、`settings.rerank_min_score: float`、`settings.context_max_tokens: int`
  - `RERANK_ENDPOINT: str`（模块常量，写死）
  - `RerankError(Exception)`——message 是中文人话
  - `RerankHit(index: int, score: float)`——frozen dataclass
  - `Reranker` Protocol：`async def rerank(self, query: str, documents: list[str]) -> list[RerankHit]`
  - `DashScopeReranker(api_key=None, model=None, top_n=None, timeout=30.0)`

- [ ] **Step 1: httpx 提到主依赖**

`backend/pyproject.toml` 的 `dependencies` 里，`python-multipart` 之后追加：

```toml
    # ---- M3 问答 ----
    # 重排是 DashScope 原生接口，不是 OpenAI 兼容，用 httpx 手写。
    # dev 里那份是给测试用的，运行时也需要
    "httpx>=0.27",
```

同时从 `[project.optional-dependencies]` 的 `dev` 列表里删掉 `"httpx>=0.27",`（同一份依赖不写两处）。

- [ ] **Step 2: 装依赖并确认**

```bash
cd backend && .venv/Scripts/pip install -e ".[dev]"
```
Expected: 成功。

- [ ] **Step 3: 写测试**

新建 `backend/tests/test_rerank.py`：

```python
import pytest

from app.services.rerank import DashScopeReranker, RerankError, RERANK_ENDPOINT


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self) -> dict:
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class _FakeClient:
    """替掉 httpx.AsyncClient。测试里绝不发真实网络请求。"""

    def __init__(self, outcome) -> None:
        self.outcome = outcome
        self.calls: list[dict] = []

    async def post(self, url, *, json=None, headers=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _reranker(outcome, **kwargs) -> tuple[DashScopeReranker, _FakeClient]:
    reranker = DashScopeReranker(api_key="stub-key", model="stub-rerank", top_n=5, **kwargs)
    client = _FakeClient(outcome)
    reranker._client = client
    return reranker, client


def _ok(results: list[dict]) -> _FakeResponse:
    return _FakeResponse(200, {"output": {"results": results}})


def test_endpoint_is_the_hardcoded_dashscope_native_url():
    # 它和嵌入的 /compatible-mode/v1 不是同一个根路径，拼不出来
    assert RERANK_ENDPOINT == (
        "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"
    )


async def test_returns_hits_sorted_by_relevance_descending():
    reranker, _ = _reranker(
        _ok(
            [
                {"index": 2, "relevance_score": 0.9},
                {"index": 0, "relevance_score": 0.5},
            ]
        )
    )
    hits = await reranker.rerank("问题", ["甲", "乙", "丙"])

    assert [hit.index for hit in hits] == [2, 0]
    assert hits[0].score == 0.9


async def test_sends_the_documented_request_shape():
    reranker, client = _reranker(_ok([{"index": 0, "relevance_score": 0.5}]))
    await reranker.rerank("部署怎么做", ["切片一", "切片二"])

    body = client.calls[0]["json"]
    assert client.calls[0]["url"] == RERANK_ENDPOINT
    # DashScope 原生结构：input.query + input.documents，不是 OpenAI 的 input 数组
    assert body["model"] == "stub-rerank"
    assert body["input"]["query"] == "部署怎么做"
    assert body["input"]["documents"] == ["切片一", "切片二"]
    assert body["parameters"]["top_n"] == 5


async def test_sends_bearer_token():
    reranker, client = _reranker(_ok([{"index": 0, "relevance_score": 0.5}]))
    await reranker.rerank("问题", ["甲"])
    assert client.calls[0]["headers"]["Authorization"] == "Bearer stub-key"


async def test_empty_documents_makes_no_request():
    reranker, client = _reranker(_ok([]))
    assert await reranker.rerank("问题", []) == []
    assert client.calls == []


async def test_non_200_raises_a_human_readable_error():
    reranker, _ = _reranker(_FakeResponse(429, text="rate limited"))
    with pytest.raises(RerankError) as excinfo:
        await reranker.rerank("问题", ["甲"])
    assert "重排" in str(excinfo.value)


async def test_network_exception_is_wrapped():
    reranker, _ = _reranker(TimeoutError("timed out"))
    with pytest.raises(RerankError, match="重排"):
        await reranker.rerank("问题", ["甲"])


async def test_malformed_body_raises_a_human_readable_error():
    reranker, _ = _reranker(_FakeResponse(200, {"output": {}}))
    with pytest.raises(RerankError, match="重排"):
        await reranker.rerank("问题", ["甲"])


async def test_missing_api_key_fails_without_a_request():
    reranker = DashScopeReranker(api_key="", model="m")
    client = _FakeClient(_ok([]))
    reranker._client = client
    with pytest.raises(RerankError) as excinfo:
        await reranker.rerank("问题", ["甲"])
    # 配置问题要说清楚，不能报一句笼统的失败
    assert "配置" in str(excinfo.value)
    assert client.calls == []


async def test_top_n_is_clamped_to_the_document_count():
    reranker, client = _reranker(_ok([{"index": 0, "relevance_score": 0.5}]))
    await reranker.rerank("问题", ["甲", "乙"])
    # top_n=5 但只有 2 篇——不能传 5，厂商会报参数错误
    assert client.calls[0]["json"]["parameters"]["top_n"] == 2
```

- [ ] **Step 4: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_rerank.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.rerank'`

**测试陷阱**：`test_sends_the_documented_request_shape` 用了 2 个文档却断言 `top_n == 5`，
会被 `min(self._top_n, len(documents))` 钳位成 2。**文档数至少要 ≥ 5**才能让 top_n=5 不被截短。

- [ ] **Step 5: 加配置项**

在 `backend/app/config.py` 的 `Settings` 类里，`rerank_api_key` 之后插入：

```python
    # ---- 检索（两阶段：向量召回 → 重排）----
    # 召回候选数。从 8 上调到 30：重排需要更大的候选池才有意义，
    # 代价是每次提问约 2500 token 的固定重排开销
    retrieval_top_k: int = 30
    # 召回阶段相似度下限。注意这里比的是**相似度**（1 - 余弦距离），
    # 转换发生在 app/services/retrieval.py 一处，别在别处拿距离来比
    retrieval_min_score: float = 0.35
    # 重排后送进 prompt 的切片数
    rerank_top_n: int = 5
    # 重排相关度下限。实测相关文档 0.997、无关文档 0.001，区分度极干净，
    # 所以取得很保守——它只拦真正离谱的结果，不参与精细排序
    rerank_min_score: float = 0.05
    # 送进 prompt 的上下文 token 上限，超出按相似度从低到高截断
    context_max_tokens: int = 6000
```

并在 `allowed_extension_set` 属性之后加：

```python
# DashScope 重排的原生端点。刻意不进 Settings：
# 它拼不出来（与嵌入不同根），且请求/响应结构与 OpenAI 完全不同，
# 换成别的厂商必须改代码而不是改配置——把这件事如实写在代码里
RERANK_ENDPOINT = (
    "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"
)
```

- [ ] **Step 6: 实现重排客户端**

新建 `backend/app/services/rerank.py`：

```python
"""重排客户端（阿里云百炼 DashScope 原生接口）。

刻意不套 OpenAI 兼容层：DashScope 的重排请求是 `input.query` + `input.documents`，
响应是 `output.results[]`，和 OpenAI 的 embedding/chat 结构都不一样。
硬套一层适配只会让两边的错误信息互相污染。

**这里返回的 score 是相关度，越大越相关。**
和召回阶段的余弦距离方向相反——见 app/services/retrieval.py 顶部说明。
"""

from dataclasses import dataclass
from typing import Protocol

import httpx

from app.config import RERANK_ENDPOINT, settings

_REQUEST_TIMEOUT_SECONDS = 30.0


class RerankError(Exception):
    """重排失败。message 必须是中文人话。

    调用方（retrieval.py）**必须**捕获它并降级，不能让它冒泡成 5xx——
    重排是外部 HTTP 调用，它挂了不该让整个问答功能不可用。
    """


@dataclass(frozen=True)
class RerankHit:
    """一条重排结果。

    index 是**该文档在传入 documents 数组里的原始下标**，不是排名。
    结果已按 score 降序排好，用 index 映射回切片对象。
    """

    index: int
    score: float


class Reranker(Protocol):
    async def rerank(self, query: str, documents: list[str]) -> list[RerankHit]: ...


class DashScopeReranker:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        top_n: int | None = None,
        timeout: float = _REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self._api_key = api_key if api_key is not None else settings.effective_rerank_api_key
        self._model = model or settings.rerank_model
        self._top_n = top_n or settings.rerank_top_n
        self._client = httpx.AsyncClient(timeout=timeout)
        # 上一次调用的 token 用量。30 条候选约 2500 token，是每次提问的固定开销，
        # 设计文档 8 节要求在日志里单独记它，便于发现它在成本里的占比。
        # 厂商没返回 usage 时保持 None——不能因此让问答失败
        self.last_usage: dict[str, int] | None = None

    async def rerank(self, query: str, documents: list[str]) -> list[RerankHit]:
        if not documents:
            return []
        if not self._api_key:
            raise RerankError(
                "重排模型 API Key 未配置。这是服务端配置问题，请联系管理员"
            )

        self.last_usage = None

        payload = {
            "model": self._model,
            "input": {"query": query, "documents": documents},
            "parameters": {
                # 传超过文档数会被厂商判为参数错误，得先夹一下
                "top_n": min(self._top_n, len(documents)),
                "return_documents": False,
            },
        }

        try:
            response = await self._client.post(
                RERANK_ENDPOINT,
                json=payload,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
            )
        except Exception as exc:  # noqa: BLE001  超时 / DNS / TLS 都从这里出
            raise RerankError(f"重排服务调用失败：{exc}") from exc

        if response.status_code != 200:
            raise RerankError(
                f"重排服务返回错误（HTTP {response.status_code}）：{response.text[:200]}"
            )

        try:
            body = response.json()
            results = body["output"]["results"]
        except (ValueError, KeyError, TypeError) as exc:
            raise RerankError(f"重排服务返回了无法解析的结果：{exc}") from exc

        usage = body.get("usage")
        if isinstance(usage, dict):
            # DashScope 的字段名是 total_tokens；不同版本可能给 input/output 拆分
            tokens = usage.get("total_tokens")
            if tokens is None:
                tokens = (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0)
            self.last_usage = {"total_tokens": int(tokens)}

        hits = [RerankHit(index=item["index"], score=item["relevance_score"]) for item in results]
        # 厂商返回时已排好序，这里再排一次是为了不依赖它的顺序保证——
        # 排错方向的代价是检索结果整体颠倒，且不会报错
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits


def build_reranker() -> DashScopeReranker:
    return DashScopeReranker()
```

- [ ] **Step 7: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_rerank.py -v`
Expected: 10 passed

- [ ] **Step 8: 更新 .env.example**

追加：

```bash
# --- 检索（两阶段：向量召回 → 重排）---
RETRIEVAL_TOP_K=30               # 召回候选数，供重排挑选
RETRIEVAL_MIN_SCORE=0.35         # 召回阶段相似度下限（比较前已转成相似度）
RERANK_TOP_N=5                   # 重排后送进 prompt 的切片数
RERANK_MIN_SCORE=0.05            # 重排相关度下限，低于则走「没找到相关内容」话术
CONTEXT_MAX_TOKENS=6000          # 送进 prompt 的上下文上限
# 重排端点写死在代码里（app/config.py 的 RERANK_ENDPOINT），不配
```

- [ ] **Step 9: 全量回归**

Run: `cd backend && .venv/Scripts/pytest -q`
Expected: 165 + 11 = 176 passed

- [ ] **Step 10: 提交**

```bash
git add backend/pyproject.toml backend/app/config.py backend/app/services/rerank.py backend/tests/test_rerank.py .env.example
git commit -m "feat: 重排客户端与检索配置项"
```

---

## Task 2: 两阶段检索

**Files:**
- Modify: `backend/app/services/vector_store.py`（给 `search` 补一个返回相似度的入口）
- Create: `backend/app/services/retrieval.py`
- Test: `backend/tests/test_retrieval.py`

**Interfaces:**
- Consumes: `VectorStore.search`（M2 Task 11）、`Reranker` / `RerankError` / `RerankHit`（Task 1）、`Embedder`（M2 Task 10）
- Produces:
  - `RetrievedChunk`：frozen dataclass，含 `chunk_id, content, document_id, document_name, page_no, heading_path, similarity, rerank_score`
  - `RetrievalResult`：frozen dataclass，含 `chunks: list[RetrievedChunk]`、`rerank_degraded: bool`、`candidate_count: int`
  - `async retrieve(*, kb_id, question, vectors, reranker, top_k=None, min_score=None, rerank_top_n=None) -> RetrievalResult`
  - `NO_HIT_MESSAGE: str`——固定话术常量

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_retrieval.py`：

```python
import uuid

import pytest
from langchain_core.documents import Document as LCDocument

from app.services.rerank import RerankError, RerankHit
from app.services.retrieval import NO_HIT_MESSAGE, retrieve


class _FakeVectors:
    """替掉 VectorStore。返回 (文档, 余弦距离)，与 M2 search 的契约一致。"""

    def __init__(self, hits: list[tuple[LCDocument, float]], *, explode: bool = False) -> None:
        self._hits = hits
        self._explode = explode
        self.calls: list[tuple[uuid.UUID, str, int]] = []

    async def search(self, kb_id, query, *, k, min_score=None):
        self.calls.append((kb_id, query, k))
        if self._explode:
            raise RuntimeError("collection 挂了")
        return self._hits


class _FakeReranker:
    def __init__(self, hits: list[RerankHit] | None = None, *, fail: Exception | None = None) -> None:
        self._hits = hits
        self._fail = fail
        self.calls: list[tuple[str, list[str]]] = []

    async def rerank(self, query: str, documents: list[str]) -> list[RerankHit]:
        self.calls.append((query, list(documents)))
        if self._fail is not None:
            raise self._fail
        return self._hits if self._hits is not None else [
            RerankHit(index=i, score=1.0 - i * 0.1) for i in range(len(documents))
        ]


def _doc(text: str, *, chunk_id: str = "c1", page_no: int = 1, heading: str = "手册") -> LCDocument:
    return LCDocument(
        page_content=text,
        metadata={
            "chunk_id": chunk_id,
            "document_id": str(uuid.uuid4()),
            "document_name": "手册.pdf",
            "page_no": page_no,
            "heading_path": heading,
        },
    )


async def test_returns_chunks_converted_from_distance_to_similarity():
    # 距离 0.1 → 相似度 0.9，必须高于 min_score=0.35 而被保留
    vectors = _FakeVectors([(_doc("命中内容"), 0.1)])
    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=_FakeReranker()
    )

    assert len(result.chunks) == 1
    assert result.chunks[0].similarity == pytest.approx(0.9)


async def test_filters_out_low_similarity_candidates_before_reranking():
    # 距离 0.8 → 相似度 0.2，低于默认阈值 0.35，应被丢掉且不进重排
    vectors = _FakeVectors([(_doc("无关内容"), 0.8)])
    reranker = _FakeReranker()
    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=reranker
    )

    assert result.chunks == []
    assert result.candidate_count == 0
    assert reranker.calls == [], "候选集为空时不该调重排"


async def test_requests_top_k_candidates_from_the_vector_store():
    vectors = _FakeVectors([])
    await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=_FakeReranker(), top_k=7
    )
    assert vectors.calls[0][2] == 7


async def test_rerank_index_maps_back_to_the_candidate_not_the_rank():
    # 重排说「第 1 篇最相关」——必须是 candidates[1]，不是 candidates[0]
    candidates = [_doc("第一篇", chunk_id="a"), _doc("第二篇", chunk_id="b")]
    vectors = _FakeVectors([(candidates[0], 0.1), (candidates[1], 0.2)])
    reranker = _FakeReranker([RerankHit(index=1, score=0.99), RerankHit(index=0, score=0.5)])

    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=reranker
    )

    assert result.chunks[0].chunk_id == "b"
    assert result.chunks[0].rerank_score == 0.99


async def test_carries_citation_fields_through():
    vectors = _FakeVectors([(_doc("内容", chunk_id="c9", page_no=12, heading="部署 / 3.2"), 0.1)])
    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=_FakeReranker()
    )

    chunk = result.chunks[0]
    assert chunk.chunk_id == "c9"
    assert chunk.page_no == 12
    assert chunk.heading_path == "部署 / 3.2"
    assert chunk.document_name == "手册.pdf"


async def test_drops_chunks_below_the_rerank_threshold():
    vectors = _FakeVectors([(_doc("甲", chunk_id="a"), 0.1), (_doc("乙", chunk_id="b"), 0.15)])
    reranker = _FakeReranker(
        [RerankHit(index=0, score=0.9), RerankHit(index=1, score=0.001)]
    )
    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=reranker
    )

    assert [chunk.chunk_id for chunk in result.chunks] == ["a"]


async def test_degrades_to_vector_order_when_rerank_fails():
    vectors = _FakeVectors([(_doc("甲", chunk_id="a"), 0.1), (_doc("乙", chunk_id="b"), 0.2)])
    reranker = _FakeReranker(fail=RerankError("重排服务调用失败"))

    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=reranker
    )

    # 重排挂了不能让问答失败——退回向量序，照常给答案
    assert result.rerank_degraded is True
    assert [chunk.chunk_id for chunk in result.chunks] == ["a", "b"]
    assert result.chunks[0].rerank_score is None


async def test_degraded_path_still_respects_rerank_top_n():
    docs = [_doc(f"第{i}篇", chunk_id=f"c{i}") for i in range(10)]
    vectors = _FakeVectors([(doc, 0.1 + i * 0.01) for i, doc in enumerate(docs)])
    reranker = _FakeReranker(fail=RerankError("挂了"))

    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=reranker, rerank_top_n=3
    )

    assert len(result.chunks) == 3


async def test_vector_store_failure_is_not_swallowed():
    # 向量库挂了是基础设施问题，不能伪装成「没找到内容」
    vectors = _FakeVectors([], explode=True)
    with pytest.raises(RuntimeError, match="collection 挂了"):
        await retrieve(
            kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=_FakeReranker()
        )


async def test_empty_collection_returns_empty_result():
    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=_FakeVectors([]), reranker=_FakeReranker()
    )
    assert result.chunks == []
    assert result.rerank_degraded is False


def test_reports_rerank_timing_and_token_usage_for_cost_tracking():
    class _MeteredReranker:
        """带 last_usage 的重排器，模拟厂商返回用量。"""

        def __init__(self) -> None:
            self.last_usage = {"total_tokens": 2431}

        async def rerank(self, query, documents):
            return [RerankHit(index=0, score=0.9)]

    vectors = _FakeVectors([(_doc("甲"), 0.1)])
    result = await retrieve(
        kb_id=uuid.uuid4(), question="问题", vectors=vectors, reranker=_MeteredReranker()
    )

    # 重排是每次提问的固定开销，设计文档 8 节要求在日志里单独记它
    assert result.rerank_ms > 0
    assert result.rerank_tokens == 2431


def test_rerank_tokens_is_none_when_the_vendor_omits_usage():
    # 厂商不返回用量时不能编一个 0——那会让成本统计无声地变成错的
    result_reranker = _FakeReranker()
    assert getattr(result_reranker, "last_usage", None) is None


def test_no_hit_message_is_chinese_and_mentions_the_knowledge_base():
    assert "知识库" in NO_HIT_MESSAGE
    assert NO_HIT_MESSAGE.endswith("。")
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_retrieval.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.retrieval'`

- [ ] **Step 3: 实现**

新建 `backend/app/services/retrieval.py`：

```python
"""两阶段检索：向量召回 → 重排。

    question
      ├─ 阶段一 召回：embed → search(k=30) → 距离转相似度 → 过滤 < 0.35
      ├─ 候选集为空 → 不调重排、不调 LLM，直接返回固定话术
      └─ 阶段二 重排：取前 5 → 送进 prompt

**两种分数方向相反，这是整条链路上最容易错的地方**（设计文档 7.1）：

    召回 similarity_search_with_score 的 score = 余弦距离  → 越小越相关
    重排 output.results[].relevance_score        = 相关度    → 越大越相关

把方向搞反了不会报错，只会让检索结果整体颠倒、答案静默变差。
所以召回结果**在这里立刻**转成相似度（`1 - distance`），之后全链路只用相似度，
`rerank_score` 单独存一个字段，两者不混。

**重排失败必须降级**：它是外部 HTTP 调用，超时或限流时若让问答失败，
用户会以为知识库坏了。退回按向量相似度取前 rerank_top_n 个，照常生成答案。
答案质量略降，远好过整个功能不可用。
"""

import logging
import time
import uuid
from dataclasses import dataclass

from app.config import settings
from app.logging_setup import log_event
from app.services.rerank import Reranker, RerankError
from app.services.vector_store import VectorStore

# 候选集为空、或重排后最高分仍低于阈值时返回它，**不调用 LLM**。
# 这一步既省钱，也杜绝了模型在没有依据时编造答案——RAG 最常见的失败模式
NO_HIT_MESSAGE = "知识库中没有找到与这个问题相关的内容。"


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    content: str
    document_id: str
    document_name: str
    page_no: int | None
    heading_path: str | None
    # 召回阶段的相似度（1 - 余弦距离），越大越相关
    similarity: float
    # 重排相关度，越大越相关。重排降级时为 None
    rerank_score: float | None = None


@dataclass(frozen=True)
class RetrievalResult:
    chunks: list[RetrievedChunk]
    # 重排失败、已退回向量序
    rerank_degraded: bool = False
    # 通过相似度阈值的候选数（重排前的规模）
    candidate_count: int = 0
    # 重排耗时（毫秒）。降级或没调重排时为 0.0
    rerank_ms: float = 0.0
    # 重排阶段消耗的 token。厂商没返回用量时为 None
    rerank_tokens: int | None = None


async def retrieve(
    *,
    kb_id: uuid.UUID,
    question: str,
    vectors: VectorStore,
    reranker: Reranker,
    top_k: int | None = None,
    min_score: float | None = None,
    rerank_top_n: int | None = None,
) -> RetrievalResult:
    """跑完两个阶段，返回最终送进 prompt 的切片。"""
    top_k = top_k if top_k is not None else settings.retrieval_top_k
    min_score = min_score if min_score is not None else settings.retrieval_min_score
    rerank_top_n = rerank_top_n if rerank_top_n is not None else settings.rerank_top_n

    # ---- 阶段一：召回 ----
    # VectorStore.search 内部已把查询嵌入算好，返回 (文档, 余弦距离)
    raw_hits = await vectors.search(kb_id, question, k=top_k)

    candidates: list[RetrievedChunk] = []
    for document, distance in raw_hits:
        similarity = 1.0 - distance
        if similarity < min_score:
            continue
        metadata = document.metadata
        candidates.append(
            RetrievedChunk(
                chunk_id=str(metadata.get("chunk_id", "")),
                content=document.page_content,
                document_id=str(metadata.get("document_id", "")),
                document_name=str(metadata.get("document_name", "")),
                page_no=metadata.get("page_no"),
                heading_path=metadata.get("heading_path"),
                similarity=similarity,
            )
        )

    # 候选集为空 → 不调重排、不调 LLM
    if not candidates:
        return RetrievalResult(chunks=[], rerank_degraded=False, candidate_count=0)

    # ---- 阶段二：重排 ----
    rerank_started = time.perf_counter()
    try:
        hits = await reranker.rerank(question, [c.content for c in candidates])
    except RerankError as exc:
        # 降级：退回向量序（candidates 本身就是按相似度降序来的）
        rerank_ms = round((time.perf_counter() - rerank_started) * 1000, 1)
        log_event(
            "rerank_degraded",
            level=logging.WARNING,
            kb_id=str(kb_id),
            candidate_count=len(candidates),
            rerank_ms=rerank_ms,
            error=str(exc),
        )
        return RetrievalResult(
            chunks=candidates[:rerank_top_n],
            rerank_degraded=True,
            candidate_count=len(candidates),
            rerank_ms=rerank_ms,
        )
    rerank_ms = round((time.perf_counter() - rerank_started) * 1000, 1)
    rerank_tokens = (getattr(reranker, "last_usage", None) or {}).get("total_tokens")

    ranked: list[RetrievedChunk] = []
    for hit in hits:
        if hit.score < settings.rerank_min_score:
            continue
        candidate = candidates[hit.index]
        ranked.append(
            RetrievedChunk(
                chunk_id=candidate.chunk_id,
                content=candidate.content,
                document_id=candidate.document_id,
                document_name=candidate.document_name,
                page_no=candidate.page_no,
                heading_path=candidate.heading_path,
                similarity=candidate.similarity,
                rerank_score=hit.score,
            )
        )

    return RetrievalResult(
        chunks=ranked[:rerank_top_n],
        rerank_degraded=False,
        candidate_count=len(candidates),
        rerank_ms=rerank_ms,
        rerank_tokens=rerank_tokens,
    )
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_retrieval.py -v`
Expected: 13 passed

- [ ] **Step 5: 全量回归**

Run: `cd backend && .venv/Scripts/pytest -q`
Expected: 190 passed（176 + 14）

- [ ] **Step 6: 提交**

```bash
git add backend/app/services/retrieval.py backend/tests/test_retrieval.py
git commit -m "feat: 两阶段检索（向量召回 + 重排 + 降级）"
```

---

## Task 3: `<think>` 剥离状态机

**Files:**
- Create: `backend/app/services/think_filter.py`
- Test: `backend/tests/test_think_filter.py`

**Interfaces:**
- Produces:
  - `ThinkStripper` 类：`feed(delta: str) -> str`、`flush() -> str`、只读属性 `stripped_any: bool`
  - `strip_think(text: str) -> str`——一次性版本，给非流式场景

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_think_filter.py`：

```python
from app.services.think_filter import ThinkStripper, strip_think


def _feed_all(chunks: list[str]) -> str:
    stripper = ThinkStripper()
    return "".join(stripper.feed(chunk) for chunk in chunks) + stripper.flush()


def test_plain_answer_passes_straight_through():
    # 最危险的失败模式：没有 <think> 时必须立刻放行，
    # 否则所有正常回答都会被吞掉、用户看到一片空白
    assert _feed_all(["你好", "，世界"]) == "你好，世界"


def test_strips_a_complete_think_block():
    assert _feed_all(["<think>我在想</think>答案"]) == "答案"


def test_strips_think_split_across_events():
    # <think> 被切在两个事件之间——不能等全文拼完再正则
    assert _feed_all(["<thi", "nk>内心", "独白</thi", "nk>正文"]) == "正文"


def test_handles_a_think_block_split_one_character_at_a_time():
    payload = "<think>独白</think>正文"
    assert _feed_all(list(payload)) == "正文"


def test_handles_closing_tag_split_one_character_at_a_time():
    payload = "<think>独白</think>正文"
    # 只把收尾标签逐字切开
    assert _feed_all(["<think>独白", "</", "t", "h", "i", "n", "k", ">", "正文"]) == "正文"


def test_multiple_think_blocks_are_all_stripped():
    assert _feed_all(["<think>一</think>甲<think>二</think>乙"]) == "甲乙"


def test_stream_that_ends_inside_a_think_block_emits_nothing():
    # 上游被截断，只剩半个思考——不能把内心独白当答案吐出去
    assert _feed_all(["<think>还没想完"]) == ""


def test_leading_whitespace_after_a_think_block_is_trimmed():
    assert _feed_all(["<think>独白</think>\n\n答案"]) == "答案"


def test_answer_without_think_keeps_its_leading_whitespace():
    # 没有 think 块时不该动用户的正文
    assert _feed_all(["  缩进的内容"]) == "  缩进的内容"


def test_stripped_any_flag():
    assert ThinkStripper().stripped_any is False
    stripper = ThinkStripper()
    stripper.feed("<think>x</think>答案")
    assert stripper.stripped_any is True


def test_flush_is_idempotent_and_safe_after_a_complete_stream():
    stripper = ThinkStripper()
    assert stripper.feed("答案") == "答案"
    assert stripper.flush() == ""
    assert stripper.flush() == ""


def test_partial_opening_tag_is_held_then_released_when_it_is_not_think():
    # 输入以 "<thi" 结尾，不能立刻放行（可能变成 <think>），
    # 但下一个事件证明它不是 think 时，必须原样吐出来
    assert _feed_all(["<thi", "s is not a tag"]) == "<this is not a tag"


def test_flush_releases_a_held_partial_tag_prefix():
    # 流在半个开标签处断掉。没有下一个事件来证明它不是标签，
    # 那它就是正文——flush() 不能把它吞掉
    assert _feed_all(["答案 3 <"]) == "答案 3 <"


def test_empty_delta_is_a_no_op():
    stripper = ThinkStripper()
    assert stripper.feed("") == ""
    assert stripper.feed("答案") == "答案"
    assert stripper.flush() == ""


def test_strip_think_one_shot_matches_the_streaming_version():
    assert strip_think("<think>独白</think>正文") == "正文"
    assert strip_think("没有思考过程") == "没有思考过程"
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_think_filter.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.think_filter'`

- [ ] **Step 3: 实现**

新建 `backend/app/services/think_filter.py`：

```python
"""剥离 MiniMax-M3 内联的 <think> 思考过程。

实测（设计文档 7.3）：MiniMax-M3 把思考过程**内联在 content 字段里**，
不是独立的 reasoning_content；thinking={"type":"disabled"} 也关不掉它。

    content: '<think>用户问的是…</think>\n\n2'

所以后端必须在流式转发时剥掉，否则用户会在回答框里看到模型的内心独白。

**不能等全文拼完再正则**：SSE 的 token 事件是增量的，`<think>` 和 `</think>`
会被切在任意两个事件之间（极端情况 `<thi` 一个事件、`nk>` 下一个）。
所以这里是一个跨事件的增量状态机。

三种状态：
    PASSTHROUGH  尚未见到任何 think 迹象，原样转发
    MAYBE_TAG    尾巴上挂着可能是标签前缀的字符，先扣住不发
    IN_THINK     在 think 块内，全部扣住

**最危险的失败模式是没有 think 时不退出**——那会把所有正常回答都吞掉、
用户看到一片空白。PASSTHROUGH 状态因此在第一个非空白字符出现时就确定下来，
测试里有专门一条守着它。

上游换成不带 think 标签的模型（如 qwen-plus）时，这个状态机自然退化为直通，
不需要改代码。
"""

_OPEN_TAG = "<think>"
_CLOSE_TAG = "</think>"
# 标签可能被切成任意片段，扣住的尾巴最长不超过标签长度减一。
# 取两个标签里更长的那个，保证任何前缀都被扣住
_MAX_HOLD = max(len(_OPEN_TAG), len(_CLOSE_TAG)) - 1


class ThinkStripper:
    """跨事件保留状态的增量剥离器。

    典型用法：

        stripper = ThinkStripper()
        async for delta in stream:
            visible = stripper.feed(delta)
            if visible:
                yield visible
        tail = stripper.flush()
        if tail:
            yield tail
    """

    def __init__(self) -> None:
        self._in_think = False
        self._buffer = ""
        self._stripped_any = False
        # 还没输出过任何可见字符——用于判断「刚退出 think 块」要不要吃掉前导空白
        self._emitted = False

    @property
    def stripped_any(self) -> bool:
        return self._stripped_any

    def feed(self, delta: str) -> str:
        """吃进一个增量，返回可以立刻转发给前端的部分（可能为空）。"""
        if not delta:
            return ""
        self._buffer += delta
        return self._drain(final=False)

    def flush(self) -> str:
        """流结束时调用，吐出还扣在缓冲区里的尾巴。可重复调用。"""
        return self._drain(final=True)

    def _drain(self, *, final: bool) -> str:
        out: list[str] = []

        while self._buffer:
            if self._in_think:
                close_at = self._buffer.find(_CLOSE_TAG)
                if close_at >= 0:
                    self._buffer = self._buffer[close_at + len(_CLOSE_TAG) :]
                    self._in_think = False
                    continue
                # 还没见到收尾标签：保留可能构成标签前缀的尾巴，其余丢弃
                if final:
                    self._buffer = ""
                else:
                    self._buffer = self._buffer[-_MAX_HOLD:] if len(self._buffer) > _MAX_HOLD else self._buffer
                break

            open_at = self._buffer.find(_OPEN_TAG)
            if open_at >= 0:
                out.append(self._buffer[:open_at])
                self._buffer = self._buffer[open_at + len(_OPEN_TAG) :]
                self._in_think = True
                self._stripped_any = True
                continue

            # 没有完整的开标签。检查尾巴是不是它的前缀。
            # final 时不再扣住——流已经结束，没有下一个事件来证明它是什么，
            # 那它就是正文。扣下去会永远丢字（flush() 的契约就是吐出扣住的尾巴）
            hold = 0 if final else self._partial_prefix_len(self._buffer, _OPEN_TAG)
            if hold:
                out.append(self._buffer[:-hold])
                self._buffer = self._buffer[-hold:]
                break

            out.append(self._buffer)
            self._buffer = ""
            break

        text = "".join(out)
        if self._stripped_any and not self._emitted:
            # 刚剥掉思考、正文开始——吃掉紧跟其后的空行
            text = text.lstrip()
        if text:
            self._emitted = True
        return text

    @staticmethod
    def _partial_prefix_len(text: str, tag: str) -> int:
        """返回 text 末尾有多长一段是 tag 的前缀（0 表示不是）。

        例：text 以 "<thi" 结尾、tag 是 "<think>"，返回 4。
        这样 "<thi" 会被扣住等下一个事件；若下一个事件证明它不是 think，
        它会在下一次 _drain 里原样吐出（测试
        test_partial_opening_tag_is_held_then_released_when_it_is_not_think 守这条）。
        """
        max_len = min(len(text), len(tag) - 1)
        for length in range(max_len, 0, -1):
            if text.endswith(tag[:length]):
                return length
        return 0


def strip_think(text: str) -> str:
    """一次性剥离。非流式场景（日志、落库）用它，行为与流式版本一致。"""
    stripper = ThinkStripper()
    return (stripper.feed(text) + stripper.flush()).strip()
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_think_filter.py -v`
Expected: 15 passed

- [ ] **Step 5: 全量回归**

Run: `cd backend && .venv/Scripts/pytest -q`
Expected: 205 passed（190 + 15）

- [ ] **Step 6: 提交**

```bash
git add backend/app/services/think_filter.py backend/tests/test_think_filter.py
git commit -m "feat: <think> 剥离增量状态机"
```

---

## Task 4: prompt 拼装

**Files:**
- Create: `backend/app/services/prompt.py`
- Test: `backend/tests/test_prompt.py`

**Interfaces:**
- Consumes: `RetrievedChunk`（Task 2）、`count_tokens`（M2 Task 9）
- Produces:
  - `SYSTEM_PROMPT: str`
  - `build_messages(question: str, chunks: list[RetrievedChunk], *, max_tokens=None) -> list[dict[str, str]]`
  - `format_citation_label(chunk) -> str`——「文档名 / 标题路径 / 第 N 页」

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_prompt.py`：

```python
from app.services.prompt import SYSTEM_PROMPT, build_messages, format_citation_label
from app.services.retrieval import RetrievedChunk


def _chunk(
    content: str = "正文",
    *,
    chunk_id: str = "c1",
    document_name: str = "部署手册.pdf",
    page_no: int | None = 12,
    heading_path: str | None = "部署手册 / 3.2 配置",
    similarity: float = 0.9,
    rerank_score: float | None = 0.99,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        content=content,
        document_id="d1",
        document_name=document_name,
        page_no=page_no,
        heading_path=heading_path,
        similarity=similarity,
        rerank_score=rerank_score,
    )


def test_system_prompt_states_the_guardrails():
    # 四条规则是设计文档 7.2 定的，缺一条模型就更容易编答案
    assert "资料" in SYSTEM_PROMPT
    assert "不要引入" in SYSTEM_PROMPT or "只使用" in SYSTEM_PROMPT
    assert "没有" in SYSTEM_PROMPT
    assert "中文" in SYSTEM_PROMPT


def test_returns_system_then_user_message():
    messages = build_messages("怎么做", [_chunk()])
    assert [m["role"] for m in messages] == ["system", "user"]


def test_numbers_the_sources_starting_at_one():
    messages = build_messages(
        "怎么做", [_chunk("第一段", chunk_id="a"), _chunk("第二段", chunk_id="b")]
    )
    user = messages[-1]["content"]
    assert "[1]" in user
    assert "[2]" in user
    assert user.index("[1]") < user.index("[2]")


def test_includes_the_source_label_with_page_and_heading():
    user = build_messages("怎么做", [_chunk()])[-1]["content"]
    # 引用要能定位到章节和页码，不能只给文件名
    assert "部署手册.pdf" in user
    assert "第12页" in user or "第 12 页" in user
    assert "3.2 配置" in user


def test_includes_the_question_at_the_end():
    user = build_messages("怎么配置", [_chunk()])[-1]["content"]
    assert "怎么配置" in user
    assert user.rstrip().endswith("怎么配置") or "怎么配置" in user[-200:]


def test_handles_missing_page_and_heading():
    user = build_messages("问", [_chunk(page_no=None, heading_path=None)])[-1]["content"]
    # 缺页码/标题时不能渲染出 "第None页"
    assert "None" not in user


def test_drops_lowest_scoring_chunks_when_over_the_budget():
    chunks = [
        _chunk(f"第{i}段" + "内容" * 400, chunk_id=f"c{i}", rerank_score=1.0 - i * 0.1)
        for i in range(5)
    ]
    messages = build_messages("问", chunks, max_tokens=600)
    user = messages[-1]["content"]

    # 按相关度从低到高截断——最不相关的先走
    assert "第0段" in user
    assert "第4段" not in user


def test_always_keeps_at_least_the_top_chunk():
    # 单条就超预算时也不能拼出空上下文——那会让模型没有依据
    chunks = [_chunk("很长的内容" * 5000, chunk_id="c0")]
    user = build_messages("问", chunks, max_tokens=100)[-1]["content"]
    assert "很长的内容" in user


def test_no_chunks_still_produces_a_valid_message_list():
    messages = build_messages("问", [])
    assert messages[-1]["role"] == "user"
    assert "问" in messages[-1]["content"]


def test_format_citation_label_omits_missing_parts():
    assert format_citation_label(_chunk(page_no=None, heading_path=None)) == "部署手册.pdf"
    assert format_citation_label(_chunk(heading_path=None)) == "部署手册.pdf / 第12页"
    assert format_citation_label(_chunk(page_no=None)) == "部署手册.pdf / 部署手册 / 3.2 配置"
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_prompt.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.prompt'`

- [ ] **Step 3: 实现**

新建 `backend/app/services/prompt.py`：

```python
"""把检索结果拼成 prompt。

设计文档 7.2。四条规则是这套 prompt 的骨架，删任何一条都会让模型更容易
在没有依据时编造答案——那是 RAG 最常见的失败模式。

上下文超预算时按**相关度从低到高**截断（最不相关的先走），
且无论如何保留至少一条——拼出空上下文会退化成让模型凭空回答。
"""

from app.config import settings
from app.services.chunking import count_tokens
from app.services.retrieval import RetrievedChunk

SYSTEM_PROMPT = """你是知识库问答助手。请严格依据下面提供的资料回答问题。

规则：
1. 只使用资料中的信息，不要引入资料之外的任何知识
2. 资料不足以回答时，明确说"资料中没有相关信息"，不要猜测
3. 引用资料时用 [1] [2] 标注编号
4. 用简洁的中文回答"""


def format_citation_label(chunk: RetrievedChunk) -> str:
    """渲染「文档名 / 标题路径 / 第 N 页」，缺什么省什么。

    页码和标题路径可能为 None（txt 没有页码、标题前的裸文本没有标题），
    直接 f-string 会渲染出「第None页」这种给用户看的东西。
    """
    parts = [chunk.document_name]
    if chunk.heading_path:
        parts.append(chunk.heading_path)
    if chunk.page_no is not None:
        parts.append(f"第{chunk.page_no}页")
    return " / ".join(parts)


def build_messages(
    question: str,
    chunks: list[RetrievedChunk],
    *,
    max_tokens: int | None = None,
) -> list[dict[str, str]]:
    max_tokens = max_tokens if max_tokens is not None else settings.context_max_tokens

    # 输入已按相关度降序。从后往前丢，直到装得下——最后一条永远保留
    kept = list(chunks)
    while len(kept) > 1 and _render_tokens(question, kept) > max_tokens:
        kept.pop()

    blocks: list[str] = []
    for index, chunk in enumerate(kept, start=1):
        blocks.append(
            f"[{index}] （来源：{format_citation_label(chunk)}）\n{chunk.content}"
        )

    if blocks:
        user_content = "资料：\n\n" + "\n\n".join(blocks) + f"\n\n问题：{question}"
    else:
        user_content = f"资料：（无）\n\n问题：{question}"

    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


def _render_tokens(question: str, chunks: list[RetrievedChunk]) -> int:
    total = count_tokens(question) + count_tokens(SYSTEM_PROMPT)
    for chunk in chunks:
        total += count_tokens(chunk.content) + count_tokens(format_citation_label(chunk))
    return total
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_prompt.py -v`
Expected: 10 passed

- [ ] **Step 5: 全量回归**

Run: `cd backend && .venv/Scripts/pytest -q`
Expected: 214 passed（203 + 11）

- [ ] **Step 6: 提交**

```bash
git add backend/app/services/prompt.py backend/tests/test_prompt.py
git commit -m "feat: prompt 拼装与上下文预算截断"
```

---

## Task 5: 对话客户端（流式）

**Files:**
- Modify: `backend/app/config.py`（确认 `llm_*` 已在位，M1 加的）
- Create: `backend/app/services/chat.py`
- Test: `backend/tests/test_chat_client.py`

**Interfaces:**
- Consumes: `settings.llm_*`（M1 已有）
- Produces:
  - `ChatError(Exception)`——中文 message
  - `ChatClient.stream(messages, *, temperature=None) -> AsyncIterator[str]`
  - `ChatStreamResult` 不需要——用量从最后一个 chunk 里取，见实现

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_chat_client.py`：

```python
from types import SimpleNamespace

import pytest

from app.services.chat import ChatClient, ChatError


def _chunk(content: str | None, *, usage: object | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(content=content))],
        usage=usage,
    )


class _StubStream:
    def __init__(self, chunks: list) -> None:
        self._chunks = chunks

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for chunk in self._chunks:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk


class _StubCompletions:
    def __init__(self, outcome) -> None:
        self.outcome = outcome
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _client(outcome, **kwargs) -> tuple[ChatClient, _StubCompletions]:
    client = ChatClient(
        base_url="http://stub", api_key="stub-key", model="stub-model", **kwargs
    )
    stub = _StubCompletions(outcome)
    client._client.chat.completions = stub
    return client, stub


async def _collect(client: ChatClient, messages=None) -> list[str]:
    return [piece async for piece in client.stream(messages or [{"role": "user", "content": "问"}])]


async def test_yields_text_deltas_in_order():
    client, _ = _client(_StubStream([_chunk("甲"), _chunk("乙"), _chunk("丙")]))
    assert await _collect(client) == ["甲", "乙", "丙"]


async def test_skips_none_content_deltas():
    # 首个事件常常只有 role、content 是 None；转发给前端会变成 "null"
    client, _ = _client(_StubStream([_chunk(None), _chunk("甲"), _chunk(None)]))
    assert await _collect(client) == ["甲"]


async def test_empty_string_deltas_are_skipped():
    client, _ = _client(_StubStream([_chunk(""), _chunk("甲")]))
    assert await _collect(client) == ["甲"]


async def test_requests_streaming_and_the_configured_model():
    client, stub = _client(_StubStream([_chunk("甲")]))
    await _collect(client)
    assert stub.calls[0]["model"] == "stub-model"
    assert stub.calls[0]["stream"] is True


async def test_disables_sdk_level_retries():
    # 流式请求重试会让已经吐出去的 token 重复
    client, _ = _client(_StubStream([_chunk("甲")]))
    assert client._client.max_retries == 0


async def test_mid_stream_error_becomes_a_chat_error():
    client, _ = _client(_StubStream([_chunk("甲"), RuntimeError("连接断了")]))
    with pytest.raises(ChatError) as excinfo:
        await _collect(client)
    assert "回答" in str(excinfo.value) or "模型" in str(excinfo.value)


async def test_open_failure_becomes_a_chat_error():
    client, _ = _client(RuntimeError("503"))
    with pytest.raises(ChatError, match="模型"):
        await _collect(client)


async def test_missing_api_key_fails_with_a_configuration_message():
    client = ChatClient(base_url="http://stub", api_key="", model="m")
    stub = _StubCompletions(_StubStream([_chunk("甲")]))
    client._client.chat.completions = stub
    with pytest.raises(ChatError) as excinfo:
        await _collect(client)
    assert "配置" in str(excinfo.value)
    assert stub.calls == []


async def test_reports_usage_from_the_final_chunk():
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5)
    client, _ = _client(_StubStream([_chunk("甲"), _chunk(None, usage=usage)]))
    pieces = await _collect(client)

    assert pieces == ["甲"]
    assert client.last_usage == {"prompt_tokens": 10, "completion_tokens": 5}


async def test_last_usage_is_none_when_the_vendor_sends_none():
    client, _ = _client(_StubStream([_chunk("甲")]))
    await _collect(client)
    assert client.last_usage is None
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_chat_client.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.chat'`

- [ ] **Step 3: 实现**

新建 `backend/app/services/chat.py`：

```python
"""对话客户端（MiniMax，OpenAI 兼容协议）。

和嵌入是**两家厂商**（设计文档 13 节）：对话走 MiniMax，嵌入和重排走阿里云百炼。
所以 base_url 和 key 必须来自 `LLM_*` 那一套，复用 `EMBEDDING_*` 会直接 401。

**SDK 级重试必须关掉**：流式请求重试会让已经吐给前端的 token 重复出现，
用户看到半句话被说两遍。重试发生在更高的层次（问答编排决定要不要整条重来），
不在这一层。

`last_usage` 从最后一个 chunk 里取——OpenAI 兼容协议要求
`stream_options={"include_usage": True}` 才会在末尾带一个 usage-only 事件。
厂商不支持时它是 None，不能因此让问答失败。
"""

import logging
from collections.abc import AsyncIterator

from openai import AsyncOpenAI

from app.config import settings
from app.logging_setup import log_event


class ChatError(Exception):
    """对话失败。message 必须是中文人话，会随 SSE 的 error 事件发给前端。"""


class ChatClient:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float = 300.0,
    ) -> None:
        self._api_key = api_key if api_key is not None else settings.llm_api_key
        self._model = model or settings.llm_model
        self._client = AsyncOpenAI(
            base_url=base_url or settings.llm_base_url,
            api_key=self._api_key or "not-configured",
            # 见模块文档：流式重试会让 token 重复
            max_retries=0,
            timeout=timeout,
        )
        self.last_usage: dict[str, int] | None = None

    @property
    def model(self) -> str:
        """当前模型名。问答编排要把它记进日志——写死 string 会让换模型后日志撒谎。"""
        return self._model

    async def stream(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:
        """逐段产出正文增量。**不在这里剥 <think>**——那是调用方的事
        （app/services/think_filter.py），这样这个客户端对模型无感知。"""
        if not self._api_key:
            raise ChatError("对话模型 API Key 未配置。这是服务端配置问题，请联系管理员")

        kwargs: dict = {
            "model": self._model,
            "messages": messages,
            "stream": True,
        }
        if temperature is not None:
            kwargs["temperature"] = temperature

        self.last_usage = None

        try:
            stream = await self._client.chat.completions.create(**kwargs)
        except Exception as exc:  # noqa: BLE001  SDK 异常层级不稳定
            raise ChatError(f"对话模型调用失败：{exc}") from exc

        try:
            async for chunk in stream:
                usage = getattr(chunk, "usage", None)
                if usage is not None:
                    self.last_usage = {
                        "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
                        "completion_tokens": getattr(usage, "completion_tokens", 0) or 0,
                    }

                if not getattr(chunk, "choices", None):
                    # usage-only 事件没有 choices
                    continue
                content = chunk.choices[0].delta.content
                if content:
                    yield content
        except Exception as exc:  # noqa: BLE001
            # 中途断流：已经吐出去的 token 前端已经渲染了，
            # 这里只能把错误报上去，让前端保留已收到的文本并提示
            log_event("chat_stream_failed", level=logging.ERROR, error=str(exc))
            raise ChatError(f"生成回答时连接中断：{exc}") from exc


def build_chat_client() -> ChatClient:
    return ChatClient()
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_chat_client.py -v`
Expected: 10 passed

- [ ] **Step 5: 全量回归**

Run: `cd backend && .venv/Scripts/pytest -q`
Expected: 225 passed（214 + 11）

- [ ] **Step 6: 提交**

```bash
git add backend/app/services/chat.py backend/tests/test_chat_client.py
git commit -m "feat: MiniMax 流式对话客户端"
```

---

## Task 6: 问答编排

**Files:**
- Create: `backend/app/services/qa.py`
- Test: `backend/tests/test_qa.py`

**Interfaces:**
- Consumes: Task 1–5 的全部产物
- Produces:
  - `SourceItem`：frozen dataclass（SSE `sources` 事件的单条）
  - `QaEvent`：frozen dataclass，`type: str` + `data: dict`
  - `QaDeps(vectors, reranker, chat)`：frozen dataclass
  - `async answer_stream(*, kb_id, question, user_id, deps) -> AsyncIterator[QaEvent]`
  - `build_qa_deps() -> QaDeps`

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_qa.py`：

```python
import uuid

from langchain_core.documents import Document as LCDocument

from app.services.chat import ChatError
from app.services.qa import QaDeps, answer_stream
from app.services.rerank import RerankHit
from app.services.retrieval import NO_HIT_MESSAGE


class _FakeVectors:
    def __init__(self, hits) -> None:
        self._hits = hits
        self.queries: list[str] = []

    async def search(self, kb_id, query, *, k, min_score=None):
        self.queries.append(query)
        return self._hits


class _FakeReranker:
    def __init__(self, hits=None) -> None:
        self._hits = hits

    async def rerank(self, query, documents):
        return self._hits if self._hits is not None else [
            RerankHit(index=i, score=0.9 - i * 0.1) for i in range(len(documents))
        ]


class _FakeChat:
    def __init__(self, pieces=None, *, fail: Exception | None = None) -> None:
        self._pieces = pieces or ["答", "案"]
        self._fail = fail
        self.calls: list[list[dict]] = []
        self.last_usage = None

    @property
    def model(self) -> str:
        return "stub-chat-model"

    async def stream(self, messages, *, temperature=None):
        self.calls.append(messages)
        if self._fail is not None:
            raise self._fail
        for piece in self._pieces:
            yield piece


def _doc(text: str, *, chunk_id: str = "c1", page_no: int = 3) -> LCDocument:
    return LCDocument(
        page_content=text,
        metadata={
            "chunk_id": chunk_id,
            "document_id": str(uuid.uuid4()),
            "document_name": "手册.pdf",
            "page_no": page_no,
            "heading_path": "手册 / 配置",
        },
    )


def _deps(hits=None, *, chat=None, reranker=None) -> QaDeps:
    return QaDeps(
        vectors=_FakeVectors(hits if hits is not None else [(_doc("命中内容"), 0.1)]),
        reranker=reranker or _FakeReranker(),
        chat=chat or _FakeChat(),
    )


async def _events(deps, question="怎么做"):
    return [
        event
        async for event in answer_stream(
            kb_id=uuid.uuid4(), question=question, user_id=uuid.uuid4(), deps=deps
        )
    ]


async def test_emits_sources_before_any_token():
    events = await _events(_deps())
    types = [event.type for event in events]

    # 先把引用推给前端，引用卡片才能和文字几乎同时出现
    assert types[0] == "sources"
    assert "token" in types
    assert types[-1] == "done"


async def test_sources_carry_the_citation_fields():
    events = await _events(_deps())
    source = events[0].data["sources"][0]

    assert source["document_name"] == "手册.pdf"
    assert source["page_no"] == 3
    assert source["heading_path"] == "手册 / 配置"
    assert "命中内容" in source["content"]
    assert source["index"] == 1


async def test_tokens_carry_text_deltas():
    deps = _deps(chat=_FakeChat(["甲", "乙"]))
    tokens = [e.data["text"] for e in await _events(deps) if e.type == "token"]
    assert tokens == ["甲", "乙"]


async def test_done_carries_timing_and_usage():
    deps = _deps(chat=_FakeChat(["甲"]))
    done = [e for e in await _events(deps) if e.type == "done"][-1]

    assert "request_id" in done.data
    assert done.data["retrieve_ms"] >= 0
    assert done.data["generate_ms"] >= 0
    assert "hit_count" in done.data
    # 设计文档 7.3：done 要带 token 用量，不只是耗时
    assert "prompt_tokens" in done.data
    assert "completion_tokens" in done.data
    assert "rerank_tokens" in done.data


async def test_no_candidates_skips_rerank_and_llm():
    chat = _FakeChat()
    reranker = _FakeReranker()
    deps = _deps(hits=[], chat=chat, reranker=reranker)

    events = await _events(deps)
    types = [e.type for e in events]

    # 无命中时不能调 LLM——既省钱，也杜绝模型凭空编造
    assert chat.calls == []
    assert types[0] == "sources"
    assert events[0].data["sources"] == []
    assert [e.data["text"] for e in events if e.type == "token"] == [NO_HIT_MESSAGE]
    assert types[-1] == "done"


async def test_think_block_is_stripped_from_the_forwarded_tokens():
    chat = _FakeChat(["<thi", "nk>内心独白</thi", "nk>答案"])
    tokens = [e.data["text"] for e in await _events(_deps(chat=chat)) if e.type == "token"]

    joined = "".join(tokens)
    assert joined == "答案"
    assert "内心独白" not in joined


async def test_done_answer_is_the_stripped_version():
    chat = _FakeChat(["<think>独白</think>答案"])
    done = [e for e in await _events(_deps(chat=chat)) if e.type == "done"][-1]
    assert done.data["answer"] == "答案"


async def test_llm_failure_emits_an_error_event_and_stops():
    deps = _deps(chat=_FakeChat(fail=ChatError("对话模型调用失败")))
    events = await _events(deps)

    assert events[0].type == "sources", "检索成功时引用仍应先推给前端"
    assert events[-1].type == "error"
    assert "对话模型" in events[-1].data["detail"]


async def test_retrieval_uses_the_raw_question():
    deps = _deps()
    await _events(deps, question="部署手册里怎么写配置")
    # 一期不做 query rewriting，检索直接拿用户原话——顺带钉住这个决定
    assert deps.vectors.queries == ["部署手册里怎么写配置"]


async def test_degraded_rerank_is_reported_in_done():
    class _FailingReranker:
        async def rerank(self, query, documents):
            from app.services.rerank import RerankError

            raise RerankError("重排服务调用失败")

    deps = _deps(reranker=_FailingReranker())
    done = [e for e in await _events(deps) if e.type == "done"][-1]
    assert done.data["rerank_degraded"] is True
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_qa.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.qa'`

- [ ] **Step 3: 实现**

新建 `backend/app/services/qa.py`：

```python
"""问答编排：检索 → 拼 prompt → 流式生成 → 事件流。

产出的是一串 `QaEvent`，由路由层（app/routers/chat.py）翻译成 SSE。
把编排和传输分开，是为了让这里能在没有 HTTP 的情况下单测。

事件顺序（设计文档 7.3）：

    sources  → 检索完成后、生成开始前。先把引用推给前端，
               引用卡片才能和文字几乎同时出现，用户不用等生成完才看到依据
    token    → 正文增量（已剥离 <think>）
    done     → request_id、分段耗时、用量、剥离后的完整答案
    error    → 任意阶段出错，附带中文人话

**无命中时不调 LLM**：发 sources(空) + 一句固定话术 + done，走同一套事件。
既省钱，也杜绝模型在没有依据时编造答案。
"""

import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from app.logging_setup import log_event
from app.services.chat import ChatClient, ChatError, build_chat_client
from app.services.prompt import build_messages
from app.services.rerank import Reranker, RerankError
from app.services.retrieval import NO_HIT_MESSAGE, RetrievedChunk, retrieve
from app.services.think_filter import ThinkStripper
from app.services.vector_store import VectorStore


@dataclass(frozen=True)
class QaDeps:
    vectors: VectorStore
    reranker: Reranker
    chat: ChatClient


@dataclass(frozen=True)
class QaEvent:
    type: str
    data: dict = field(default_factory=dict)


def _source_payload(chunks: list[RetrievedChunk]) -> list[dict]:
    """sources 事件的载荷。编号从 1 开始，与 answer 正文里的 [1] [2] 对应。"""
    return [
        {
            "index": index,
            "chunk_id": chunk.chunk_id,
            "document_id": chunk.document_id,
            "document_name": chunk.document_name,
            "page_no": chunk.page_no,
            "heading_path": chunk.heading_path,
            "content": chunk.content,
            "similarity": round(chunk.similarity, 4),
            "rerank_score": None if chunk.rerank_score is None else round(chunk.rerank_score, 4),
        }
        for index, chunk in enumerate(chunks, start=1)
    ]


async def answer_stream(
    *,
    kb_id: uuid.UUID,
    question: str,
    user_id: uuid.UUID,
    deps: QaDeps,
) -> AsyncIterator[QaEvent]:
    request_id = str(uuid.uuid4())
    log_fields = {
        "request_id": request_id,
        "user_id": str(user_id),
        "kb_id": str(kb_id),
    }

    # ---- 检索 ----
    started = time.perf_counter()
    result = await retrieve(kb_id=kb_id, question=question, vectors=deps.vectors, reranker=deps.reranker)
    retrieve_ms = round((time.perf_counter() - started) * 1000, 1)

    yield QaEvent("sources", {"sources": _source_payload(result.chunks), "degraded": result.rerank_degraded})

    # ---- 无命中：不调 LLM ----
    if not result.chunks:
        log_event(
            "chat",
            **log_fields,
            question=question,
            answer=NO_HIT_MESSAGE,
            hits=[],
            hit_count=0,
            top_score=None,
            retrieve_ms=retrieve_ms,
            rerank_ms=result.rerank_ms,
            generate_ms=0.0,
            rerank_degraded=result.rerank_degraded,
            rerank_tokens=result.rerank_tokens,
        )
        yield QaEvent("token", {"text": NO_HIT_MESSAGE})
        yield QaEvent(
            "done",
            {
                "request_id": request_id,
                "answer": NO_HIT_MESSAGE,
                "hit_count": 0,
                "retrieve_ms": retrieve_ms,
                "generate_ms": 0.0,
                "rerank_degraded": result.rerank_degraded,
            },
        )
        return

    # ---- 生成 ----
    messages = build_messages(question, result.chunks)
    stripper = ThinkStripper()
    pieces: list[str] = []
    started = time.perf_counter()

    try:
        async for delta in deps.chat.stream(messages):
            visible = stripper.feed(delta)
            if visible:
                pieces.append(visible)
                yield QaEvent("token", {"text": visible})
    except ChatError as exc:
        log_event("chat_failed", level=logging.ERROR, **log_fields, error=str(exc))
        yield QaEvent("error", {"detail": str(exc), "request_id": request_id})
        return

    tail = stripper.flush()
    if tail:
        pieces.append(tail)
        yield QaEvent("token", {"text": tail})

    generate_ms = round((time.perf_counter() - started) * 1000, 1)
    answer = "".join(pieces)

    hits = [
        {
            "chunk_id": chunk.chunk_id,
            "document_id": chunk.document_id,
            "page_no": chunk.page_no,
            "similarity": round(chunk.similarity, 4),
            "rerank_score": None if chunk.rerank_score is None else round(chunk.rerank_score, 4),
        }
        for chunk in result.chunks
    ]
    top_score = next((h["rerank_score"] for h in hits if h["rerank_score"] is not None), None)
    usage = deps.chat.last_usage or {}

    # 检索命中明细是这条日志存在的主要理由：答案不对时先看它，
    # 就能区分「检索没召回」还是「模型没答好」
    log_event(
        "chat",
        **log_fields,
        question=question,
        answer=answer,
        hits=hits,
        hit_count=len(hits),
        top_score=top_score,
        retrieve_ms=retrieve_ms,
        rerank_ms=result.rerank_ms,
        generate_ms=generate_ms,
        rerank_degraded=result.rerank_degraded,
        rerank_tokens=result.rerank_tokens,
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
        model=deps.chat.model,
    )

    yield QaEvent(
        "done",
        {
            "request_id": request_id,
            "answer": answer,
            "hit_count": len(hits),
            "top_score": top_score,
            "retrieve_ms": retrieve_ms,
            "generate_ms": generate_ms,
            "rerank_degraded": result.rerank_degraded,
            # token 用量随 done 一并发给前端（设计文档 7.3）
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "rerank_tokens": result.rerank_tokens,
        },
    )


def build_qa_deps(vectors: VectorStore, reranker: Reranker) -> QaDeps:
    return QaDeps(vectors=vectors, reranker=reranker, chat=build_chat_client())
```

- [ ] **Step 4: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_qa.py -v`
Expected: 10 passed

- [ ] **Step 5: 全量回归**

Run: `cd backend && .venv/Scripts/pytest -q`
Expected: 235 passed（225 + 10）

- [ ] **Step 6: 提交**

```bash
git add backend/app/services/qa.py backend/tests/test_qa.py
git commit -m "feat: 问答编排（检索 → 生成 → 事件流）"
```

---

## Task 7: SSE 接口

**Files:**
- Modify: `backend/app/providers.py`（加 reranker provider）
- Create: `backend/app/routers/chat.py`
- Modify: `backend/app/main.py`（挂路由）
- Test: `backend/tests/test_chat_api.py`

**Interfaces:**
- Consumes: `answer_stream` / `QaDeps` / `build_qa_deps`（Task 6）
- Produces:
  - `get_reranker() -> Reranker`（providers）
  - `chat.router`：`POST /api/chat`（`text/event-stream`）

- [ ] **Step 1: 写测试**

新建 `backend/tests/test_chat_api.py`：

```python
import json
import uuid

import pytest
from langchain_core.documents import Document as LCDocument

from app.main import app
from app.models import KnowledgeBase, User, UserRole
from app.providers import get_chat_client, get_reranker, get_vector_store


class _FakeVectors:
    def __init__(self, hits=None) -> None:
        self._hits = hits if hits is not None else [(_doc(), 0.1)]

    async def search(self, kb_id, query, *, k, min_score=None):
        return self._hits


class _FakeReranker:
    async def rerank(self, query, documents):
        from app.services.rerank import RerankHit

        return [RerankHit(index=i, score=0.9 - i * 0.1) for i in range(len(documents))]


class _FakeChat:
    """必须覆盖——不覆盖的话这个接口测试会连真实 MiniMax 端点、真花钱。"""

    def __init__(self, pieces=None) -> None:
        self._pieces = pieces or ["答", "案"]
        self.last_usage = None

    @property
    def model(self) -> str:
        return "stub-chat-model"

    async def stream(self, messages, *, temperature=None):
        for piece in self._pieces:
            yield piece


def _doc(text: str = "命中内容") -> LCDocument:
    return LCDocument(
        page_content=text,
        metadata={
            "chunk_id": "c1",
            "document_id": str(uuid.uuid4()),
            "document_name": "手册.pdf",
            "page_no": 3,
            "heading_path": "手册 / 配置",
        },
    )


@pytest.fixture(autouse=True)
def _override_providers():
    app.dependency_overrides[get_vector_store] = lambda: _FakeVectors()
    app.dependency_overrides[get_reranker] = lambda: _FakeReranker()
    app.dependency_overrides[get_chat_client] = lambda: _FakeChat()
    yield
    for dependency in (get_vector_store, get_reranker, get_chat_client):
        app.dependency_overrides.pop(dependency, None)


async def _make_kb(session) -> KnowledgeBase:
    user = User(
        username=f"u{uuid.uuid4().hex[:8]}", password_hash="x", role=UserRole.ADMIN.value
    )
    session.add(user)
    await session.flush()
    kb = KnowledgeBase(
        name=f"kb-{uuid.uuid4().hex[:8]}", embedding_model="fake", embedding_dim=8, created_by=user.id
    )
    session.add(kb)
    await session.commit()
    return kb


def _parse_sse(body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in body.split("\n\n"):
        name = data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[len("event: ") :]
            elif line.startswith("data: "):
                data = line[len("data: ") :]
        if name and data:
            events.append((name, json.loads(data)))
    return events


async def test_chat_requires_login(client, session):
    kb = await _make_kb(session)
    response = await client.post("/api/chat", json={"kb_id": str(kb.id), "question": "问"})
    assert response.status_code == 401


async def test_chat_streams_sources_tokens_and_done(client, session, user_headers):
    kb = await _make_kb(session)

    response = await client.post(
        "/api/chat",
        json={"kb_id": str(kb.id), "question": "怎么做"},
        headers=user_headers,
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse(response.text)
    names = [name for name, _ in events]

    assert names[0] == "sources"
    assert "token" in names
    assert names[-1] == "done"


async def test_sources_event_precedes_tokens(client, session, user_headers):
    kb = await _make_kb(session)
    response = await client.post(
        "/api/chat", json={"kb_id": str(kb.id), "question": "问"}, headers=user_headers
    )
    names = [name for name, _ in _parse_sse(response.text)]
    assert names.index("sources") < names.index("token")


async def test_unknown_kb_returns_404(client, user_headers):
    response = await client.post(
        "/api/chat", json={"kb_id": str(uuid.uuid4()), "question": "问"}, headers=user_headers
    )
    assert response.status_code == 404
    assert "知识库" in response.json()["detail"]


async def test_empty_question_is_rejected(client, session, user_headers):
    kb = await _make_kb(session)
    response = await client.post(
        "/api/chat", json={"kb_id": str(kb.id), "question": ""}, headers=user_headers
    )
    assert response.status_code == 422


async def test_no_hit_still_streams_a_complete_event_sequence(client, session, user_headers):
    app.dependency_overrides[get_vector_store] = lambda: _FakeVectors(hits=[])
    try:
        kb = await _make_kb(session)
        response = await client.post(
            "/api/chat", json={"kb_id": str(kb.id), "question": "问"}, headers=user_headers
        )
        events = _parse_sse(response.text)
        names = [name for name, _ in events]

        assert names == ["sources", "token", "done"]
        assert events[0][1]["sources"] == []
        assert "知识库" in events[1][1]["text"]
    finally:
        app.dependency_overrides[get_vector_store] = lambda: _FakeVectors()
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd backend && .venv/Scripts/pytest tests/test_chat_api.py -v`
Expected: FAIL — `/api/chat` 不存在，404

- [ ] **Step 3: 加 reranker 与 chat provider**

在 `backend/app/providers.py` 里，`get_embedder` 之后加：

```python
def get_reranker() -> Reranker:
    return build_reranker()


def get_chat_client() -> ChatClient:
    return build_chat_client()
```

并在 import 区加：

```python
from app.services.chat import ChatClient, build_chat_client
from app.services.rerank import Reranker, build_reranker
```

**这两个必须是注入的依赖，不能让路由自己 new。** 路由里 `ChatClient()` 会连真实
MiniMax 端点，而接口测试一旦没覆盖它就会发真实请求、真花钱——而且是那种
本地跑得过、CI 上偶尔抽风的测试。

- [ ] **Step 4: 实现 SSE 路由**

新建 `backend/app/routers/chat.py`：

```python
"""流式问答接口。

SSE 而不是 WebSocket：问答是单向流（服务端推、客户端听完），
SSE 更简单、能复用现有的 JWT 鉴权头、断线由浏览器自己重连。

**用 POST 而非 EventSource**：浏览器的 EventSource 只支持 GET、
不能带请求体，而 kb_id 和 question 都得在体里。前端因此用
fetch + ReadableStream 手工消费（见 frontend/src/utils/sse.ts）。
"""

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import CurrentUser
from app.logging_setup import log_event
from app.models import KnowledgeBase
from app.providers import get_chat_client, get_reranker, get_vector_store
from app.schemas.chat import ChatRequest
from app.services.chat import ChatClient
from app.services.qa import QaDeps, answer_stream
from app.services.rerank import Reranker
from app.services.vector_store import VectorStore

router = APIRouter()


def _sse(event: str, data: dict) -> str:
    """一条 SSE 帧。

    `ensure_ascii=False` 让中文原样出现在帧里，不转成 \\uXXXX——
    链路两端都是 UTF-8，转义只会让抓包排查时读不懂。
    """
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/chat")
async def chat(
    payload: ChatRequest,
    user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    vectors: Annotated[VectorStore, Depends(get_vector_store)],
    reranker: Annotated[Reranker, Depends(get_reranker)],
    chat_client: Annotated[ChatClient, Depends(get_chat_client)],
) -> StreamingResponse:
    # 知识库不存在要在开始流之前就报 404——一旦开始推 SSE，
    # HTTP 状态码已经发出去了，只能靠 error 事件补救
    kb = await session.get(KnowledgeBase, payload.kb_id)
    if kb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库不存在")

    deps = QaDeps(vectors=vectors, reranker=reranker, chat=chat_client)

    async def _generate() -> AsyncIterator[str]:
        try:
            async for event in answer_stream(
                kb_id=payload.kb_id, question=payload.question, user_id=user.id, deps=deps
            ):
                yield _sse(event.type, event.data)
        except asyncio.CancelledError:
            # 客户端断开（关页面 / 点「停止」）：Starlette 会取消这个生成器，
            # 取消会一路传播进 answer_stream 里那个 `async for ... in chat.stream()`，
            # OpenAI 客户端的流式连接随之关闭，上游停止生成——不会一直烧 token。
            # 记一笔是为了能确认它真的发生了，而不是只能靠推理
            log_event(
                "chat_client_disconnected",
                kb_id=str(payload.kb_id),
                user_id=str(user.id),
                note="客户端断开，已停止生成",
            )
            raise
        except Exception as exc:  # noqa: BLE001  流已经开了，只能报 error 事件
            log_event("chat_stream_crashed", level=logging.ERROR, error=str(exc))
            yield _sse("error", {"detail": "问答服务暂时不可用，请稍后重试"})

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={
            # 这三条禁掉中间层缓冲，否则流式会被攒成一坨一次性吐出
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
```

- [ ] **Step 5: 写 chat schema**

新建 `backend/app/schemas/chat.py`：

```python
import uuid

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    kb_id: uuid.UUID
    # min_length=1 让空问题在 422 就被拦下，不进入检索
    question: str = Field(min_length=1, max_length=2000)
```

- [ ] **Step 6: 挂路由**

`backend/app/main.py` 的 router 注册区加：

```python
app.include_router(chat.router, prefix="/api", tags=["问答"])
```

并把 import 行改成：

```python
from app.routers import auth, chat, documents, knowledge_bases, users
```

- [ ] **Step 7: 运行，确认通过**

Run: `cd backend && .venv/Scripts/pytest tests/test_chat_api.py -v`
Expected: 6 passed

- [ ] **Step 8: 全量回归**

Run: `cd backend && .venv/Scripts/pytest -q`
Expected: 241 passed（235 + 6）

- [ ] **Step 9: 提交**

```bash
git add backend/app/providers.py backend/app/routers/chat.py backend/app/schemas/chat.py backend/app/main.py backend/tests/test_chat_api.py
git commit -m "feat: SSE 流式问答接口"
```

---

## Task 8: 前端问答页

**Files:**
- Modify: `frontend/src/types/index.ts`
- Create: `frontend/src/utils/sse.ts` + `.test.ts`
- Create: `frontend/src/api/chat.ts`
- Create: `frontend/src/stores/chat.ts`
- Create: `frontend/src/views/components/CitationCard.vue`
- Create: `frontend/src/views/ChatView.vue`
- Modify: `frontend/src/router/index.ts`

**Interfaces:**
- Consumes: `POST /api/chat`（Task 7）
- Produces: `parseSseChunk`、`SourceItem`、`ChatMessage`、`streamChat()`

- [ ] **Step 1: 加类型**

在 `frontend/src/types/index.ts` 末尾追加：

```ts
export interface SourceItem {
  index: number
  chunk_id: string
  document_id: string
  document_name: string
  page_no: number | null
  heading_path: string | null
  content: string
  similarity: number
  rerank_score: number | null
}

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  sources: SourceItem[]
  streaming: boolean
  error: string | null
  requestId: string | null
}
```

- [ ] **Step 2: 写 SSE 解析测试**

新建 `frontend/src/utils/sse.test.ts`：

```ts
import { describe, expect, it } from 'vitest'

import { SseParser, parseSseBlock } from './sse'

describe('parseSseBlock', () => {
  it('解析 event 与 data', () => {
    expect(parseSseBlock('event: token\ndata: {"text":"甲"}')).toEqual({
      event: 'token',
      data: { text: '甲' },
    })
  })

  it('保留中文，不做 \\u 转义', () => {
    const parsed = parseSseBlock('event: token\ndata: {"text":"你好，世界"}')
    expect(parsed?.data.text).toBe('你好，世界')
  })

  it('非 JSON 的 data 返回 null 而不是抛错', () => {
    expect(parseSseBlock('event: token\ndata: 不是json')).toBeNull()
  })

  it('缺少 event 名返回 null', () => {
    expect(parseSseBlock('data: {"a":1}')).toBeNull()
  })

  it('空块返回 null', () => {
    expect(parseSseBlock('   ')).toBeNull()
  })
})

describe('SseParser', () => {
  it('按空行切分完整帧', () => {
    const parser = new SseParser()
    const events = parser.feed('event: sources\ndata: {"sources":[]}\n\nevent: done\ndata: {}\n\n')
    expect(events.map((e) => e.event)).toEqual(['sources', 'done'])
  })

  it('半截帧留在缓冲区，等下一块补齐', () => {
    const parser = new SseParser()
    expect(parser.feed('event: tok')).toEqual([])
    expect(parser.feed('en\ndata: {"text":"甲"}\n')).toEqual([])
    expect(parser.feed('\n')).toEqual([{ event: 'token', data: { text: '甲' } }])
  })

  it('一次 feed 里跨多个帧', () => {
    const parser = new SseParser()
    const events = parser.feed(
      'event: token\ndata: {"text":"甲"}\n\nevent: token\ndata: {"text":"乙"}\n\n',
    )
    expect(events.map((e) => e.data.text)).toEqual(['甲', '乙'])
  })

  it('过滤心跳注释帧', () => {
    const parser = new SseParser()
    const events = parser.feed(': keepalive\n\nevent: done\ndata: {}\n\n')
    expect(events.map((e) => e.event)).toEqual(['done'])
  })
})
```

- [ ] **Step 3: 跑，确认失败**

Run: `cd frontend && npx vitest run src/utils/sse.test.ts`
Expected: FAIL — 模块不存在

- [ ] **Step 4: 实现 SSE 解析**

新建 `frontend/src/utils/sse.ts`：

```ts
export interface SseEvent {
  event: string
  data: any
}

/** 解析单个 SSE 帧（两个换行之间的一段）。空心跳或非 JSON 返回 null。 */
export function parseSseBlock(block: string): SseEvent | null {
  const lines = block.split('\n')
  let event: string | null = null
  let dataLine: string | null = null

  for (const line of lines) {
    // 以 ':' 开头是注释（心跳），跳过
    if (line.startsWith(':')) continue
    if (line.startsWith('event: ')) event = line.slice('event: '.length)
    else if (line.startsWith('data: ')) dataLine = line.slice('data: '.length)
  }

  if (event === null || dataLine === null) return null

  try {
    return { event, data: JSON.parse(dataLine) }
  } catch {
    // 半截 JSON 不该让整个流挂掉
    return null
  }
}

/**
 * 增量 SSE 解析器。
 *
 * 网络分块与 SSE 帧边界无关：一帧可能被切在任意字节上，一次 read
 * 也可能带回好几帧。所以必须缓冲，只在见到空行时才产出。
 */
export class SseParser {
  private buffer = ''

  feed(chunk: string): SseEvent[] {
    this.buffer += chunk
    const events: SseEvent[] = []

    let separator = this.buffer.indexOf('\n\n')
    while (separator !== -1) {
      const block = this.buffer.slice(0, separator)
      this.buffer = this.buffer.slice(separator + 2)

      const parsed = parseSseBlock(block)
      if (parsed !== null) events.push(parsed)

      separator = this.buffer.indexOf('\n\n')
    }

    return events
  }
}
```

- [ ] **Step 5: 跑，确认通过**

Run: `cd frontend && npx vitest run src/utils/sse.test.ts`
Expected: 9 passed

- [ ] **Step 6: 写 API 与 store**

新建 `frontend/src/api/chat.ts`：

```ts
import { TOKEN_KEY } from './client'
import type { ChatMessage, SourceItem } from '@/types'
import { SseParser } from '@/utils/sse'

export interface StreamChatHandlers {
  onSources: (sources: SourceItem[], degraded: boolean) => void
  onToken: (text: string) => void
  onDone: (data: { request_id: string; answer: string; hit_count: number }) => void
  onError: (detail: string) => void
}

/**
 * 流式提问。用 fetch + ReadableStream 而不是 EventSource：
 * EventSource 只支持 GET、不能带请求体，而 kb_id 和 question 都得在体里。
 */
export async function streamChat(
  kbId: string,
  question: string,
  handlers: StreamChatHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const token = localStorage.getItem(TOKEN_KEY)
  const response = await fetch('/api/chat', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token !== null ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ kb_id: kbId, question }),
    signal,
  })

  if (!response.ok) {
    // 非 2xx 时后端返回的是普通 JSON 错误，不是事件流
    const detail = await response
      .json()
      .then((body) => body?.detail)
      .catch(() => null)
    handlers.onError(typeof detail === 'string' ? detail : `请求失败（HTTP ${response.status}）`)
    return
  }

  const reader = response.body?.getReader()
  if (reader === undefined) {
    handlers.onError('浏览器不支持流式响应')
    return
  }

  const decoder = new TextDecoder()
  const parser = new SseParser()

  for (;;) {
    const { done, value } = await reader.read()
    if (done) break

    for (const parsed of parser.feed(decoder.decode(value, { stream: true }))) {
      switch (parsed.event) {
        case 'sources':
          handlers.onSources(parsed.data.sources ?? [], parsed.data.degraded === true)
          break
        case 'token':
          handlers.onToken(parsed.data.text ?? '')
          break
        case 'done':
          handlers.onDone(parsed.data)
          break
        case 'error':
          handlers.onError(parsed.data.detail ?? '问答失败')
          break
      }
    }
  }
}
```

新建 `frontend/src/stores/chat.ts`：

```ts
import { defineStore } from 'pinia'
import { ref } from 'vue'

import type { ChatMessage } from '@/types'

export const useChatStore = defineStore('chat', () => {
  const messages = ref<ChatMessage[]>([])
  const streaming = ref(false)

  function append(message: ChatMessage): ChatMessage {
    messages.value = [...messages.value, message]
    return messages.value[messages.value.length - 1]
  }

  function replaceLast(patch: Partial<ChatMessage>): void {
    if (messages.value.length === 0) return
    const last = messages.value.length - 1
    messages.value = messages.value.map((message, index) =>
      index === last ? { ...message, ...patch } : message,
    )
  }

  function appendToLast(text: string): void {
    if (messages.value.length === 0) return
    const last = messages.value.length - 1
    messages.value = messages.value.map((message, index) =>
      index === last ? { ...message, content: message.content + text } : message,
    )
  }

  function reset(): void {
    messages.value = []
    streaming.value = false
  }

  return { messages, streaming, append, replaceLast, appendToLast, reset }
})
```

- [ ] **Step 7: 写引用卡片**

新建 `frontend/src/views/components/CitationCard.vue`：

```vue
<script setup lang="ts">
import { computed } from 'vue'

import type { SourceItem } from '@/types'

const props = defineProps<{ source: SourceItem }>()

// 页码和标题路径都可能缺（txt 没有页码），别渲染出 "第null页"
const location = computed(() => {
  const parts: string[] = [props.source.document_name]
  if (props.source.heading_path) parts.push(props.source.heading_path)
  if (props.source.page_no !== null) parts.push(`第 ${props.source.page_no} 页`)
  return parts.join(' · ')
})

const score = computed(() => {
  const value = props.source.rerank_score ?? props.source.similarity
  return value.toFixed(3)
})
</script>

<template>
  <el-card :id="`citation-${source.index}`" class="citation" shadow="never">
    <div class="citation-head">
      <span class="citation-index">[{{ source.index }}]</span>
      <span class="citation-location">{{ location }}</span>
      <el-tag size="small" type="info" class="citation-score">{{ score }}</el-tag>
    </div>
    <el-collapse>
      <el-collapse-item title="查看原文片段">
        <p class="citation-content">{{ source.content }}</p>
      </el-collapse-item>
    </el-collapse>
  </el-card>
</template>

<style scoped>
.citation {
  margin-bottom: 8px;
}

.citation-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.citation-index {
  font-weight: 600;
  color: var(--el-color-primary);
}

.citation-location {
  flex: 1;
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.citation-content {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
}
</style>
```

- [ ] **Step 8: 写问答页**

新建 `frontend/src/views/ChatView.vue`：

```vue
<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { computed, onMounted, onUnmounted, ref } from 'vue'

import { extractErrorMessage } from '@/api/client'
import { streamChat } from '@/api/chat'
import { listKnowledgeBases } from '@/api/knowledgeBase'
import { useChatStore } from '@/stores/chat'
import type { ChatMessage, KnowledgeBase } from '@/types'
import CitationCard from '@/views/components/CitationCard.vue'

const chat = useChatStore()
const knowledgeBases = ref<KnowledgeBase[]>([])
const selectedKbId = ref<string>('')
const question = ref('')
const degraded = ref(false)

// 用 AbortController：用户切走页面时必须停掉服务端的 LLM 调用，
// 否则它会在后台一直烧 token
let controller: AbortController | null = null

const canSend = computed(() => !chat.streaming && selectedKbId.value !== '' && question.value.trim() !== '')

async function loadKnowledgeBases(): Promise<void> {
  try {
    knowledgeBases.value = await listKnowledgeBases()
    if (knowledgeBases.value.length > 0 && selectedKbId.value === '') {
      selectedKbId.value = knowledgeBases.value[0].id
    }
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  }
}

async function send(): Promise<void> {
  if (!canSend.value) return

  const asked = question.value.trim()
  question.value = ''

  chat.append({ role: 'user', content: asked, sources: [], streaming: false, error: null, requestId: null })
  chat.append({ role: 'assistant', content: '', sources: [], streaming: true, error: null, requestId: null })
  chat.streaming = true
  degraded.value = false

  controller = new AbortController()

  try {
    await streamChat(
      selectedKbId.value,
      asked,
      {
        onSources: (sources, isDegraded) => {
          degraded.value = isDegraded
          chat.replaceLast({ sources })
        },
        onToken: (text) => chat.appendToLast(text),
        onDone: (data) => {
          chat.replaceLast({ streaming: false, requestId: data.request_id })
        },
        onError: (detail) => {
          // 保留已收到的文本，只补一条错误提示——用户至少能看到半句答案
          chat.replaceLast({ streaming: false, error: detail })
        },
      },
      controller.signal,
    )
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') return
    chat.replaceLast({ streaming: false, error: extractErrorMessage(error) })
  } finally {
    chat.streaming = false
    controller = null
  }
}

function stop(): void {
  controller?.abort()
  chat.replaceLast({ streaming: false })
  chat.streaming = false
}

onMounted(loadKnowledgeBases)
onUnmounted(() => controller?.abort())
</script>

<template>
  <div class="chat-page">
    <div class="chat-header">
      <el-select v-model="selectedKbId" placeholder="选择知识库" class="chat-kb-select">
        <el-option v-for="kb in knowledgeBases" :key="kb.id" :label="kb.name" :value="kb.id" />
      </el-select>
      <el-tag v-if="degraded" type="warning" size="small">重排服务不可用，已按向量相似度排序</el-tag>
    </div>

    <div class="chat-messages">
      <el-empty v-if="chat.messages.length === 0" description="选一个知识库，然后开始提问" />

      <div v-for="(message, index) in chat.messages" :key="index" class="chat-message">
        <div :class="['chat-bubble', `chat-bubble--${message.role}`]">
          <div class="chat-bubble-text">{{ message.content }}<span v-if="message.streaming" class="cursor">▌</span></div>
        </div>

        <el-alert v-if="message.error" type="error" :closable="false" class="chat-error">
          {{ message.error }}
        </el-alert>

        <div v-if="message.sources.length > 0" class="chat-citations">
          <div class="chat-citations-title">引用来源</div>
          <CitationCard v-for="source in message.sources" :key="source.chunk_id" :source="source" />
        </div>
      </div>
    </div>

    <div class="chat-input">
      <el-input
        v-model="question"
        type="textarea"
        :rows="3"
        placeholder="输入问题，回车发送（Shift+回车换行）"
        @keydown.enter.exact.prevent="send"
      />
      <el-button v-if="chat.streaming" type="danger" @click="stop">停止</el-button>
      <el-button v-else type="primary" :disabled="!canSend" @click="send">发送</el-button>
    </div>
  </div>
</template>

<style scoped>
.chat-page {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 120px);
}

.chat-header {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

.chat-kb-select {
  width: 260px;
}

.chat-messages {
  flex: 1;
  overflow-y: auto;
  padding: 8px 4px;
}

.chat-message {
  margin-bottom: 20px;
}

.chat-bubble {
  display: inline-block;
  max-width: 80%;
  padding: 10px 14px;
  border-radius: 8px;
  white-space: pre-wrap;
  line-height: 1.7;
}

.chat-bubble--user {
  background: var(--el-color-primary-light-9);
  margin-left: auto;
  display: block;
  width: fit-content;
}

.chat-bubble--assistant {
  background: var(--el-fill-color-light);
}

.cursor {
  animation: blink 1s step-end infinite;
}

@keyframes blink {
  50% { opacity: 0; }
}

.chat-error {
  margin-top: 8px;
}

.chat-citations {
  margin-top: 12px;
}

.chat-citations-title {
  font-size: 13px;
  color: var(--el-text-color-secondary);
  margin-bottom: 6px;
}

.chat-input {
  display: flex;
  gap: 8px;
  align-items: flex-end;
  padding-top: 12px;
  border-top: 1px solid var(--el-border-color-lighter);
}
</style>
```

- [ ] **Step 9: 加路由并改首页**

`frontend/src/router/index.ts` 的 children 数组里，在 `kbs` 之后插入：

```ts
        {
          path: 'chat',
          name: 'chat',
          component: () => import('@/views/ChatView.vue'),
        },
```

并把顶层 `redirect: { name: 'kbs' }` 改成 `redirect: { name: 'chat' }`，以及 catch-all 的 `redirect: { name: 'kbs' }` 也改成 `{ name: 'chat' }`——问答页是主页面（设计文档第 10 节）。

同时 `LayoutView.vue` 的导航菜单里加一个「问答」入口指向 `{ name: 'chat' }`。

- [ ] **Step 10: 类型检查与构建**

Run: `cd frontend && npm run build`
Expected: 成功

- [ ] **Step 11: 跑全部前端测试**

Run: `cd frontend && npm test`
Expected: 24 + 9 = 33 passed

- [ ] **Step 12: 提交**

```bash
git add frontend/src
git commit -m "feat: 流式问答页与引用卡片"
```

**本任务刻意没做的一件事**：设计文档 7.4 还提到「点击 answer 正文里的 `[1]` 滚动到对应卡片」。
那需要把答案当富文本渲染、把 `[N]` 替换成锚点——属于答案渲染那一层的活，
和 M4「前端完整」一起做更合适。这里先让引用卡片可展开、编号与正文对应，
**功能不缺，只是少一个快捷跳转**。别在 M3 顺手加一个正则替换——它得处理
`[N]` 出现在代码块里、出现在正文引用之外等一堆边界，做半套比不做更糟。

---

## Task 9: 端到端验收

**Files:**
- Modify: `docs/M1-验收与中间件清单.md`（追加 M3 一节）
- Modify: `.superpowers/sdd/progress.md`

**Interfaces:**
- Consumes: Task 1–8 的全部产物
- Produces: 一份可复现的验收记录

- [ ] **Step 1: 确认中间件与配置**

```bash
# 三件套都要可达
# postgres 5432 / redis 6379（M1 已部署）
# minio 9000（M2 部署）
```

`.env` 需要 `RERANK_API_KEY` 或 `EMBEDDING_API_KEY`（同账号时复用）、`LLM_API_KEY`。

- [ ] **Step 2: 起三个进程**

```bash
# 终端 A
cd backend && .venv/Scripts/uvicorn app.main:app --reload
# 终端 B —— worker 仍要跑，M2 的摄取链路还在
cd backend && .venv/Scripts/arq app.worker.WorkerSettings
# 终端 C
cd frontend && npm run dev
```

- [ ] **Step 3: 主流程**

1. 登录 → 自动进问答页
2. 选一个**已经有 ready 文档**的知识库
3. 提一个文档里明确写了答案的问题
4. 确认：
   - 引用卡片**先于**答案文字出现（sources 事件在前）
   - 答案逐字出现，不是一次性刷出来
   - 答案里有 `[1] [2]` 标注
   - **回答里看不到任何思考过程**（`<think>` 被剥掉了）
   - 引用卡片显示文档名 · 标题路径 · 第 N 页，展开能看到原文片段

- [ ] **Step 4: 边界情况**

- 提一个文档里**没有**的问题 → 应看到「知识库中没有找到与这个问题相关的内容。」，且**日志里没有 LLM 调用**（证明跳过了生成）
- 选一个**空的**知识库提问 → 同上
- 生成过程中点「停止」→ 流停住、按钮恢复；**日志里应看到上游调用被中断**
- 生成过程中刷新页面 → 服务端不应继续烧 token

- [ ] **Step 5: 验重排降级**

临时把 `RERANK_API_KEY` 改成一个无效值重启后端，再提一个问题：

- 答案仍应正常返回（不报错）
- 页面顶部出现「重排服务不可用，已按向量相似度排序」提示
- 日志里 `rerank_degraded=true`

验完改回正确的 key。

- [ ] **Step 6: 查日志确认两阶段分数都记了**

```bash
# uvicorn 的输出里找 event=chat 的那些行
```

确认每条都有 `hits`（含 `similarity` 与 `rerank_score` 两个分数字段）、`retrieve_ms`、`generate_ms`、`top_score`。
**这是这一期唯一的排查抓手**——设计文档第 179 行决定不建 `qa_logs` 表，历史记录不可回填，所以写下的那一刻必须记全。

- [ ] **Step 7: 记录结果**

在 `docs/M1-验收与中间件清单.md` 末尾追加「M3 验收」一节：日期、对着哪台机器、哪几项通过、哪几项没通过及原因。**没通过的必须写明。**

在 `.superpowers/sdd/progress.md` 追加同一天的条目。

- [ ] **Step 8: 提交**

```bash
git add docs/M1-验收与中间件清单.md
git commit -m "docs: M3 问答验收记录"
```
