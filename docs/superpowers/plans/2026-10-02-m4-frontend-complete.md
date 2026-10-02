# M4 前端完整 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把「上传 → 等待 → 提问 → 看引用」这条链路补齐到非技术人员能独立走完，具体补上设计文档第 10 节列出、M1–M3 还没做的部分：文档管理页的完整交互（拖拽上传、进度百分比、批量操作）、问答页的检索摘要、以及全新的用户管理页。

**Architecture:** M1 建了骨架、M2 通摄取、M3 通问答。M4 几乎全是前端——**唯一的后端改动是给 `documents` 加一个 `progress` 列**，因为「嵌入中(45%)」这种进度没有后端支持就只能是编的。其余全部复用 M1–M3 已有的接口；批量操作走前端循环调既有单条接口，不新增批量 API。

**Tech Stack:** Vue 3 + TypeScript + Element Plus + Pinia + vue-router；后端仍是 FastAPI + SQLAlchemy(async) + Alembic。

## Global Constraints

- **所有新建文件末尾必须补 `\n`**——M2 期间这条被 reviewer 提了 6 次
- 所有 API 路径前缀 `/api`。错误统一 `{"detail": "..."}`，`detail` 必须是**中文人话**——前端把它原样弹给用户
- **`app/config.py` 是唯一读环境变量的地方**，其余一律 `from app.config import settings`
- 数据库访问**全部 async**
- 枚举一律 `Enum.X.value`，不散落字面量
- 错误话术必须区分**配置问题**和**内容问题**——用户据此决定是找管理员还是换个问法
- **不要用 `npx vue-tsc --noEmit`**——solution-style tsconfig 让它检查零文件并退出 0。用 `npm run build`（`vue-tsc -b`）
- `@/...` 别名要**两处都声明**：`vite.config.ts` 的 `resolve.alias` 与 `tsconfig.app.json` 的 `paths`。只加一处会静默坏掉类型检查
- 前端错误提示**一律用 `extractErrorMessage`**（`src/api/client.ts`），不要另写错误提取
- **不要给 `app/providers.py` 的工厂加缓存**——`dependency_overrides` 按依赖对象身份匹配，`@lru_cache` 会让测试拿不到替身
- **新增/修改迁移后必须跑 `tests/test_migrations.py`**（漂移检测）
- **迁移里做了 DDL 之外的事必须同步进 `tests/conftest.py` 的 `engine` 夹具**（迁移 0002 是范例）
- 后端命令一律 `cd backend && .venv/Scripts/...`；前端 `cd frontend && npm ...`
- 每个任务结束必须 commit，message 用 `feat:` / `fix:` / `test:` / `docs:` 前缀

## 三个最容易做错的地方（写在最前，不埋在任务里）

**1. `progress` 是「阶段进度」不是「精确完成度」。** 解析和切片是单次同步调用，没有中间刻度；
只有嵌入是分批可量化的。所以映射是：排队 0 / 解析 15 / 切片 40 / 嵌入 45→95 / 完成 100。
**不要为了让数字好看去编造 45% 这种中间值**——前端进度条只在 `embedding` 阶段随批次推进，
其余阶段是台阶式跳动，这是真实的，也就够了。

**2. 批量操作是前端循环，不是新 API。** 后端已有单条 `POST /documents/{id}/reingest` 和
`DELETE /documents/{id}`。批量 = `Promise.allSettled` 逐个调，**失败要逐条报出来**，
不能一把 `Promise.all` 炸掉之后什么都不说。新增批量端点会带来事务边界、
部分成功语义、限流三个新问题，收益却只是少几个 HTTP 往返——不值得。

**3. 用户管理页的两条后端保护必须在 UI 上提前体现。** 后端会拒绝「停用当前登录账号」
（400）和「移除最后一个管理员」（409）。如果 UI 不置灰，用户点下去才吃一个报错，
体验上像是 bug。前端要照着后端规则置灰对应按钮，**但后端仍是唯一裁判**——
前端的置灰只是提前告知，不是校验。

## File Structure

```
rag-project/
├── backend/
│   ├── alembic/versions/
│   │   └── 0004_add_document_progress.py        # 新建：加 progress 列
│   ├── app/
│   │   ├── models/document.py                    # 修改：Document.progress
│   │   ├── schemas/document.py                   # 修改：DocumentRead.progress
│   │   └── services/
│   │       ├── embedding.py                      # 修改：embed 加 on_progress 回调
│   │       └── ingestion.py                      # 修改：各阶段上报 progress
│   └── tests/
│       ├── fakes.py                              # 修改：FakeEmbedder 支持回调
│       ├── test_embedding.py                     # 修改：加回调测试
│       ├── test_ingestion.py                     # 修改：加进度测试
│       └── test_migrations.py                    # 不改，但要跑（漂移）
└── frontend/
    └── src/
        ├── api/
        │   └── users.ts                          # 新建：用户管理接口
        ├── types/index.ts                        # 修改：progress、用户载荷类型
        ├── utils/
        │   ├── documentStatus.ts                 # 修改：进度百分比换算
        │   └── documentStatus.test.ts            # 修改：补测试
        ├── router/index.ts                       # 修改：加 users 路由
        └── views/
            ├── DocumentListView.vue              # 修改：拖拽、进度、批量
            ├── ChatView.vue                      # 修改：检索摘要
            ├── UserListView.vue                  # 新建：用户管理
            └── LayoutView.vue                    # 修改：菜单加「用户」
```

**批量操作不新增后端端点，用户管理不新增 Pinia store**（页面独享的状态放组件里，
store 只留给跨页面共享的东西——M3 的 chat store 存在是因为问答状态要在切页后保留）。

---

## Task 1: 文档进度字段

**Files:**
- Modify: `backend/app/models/document.py`（`Document` 加 `progress`）
- Modify: `backend/app/schemas/document.py`（`DocumentRead` 加 `progress`）
- Modify: `backend/app/services/embedding.py`（`embed` 加可选回调）
- Modify: `backend/app/services/ingestion.py`（各阶段上报进度）
- Create: `backend/alembic/versions/0003_add_document_progress.py`
- Test: `backend/tests/test_embedding.py`、`backend/tests/test_ingestion.py`（改）
- Test: `backend/tests/fakes.py`（改）

**Interfaces:**
- Consumes: `Document` / `DocumentRead`（M2）、`Embedder` 协议（M2）、`_set_status`（M2）
- Produces:
  - `Document.progress: int`（0–100，NOT NULL，默认 0）
  - `DocumentRead.progress: int`
  - `Embedder.embed(texts, *, on_progress: ProgressCallback | None = None)`
  - `ProgressCallback = Callable[[int, int], Awaitable[None]]`（已处理数, 总数）
  - `_set_status(session, document, status, *, progress=None)`——不传则不改 progress

- [ ] **Step 1: 写迁移**

新建 `backend/alembic/versions/0004_add_document_progress.py`。
**手写**，因为 autogenerate 需要活库（见 CLAUDE.md 迁移一节）。
先打开 `0002_enable_pgvector.py` 抄它的 `revision` / `down_revision` 写法，
把 `down_revision` 指向**当前 head** 的 revision id。
**动手前先跑 `alembic heads` 确认**——M2 已经占用了 0003（`0003_documents_chunks.py`），
新建的是 0004。

```python
"""文档摄取进度

问答/前端都要「嵌入中(45%)」这种进度，靠 status 推不出来，
必须是后端算好落库的值。

server_default="0" 而非仅 default：已有行在 ALTER TABLE 时必须拿到值，
否则 NOT NULL 加不上去。
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
    )
    # 回填：迁移前就 ready 的文档，progress 会是 0，列表上显示「已完成 0%」
    op.execute("UPDATE documents SET progress = 100 WHERE status = 'ready'")


def downgrade() -> None:
    op.drop_column("documents", "progress")
```

> 上面两行必须与 `alembic heads` / `alembic history` 的输出一致。
> 写错会让 `alembic upgrade head` 直接报「Revision 0004 is present more than once」
> 或把链断成两个 head——**每次加迁移都先跑一次 `alembic history` 确认是单链**。

- [ ] **Step 2: 改模型与 schema**

`backend/app/models/document.py` 的 `Document` 里，紧跟 `status` 之后加：

```python
    # 阶段进度 0–100。见 app/services/ingestion.py 顶部的映射说明：
    # 解析/切片是单次调用没有中间刻度，只有嵌入是分批可量化的
    progress: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0", default=0
    )
```

（该文件顶部已经 `from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text, UniqueConstraint`——`Integer` 在位，不用补。）

`backend/app/schemas/document.py` 的 `DocumentRead` 里，`status` 之后加：

```python
    progress: int
```

- [ ] **Step 3: 写 embedding 回调的测试**

在 `backend/tests/test_embedding.py` 末尾追加。该文件已有 `_client(outcomes, *,
batch_size=...)` 这个帮手（构造 `EmbeddingClient` 并把 `_StubEmbeddings` 挂上去），
**复用它**：

```python
async def test_reports_progress_after_each_batch():
    seen: list[tuple[int, int]] = []

    async def on_progress(done: int, total: int) -> None:
        seen.append((done, total))

    client, _ = _client([], batch_size=2)
    await client.embed(["a", "b", "c", "d", "e"], on_progress=on_progress)

    # 5 条、批次 2 → 回调 3 次；最后一批只报实际处理的条数，不补齐成 6
    assert seen == [(2, 5), (4, 5), (5, 5)]


async def test_embed_without_a_callback_still_works():
    client, _ = _client([], batch_size=2)
    vectors = await client.embed(["a", "b"])
    assert len(vectors) == 2


async def test_no_progress_callback_when_there_is_nothing_to_embed():
    seen: list[tuple[int, int]] = []

    async def on_progress(done: int, total: int) -> None:
        seen.append((done, total))

    client, _ = _client([], batch_size=2)
    await client.embed([], on_progress=on_progress)
    # 空输入直接早返回，不该报一个 (0, 0) 出来——那会让摄取侧算出除零
    assert seen == []
```

- [ ] **Step 4: 跑，确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_embedding.py -q`
Expected: FAIL — `TypeError: embed() got an unexpected keyword argument 'on_progress'`

- [ ] **Step 5: 实现回调**

`backend/app/services/embedding.py`。在文件顶部 import 区加：

```python
from collections.abc import Awaitable, Callable
```

在 `Embedder` 协议之前加类型别名，并把协议改成带回调：

```python
# （已处理数, 总数）→ 协程。摄取侧用它把「嵌入中」的百分比写进 documents.progress
ProgressCallback = Callable[[int, int], Awaitable[None]]


class Embedder(Protocol):
    async def embed(
        self, texts: list[str], *, on_progress: ProgressCallback | None = None
    ) -> list[list[float]]: ...
```

`EmbeddingClient.embed` 改成：

```python
    async def embed(
        self, texts: list[str], *, on_progress: ProgressCallback | None = None
    ) -> list[list[float]]:
        if not texts:
            return []
        total = len(texts)
        vectors: list[list[float]] = []
        for start in range(0, total, self._batch_size):
            batch = texts[start : start + self._batch_size]
            vectors.extend(await self._embed_batch(batch))
            if on_progress is not None:
                # 用 len(vectors) 而不是 start+len(batch)：报的是**真正拿到向量**的条数，
                # 批次中途抛错时不会报出一个虚高的进度
                await on_progress(len(vectors), total)
        return vectors
```

> 上面这段是替换 `embed` 的整个函数体。动手前把原函数读一遍，
> 确认没有别的分支被漏掉（例如空输入早返回）。

- [ ] **Step 6: 跑，确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_embedding.py -q`
Expected: 全过

- [ ] **Step 7: 改测试替身**

`backend/tests/fakes.py` 的 `FakeEmbedder.embed` 改成：

```python
    async def embed(
        self, texts: list[str], *, on_progress=None
    ) -> list[list[float]]:
        if self.fail_with is not None:
            raise self.fail_with
        vectors = [self._vector(text) for text in texts]
        if on_progress is not None:
            await on_progress(len(vectors), len(texts))
        return vectors
```

> 保留 `fail_with` 的既有语义（在产出任何向量**之前**抛）。
> 以文件里的实际实现为准调整，别把已有行为改掉。

- [ ] **Step 8: 写摄取的进度测试**

在 `backend/tests/test_ingestion.py` 末尾追加。该文件已有 `_seed` / `_reload` /
`deps` / `store` 这几个夹具，照用：

```python
async def test_progress_reaches_100_when_ready(session, session_factory, deps, store):
    kb, document, key, _ = await _seed(session, content=b"content to embed", filename="a.txt")
    await store.put(key, b"content to embed")

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.READY.value
    assert refreshed.progress == 100


async def test_embedding_stage_reports_progress_at_least_45(
    session, session_factory, deps, store
):
    seen: list[int] = []
    original = deps.embedder.embed

    async def _spy(texts, **kwargs):
        async with session_factory() as s:
            doc = await s.get(Document, document_id)
            seen.append(doc.progress)
        return await original(texts, **kwargs)

    kb, document, key, _ = await _seed(session, content=b"content to embed", filename="a.txt")
    document_id = document.id
    await store.put(key, b"content to embed")
    deps.embedder.embed = _spy

    await run_ingestion(deps, document_id)

    # 嵌入一开始就该报 45；FakeEmbedder 只调一次 on_progress，所以这里只钉下界
    assert seen and min(seen) >= 45


async def test_failed_embedding_keeps_the_progress_it_reached(
    session, session_factory, deps, store
):
    kb, document, key, _ = await _seed(session, content=b"content to embed", filename="a.txt")
    await store.put(key, b"content to embed")
    deps.embedder.fail_with = EmbeddingError("嵌入模型 API Key 无效或已过期")

    await run_ingestion(deps, document.id)

    refreshed = await _reload(session_factory, document.id)
    assert refreshed.status == DocumentStatus.FAILED.value
    # **失败不清零**：用户要看出它卡在哪一步，0% 会让「重试」按钮看起来是唯一的出路
    assert refreshed.progress == 45
```

**同时必须改一条既有测试。** `test_status_moves_through_the_intermediate_states`
里的 `_spy` 目前签名是 `async def _spy(texts)`，摄取侧改成带 `on_progress=`
调用之后它会抛 `TypeError`。改成透传：

```python
    async def _spy(texts, **kwargs):
        async with session_factory() as s:
            doc = await s.get(Document, document_id)
            seen.append(doc.status)
        return await original(texts, **kwargs)
```

- [ ] **Step 9: 实现摄取侧上报**

`backend/app/services/ingestion.py`：

1. 在 `_set_status` 之前加阶段映射表：

```python
# 阶段 → 进度。解析/切片是一次同步调用，没有中间刻度；
# 嵌入是分批的，45→95 由 on_progress 逐批推进（见 _ingest 第 4 步）。
# FAILED 是 None：失败时保留最后一次进度，不清零
_STAGE_PROGRESS: dict[DocumentStatus, int | None] = {
    DocumentStatus.PARSING: 15,
    DocumentStatus.CHUNKING: 40,
    DocumentStatus.EMBEDDING: 45,
    DocumentStatus.FAILED: None,
}
```

2. **替换** `_set_status`：

```python
async def _set_status(
    session: AsyncSession,
    document: Document,
    status: DocumentStatus,
    *,
    progress: int | None = None,
) -> None:
    """立刻提交，让轮询接口能看见进度。

    不提交的话前端在整个摄取期间只会看到 pending，然后突然变 ready 或 failed，
    设计文档第 10 节要求的「解析中 / 切片中 / 嵌入中」就无从谈起。
    """
    document.status = status.value
    if progress is not None:
        document.progress = progress
    elif _STAGE_PROGRESS.get(status) is not None:
        document.progress = _STAGE_PROGRESS[status]
    await session.commit()
```

3. 第 4 步（embed）传回调：

```python
    # ---- 4. embed ----
    await _set_status(session, document, DocumentStatus.EMBEDDING)

    async def _report_embed_progress(done: int, total: int) -> None:
        # 45 → 95 留给嵌入，最后 5 点留给写库
        document.progress = 45 + int(50 * done / total) if total else 45
        await session.commit()

    with step_timer("embed", **fields) as metrics:
        vectors = await deps.embedder.embed(
            [draft.content for draft in drafts], on_progress=_report_embed_progress
        )
        _assert_dimension(vectors, kb.embedding_dim)
        metrics["vectors"] = len(vectors)
```

4. 第 5 步里，紧跟 `document.status = DocumentStatus.READY.value` 加一行：

```python
        document.progress = 100
```

5. `_mark_failed` **不要动**——它只设 status 与 error_message，
   progress 因此自然停在最后一次的值。这正是我们要的。

6. `reingest` 路由（`backend/app/routers/documents.py`）会把文档打回
   `PENDING`，那里要同步归零：

```python
    document.status = DocumentStatus.PENDING.value
    document.progress = 0
    document.error_message = None
```

> `requeue_stale_documents` 那边**不用改**：它只返回 id 并重新投递，
> 真正跑起来时第一次 `_set_status(PARSING)` 就会把 progress 覆盖成 15。

- [ ] **Step 10: 跑迁移漂移测试 + 全量**

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_migrations.py -q`
Expected: 全过（这条证明手写迁移与模型没漂移；**不跑就会在用户那边炸**）

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_ingestion.py tests/test_embedding.py -q`

- [ ] **Step 11: 提交**

```bash
git add backend/alembic/versions/0004_add_document_progress.py backend/app/models/document.py backend/app/schemas/document.py backend/app/services/embedding.py backend/app/services/ingestion.py backend/tests/fakes.py backend/tests/test_embedding.py backend/tests/test_ingestion.py
git commit -m "feat: 文档摄取进度字段与分批上报"
```

---

## Task 2: 文档管理页完整化

**Files:**
- Modify: `frontend/src/types/index.ts`（`DocumentItem` 加 `progress`）
- Modify: `frontend/src/utils/documentStatus.ts`（进度换算）
- Modify: `frontend/src/utils/documentStatus.test.ts`
- Modify: `frontend/src/views/DocumentListView.vue`

**Interfaces:**
- Consumes: `DocumentItem`（M2）、`uploadDocument` / `reingestDocument` / `deleteDocument`（M2）
- Produces: `progressPercent(item: DocumentItem) -> number`

> M4 只动这一页的交互，**后端接口一个都不加**。批量 = 前端 `for` 循环调既有单条接口。

- [ ] **Step 1: 加类型**

`frontend/src/types/index.ts` 的 `DocumentItem` 里，`status` 之后加：

```ts
  progress: number
```

- [ ] **Step 2: 写进度换算的测试**

在 `frontend/src/utils/documentStatus.test.ts` 末尾追加（该文件已有 import 与
`describe` 结构，照它的风格写）：

```ts
describe('progressPercent', () => {
  it('原样透传后端的百分比', () => {
    expect(progressPercent({ status: 'embedding', progress: 62 } as DocumentItem)).toBe(62)
  })

  it('已完成一律是 100，哪怕后端字段是 0', () => {
    // 迁移前建的文档 progress 是 0，靠 status 兜底
    expect(progressPercent({ status: 'ready', progress: 0 } as DocumentItem)).toBe(100)
  })

  it('越界值被夹到 0–100', () => {
    expect(progressPercent({ status: 'parsing', progress: 130 } as DocumentItem)).toBe(100)
    expect(progressPercent({ status: 'parsing', progress: -5 } as DocumentItem)).toBe(0)
  })
})
```

- [ ] **Step 3: 跑，确认失败**

Run: `cd frontend && npx vitest run src/utils/documentStatus.test.ts`
Expected: FAIL — `progressPercent is not defined`

- [ ] **Step 4: 实现**

`frontend/src/utils/documentStatus.ts` 末尾追加：

```ts
/**
 * 进度条百分比。**不做平滑、不编造中间值**——后端只在嵌入阶段逐批推进，
 * 其余阶段是台阶式跳动，如实透出即可。
 */
export function progressPercent(item: DocumentItem): number {
  // 完成即 100：迁移前建的文档 progress 是 0，不能因此显示成「已完成 0%」
  if (item.status === 'ready') return 100
  return Math.min(100, Math.max(0, item.progress))
}
```

- [ ] **Step 5: 跑，确认通过**

Run: `cd frontend && npx vitest run src/utils/documentStatus.test.ts`
Expected: 全过

- [ ] **Step 6: 改文档管理页**

`frontend/src/views/DocumentListView.vue`。**整段替换** `<script setup>` 与
`<template>`，`<style scoped>` 保留原有规则并追加下面新增的几条。

`<script setup lang="ts">` 整段：

```ts
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, onMounted, onUnmounted, ref, reactive } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { extractErrorMessage } from '@/api/client'
import {
  createUrlDocument,
  deleteDocument,
  listDocuments,
  reingestDocument,
  uploadDocument,
} from '@/api/documents'
import type { DocumentItem } from '@/types'
import {
  formatSize,
  hasInFlight,
  isInFlight,
  progressPercent,
  statusLabel,
  statusTagType,
} from '@/utils/documentStatus'

const route = useRoute()
const router = useRouter()
const kbId = route.params.kbId as string

// 文档处理要几分钟，2 秒一次完全够用，而且断线自愈（设计文档 6.1）
const POLL_INTERVAL_MS = 2000
const ACCEPT = '.pdf,.docx,.doc,.md,.txt,.markdown'

type UploadState = 'pending' | 'uploading' | 'done' | 'failed'

interface UploadEntry {
  file: File
  state: UploadState
  detail: string
}

const items = ref<DocumentItem[]>([])
const loading = ref(false)
const uploading = ref(false)
const dragging = ref(false)
const uploadEntries = ref<UploadEntry[]>([])
const selected = ref<DocumentItem[]>([])
const fileInput = ref<HTMLInputElement | null>(null)
const urlDialogVisible = ref(false)
const urlForm = reactive({ url: '', name: '' })

let timer: ReturnType<typeof setInterval> | null = null

const polling = computed(() => hasInFlight(items.value))

// 正在处理的文档不能被重试（后端会 409），所以也不允许被勾选
const selectableSelected = computed(() =>
  selected.value.filter((row) => !isInFlight(row.status)),
)

async function load(): Promise<void> {
  try {
    items.value = await listDocuments(kbId)
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  }
}

function stopPolling(): void {
  if (timer !== null) {
    clearInterval(timer)
    timer = null
  }
}

// 只在真的有文档在跑的时候轮询：所有文档都是终态时还转着，
// 就是纯粹的白白打接口
function syncPolling(): void {
  if (polling.value && timer === null) {
    timer = setInterval(load, POLL_INTERVAL_MS)
  } else if (!polling.value) {
    stopPolling()
  }
}

async function refresh(): Promise<void> {
  await load()
  syncPolling()
}

// ---- 上传 ----

function onSelectionChange(rows: DocumentItem[]): void {
  selected.value = rows
}

/** 用具名函数而不是模板内联箭头：模板里的参数类型标注很脆，
 *  换个 tsconfig 就报错，具名函数有正常的类型检查 */
function isSelectable(row: DocumentItem): boolean {
  return !isInFlight(row.status)
}

/** 逐个上传。**串行**：并发几个大文件会让 50MB 的读流把内存顶上去，
 *  而且失败时的报错会混在一起分不清是哪个文件。 */
async function uploadAll(files: File[]): Promise<void> {
  if (files.length === 0) return

  uploadEntries.value = files.map((file) => ({ file, state: 'pending', detail: '' }))
  uploading.value = true
  let failed = 0

  for (const entry of uploadEntries.value) {
    entry.state = 'uploading'
    try {
      await uploadDocument(kbId, entry.file)
      entry.state = 'done'
    } catch (error) {
      entry.state = 'failed'
      entry.detail = extractErrorMessage(error)
      failed += 1
    }
  }

  uploading.value = false
  const ok = uploadEntries.value.length - failed
  if (failed === 0) {
    ElMessage.success(`${ok} 个文件已上传，正在后台处理`)
  } else {
    ElMessage.warning(`${ok} 个成功，${failed} 个失败；失败原因见上传区下方`)
  }
  await refresh()
}

function onDrop(event: DragEvent): void {
  dragging.value = false
  void uploadAll(Array.from(event.dataTransfer?.files ?? []))
}

function onPick(event: Event): void {
  const input = event.target as HTMLInputElement
  void uploadAll(Array.from(input.files ?? []))
  // 清空，否则同一个文件再选一次不会触发 change
  input.value = ''
}

function clearUploadEntries(): void {
  uploadEntries.value = []
}

// ---- 单条操作 ----

async function submitUrl(): Promise<void> {
  if (!urlForm.url.trim()) {
    ElMessage.warning('请填写网址')
    return
  }
  try {
    await createUrlDocument(kbId, {
      url: urlForm.url.trim(),
      name: urlForm.name.trim() || null,
    })
    urlDialogVisible.value = false
    urlForm.url = ''
    urlForm.name = ''
    ElMessage.success('链接已登记，正在后台抓取')
    await refresh()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  }
}

async function reingest(item: DocumentItem): Promise<void> {
  try {
    await reingestDocument(item.id)
    ElMessage.success('已重新提交处理')
    await refresh()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  }
}

async function remove(item: DocumentItem): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定删除《${item.name}》吗？它的切片和向量会一并删除，该操作不可撤销。`,
      '删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }

  try {
    await deleteDocument(item.id)
    ElMessage.success('文档已删除')
    await refresh()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  }
}

// ---- 批量操作 ----

/** 批量重试。逐条报结果，**不吞掉失败的**——一把 Promise.all 炸掉之后
 *  用户只会看到「操作失败」，却不知道哪几个没成。 */
async function batchReingest(): Promise<void> {
  const targets = selectableSelected.value
  if (targets.length === 0) return

  const failures: string[] = []
  for (const item of targets) {
    try {
      await reingestDocument(item.id)
    } catch (error) {
      failures.push(`${item.name}：${extractErrorMessage(error)}`)
    }
  }

  const ok = targets.length - failures.length
  if (failures.length === 0) {
    ElMessage.success(`已重新提交 ${ok} 个文档`)
  } else {
    ElMessage.warning(`${ok} 个成功，${failures.length} 个失败：${failures.join('；')}`)
  }
  await refresh()
}

async function batchRemove(): Promise<void> {
  const targets = selectableSelected.value
  if (targets.length === 0) return

  try {
    await ElMessageBox.confirm(
      `确定删除选中的 ${targets.length} 个文档吗？它们的切片和向量会一并删除，该操作不可撤销。`,
      '批量删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }

  const failures: string[] = []
  for (const item of targets) {
    try {
      await deleteDocument(item.id)
    } catch (error) {
      failures.push(`${item.name}：${extractErrorMessage(error)}`)
    }
  }

  const ok = targets.length - failures.length
  if (failures.length === 0) {
    ElMessage.success(`已删除 ${ok} 个文档`)
  } else {
    ElMessage.warning(`${ok} 个成功，${failures.length} 个失败：${failures.join('；')}`)
  }
  await refresh()
}

// 失败文档的进度条要显示成红的：用户一眼看出它卡在哪一步
function progressStatus(status: DocumentItem['status']): 'success' | 'exception' | undefined {
  if (status === 'ready') return 'success'
  if (status === 'failed') return 'exception'
  return undefined
}

onMounted(refresh)
onUnmounted(stopPolling)
```

`<template>` 整段：

```vue
<template>
  <div class="doc-page">
    <div class="doc-toolbar">
      <div class="doc-title">
        <el-button link @click="router.push({ name: 'kbs' })">← 知识库</el-button>
        <h2 class="doc-heading">文档管理</h2>
      </div>
      <el-button :loading="uploading" @click="urlDialogVisible = true">添加网页链接</el-button>
    </div>

    <div
      class="doc-dropzone"
      :class="{ 'doc-dropzone--active': dragging, 'doc-dropzone--busy': uploading }"
      @click="fileInput?.click()"
      @dragover.prevent="dragging = true"
      @dragleave.prevent="dragging = false"
      @drop.prevent="onDrop"
    >
      <p class="doc-dropzone-main">
        {{ uploading ? '正在上传…' : '把文件拖到这里，或点击选择（可多选）' }}
      </p>
      <p class="doc-dropzone-hint">支持 PDF / DOCX / Markdown / TXT，单个文件不超过 50MB</p>
      <input
        ref="fileInput"
        type="file"
        multiple
        hidden
        :accept="ACCEPT"
        @change="onPick"
      />
    </div>

    <div v-if="uploadEntries.length > 0" class="doc-uploads">
      <div class="doc-uploads-head">
        <span>本次上传</span>
        <el-button link :disabled="uploading" @click="clearUploadEntries">清除</el-button>
      </div>
      <div v-for="entry in uploadEntries" :key="entry.file.name + entry.file.size" class="doc-upload-row">
        <span class="doc-upload-name">{{ entry.file.name }}</span>
        <el-tag v-if="entry.state === 'done'" type="success" size="small">已上传</el-tag>
        <el-tag v-else-if="entry.state === 'failed'" type="danger" size="small">失败</el-tag>
        <el-tag v-else-if="entry.state === 'uploading'" type="primary" size="small">上传中</el-tag>
        <el-tag v-else type="info" size="small">排队中</el-tag>
        <span v-if="entry.detail" class="doc-error">{{ entry.detail }}</span>
      </div>
    </div>

    <div v-if="selected.length > 0" class="doc-batch">
      <span>已选 {{ selected.length }} 个（可操作 {{ selectableSelected.length }} 个）</span>
      <el-button
        size="small"
        :disabled="selectableSelected.length === 0"
        @click="batchReingest"
      >
        批量重新摄取
      </el-button>
      <el-button
        size="small"
        type="danger"
        :disabled="selectableSelected.length === 0"
        @click="batchRemove"
      >
        批量删除
      </el-button>
    </div>

    <el-table
      v-loading="loading"
      :data="items"
      border
      @selection-change="onSelectionChange"
    >
      <el-table-column type="selection" width="46" :selectable="isSelectable" />
      <el-table-column prop="name" label="名称" min-width="200" show-overflow-tooltip />
      <el-table-column label="来源" width="80">
        <template #default="{ row }">
          {{ row.source_type === 'url' ? '网页' : '文件' }}
        </template>
      </el-table-column>
      <el-table-column label="大小" width="90">
        <template #default="{ row }">
          {{ row.source_type === 'url' ? '—' : formatSize(row.size_bytes) }}
        </template>
      </el-table-column>
      <el-table-column label="状态" width="100">
        <template #default="{ row }">
          <el-tag :type="statusTagType(row.status)">{{ statusLabel(row.status) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="进度" width="150">
        <template #default="{ row }">
          <el-progress
            v-if="row.status !== 'pending'"
            :percentage="progressPercent(row)"
            :status="progressStatus(row.status)"
            :stroke-width="10"
          />
          <span v-else class="doc-muted">排队中</span>
        </template>
      </el-table-column>
      <el-table-column label="切片数" width="80">
        <template #default="{ row }">
          <span v-if="row.status === 'ready'">{{ row.chunk_count }}</span>
          <span v-else class="doc-muted">—</span>
        </template>
      </el-table-column>
      <el-table-column label="失败原因" min-width="200">
        <template #default="{ row }">
          <!-- 后端写的就是中文人话，原样展示 -->
          <span v-if="row.error_message" class="doc-error">{{ row.error_message }}</span>
          <span v-else class="doc-muted">—</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="150">
        <template #default="{ row }">
          <el-button
            link
            type="primary"
            :disabled="isInFlight(row.status)"
            @click="reingest(row)"
          >
            重试
          </el-button>
          <el-button link type="danger" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>

      <template #empty>
        <el-empty description="这个知识库还没有文档" />
      </template>
    </el-table>

    <el-dialog v-model="urlDialogVisible" title="添加网页链接" width="520px">
      <el-form label-position="top" @submit.prevent="submitUrl">
        <el-form-item label="网址" required>
          <el-input v-model="urlForm.url" placeholder="https://..." />
        </el-form-item>
        <el-form-item label="显示名称">
          <el-input v-model="urlForm.name" placeholder="留空则使用网址本身" maxlength="255" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="urlDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="submitUrl">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>
```

`<style scoped>` 追加：

```css
.doc-dropzone {
  border: 1px dashed var(--el-border-color);
  border-radius: 8px;
  padding: 20px;
  text-align: center;
  cursor: pointer;
  transition: border-color 0.2s, background-color 0.2s;
  margin-bottom: 16px;
}

.doc-dropzone--active {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}

.doc-dropzone--busy {
  cursor: progress;
}

.doc-dropzone-main {
  margin: 0 0 4px;
  font-size: 14px;
}

.doc-dropzone-hint {
  margin: 0;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.doc-uploads {
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 16px;
}

.doc-uploads-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  color: var(--el-text-color-secondary);
  margin-bottom: 8px;
}

.doc-upload-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  padding: 2px 0;
}

.doc-upload-name {
  min-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.doc-batch {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
  font-size: 13px;
  color: var(--el-text-color-regular);
}
```

> `<script setup>` 里保留了原文件已有的 `POLL_INTERVAL_MS` 与轮询逻辑，
> 不要顺手改掉——那是 M2 定下的「只在有在跑文档时轮询」的行为。

- [ ] **Step 7: 类型检查与全量前端测试**

Run: `cd frontend && npm run build`
Expected: 成功（若报 TS6196 未使用变量，删掉那个 import，别加 eslint-disable）

Run: `cd frontend && npm test`
Expected: 全过

- [ ] **Step 8: 提交**

```bash
git add frontend/src/types/index.ts frontend/src/utils/documentStatus.ts frontend/src/utils/documentStatus.test.ts frontend/src/views/DocumentListView.vue
git commit -m "feat: 文档管理页拖拽上传、进度条与批量操作"
```

---

## Task 3: 问答页检索摘要

**Files:**
- Modify: `frontend/src/api/chat.ts`（`onDone` 的载荷类型）
- Modify: `frontend/src/stores/chat.ts`（记 `lastMeta`，加 `clear()`）
- Modify: `frontend/src/views/ChatView.vue`

**Interfaces:**
- Consumes: `done` 事件的载荷（M3 Task 6 的 `QaEvent("done", {...})`）
- Produces: `ChatDoneData`、`useChatStore().lastMeta`、`useChatStore().clear()`

> 设计文档第 10 节：「顶部一个下拉展示本次检索命中的切片数和耗时」。
> 数据后端已经在 `done` 事件里发全了（M3 就位），这一条纯粹是把它们显示出来。

- [ ] **Step 1: 把 done 的载荷类型补全**

`frontend/src/api/chat.ts`，把 `onDone` 那一行换成一个具名类型：

```ts
/** done 事件的载荷。字段与后端 app/services/qa.py 的 QaEvent("done", {...}) 一一对应；
 *  全部可选，因为后端将来加字段时前端不该跟着崩。 */
export interface ChatDoneData {
  request_id: string
  answer: string
  hit_count: number
  top_score?: number | null
  retrieve_ms?: number
  generate_ms?: number
  rerank_degraded?: boolean
  prompt_tokens?: number | null
  completion_tokens?: number | null
  rerank_tokens?: number | null
}
```

`StreamChatHandlers` 里改成：

```ts
  onDone: (data: ChatDoneData) => void
```

- [ ] **Step 2: store 记一份摘要**

`frontend/src/stores/chat.ts`，在 `messages` 旁边加：

```ts
  // 最近一次问答的检索摘要，给页面顶部那个下拉用。只保留最后一次——
  // 页面要的是「本次检索」，历史留在这里只会让人分不清是问的哪一次
  const lastMeta = ref<ChatDoneData | null>(null)

  function setMeta(data: ChatDoneData): void {
    lastMeta.value = data
  }

  function clear(): void {
    messages.value = []
    lastMeta.value = null
  }
```

并在 `return` 里带上 `lastMeta` / `setMeta` / `clear`，
import 区加 `import type { ChatDoneData } from '@/api/chat'`。

- [ ] **Step 3: 页面上显示**

`frontend/src/views/ChatView.vue`。

`<script setup>` 里加：

```ts
function formatMs(ms?: number): string {
  if (ms === undefined) return '—'
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(ms)}ms`
}

function handleDone(data: ChatDoneData): void {
  chat.setMeta(data)
  chat.replaceLast({ streaming: false, requestId: data.request_id })
}
```

并把 `onDone: (data) => { chat.replaceLast({...}) }` 换成 `onDone: handleDone`，
import 区加 `import type { ChatDoneData } from '@/api/chat'`。

`<template>` 的 `.chat-header` 里，`el-tag` 之后加：

```vue
      <el-popover v-if="chat.lastMeta" placement="bottom-start" trigger="hover" :width="260">
        <template #reference>
          <el-tag type="info" size="small">
            命中 {{ chat.lastMeta.hit_count }} 条 ·
            检索 {{ formatMs(chat.lastMeta.retrieve_ms) }} ·
            生成 {{ formatMs(chat.lastMeta.generate_ms) }}
          </el-tag>
        </template>
        <div class="chat-meta-detail">
          <div>重排后送入 prompt：{{ chat.lastMeta.hit_count }} 条切片</div>
          <div>最高相关度：{{ chat.lastMeta.top_score ?? '—' }}</div>
          <div>检索耗时：{{ formatMs(chat.lastMeta.retrieve_ms) }}</div>
          <div>生成耗时：{{ formatMs(chat.lastMeta.generate_ms) }}</div>
          <div>重排消耗：{{ chat.lastMeta.rerank_tokens ?? '—' }} tokens</div>
          <div>
            对话消耗：{{ chat.lastMeta.prompt_tokens ?? '—' }} +
            {{ chat.lastMeta.completion_tokens ?? '—' }} tokens
          </div>
        </div>
      </el-popover>

      <el-button link type="primary" :disabled="chat.streaming" @click="chat.clear()">
        清空对话
      </el-button>
```

`<style scoped>` 追加：

```css
.chat-meta-detail {
  font-size: 13px;
  line-height: 1.9;
  color: var(--el-text-color-regular);
}
```

- [ ] **Step 4: 类型检查与全量前端测试**

Run: `cd frontend && npm run build`
Expected: 成功

Run: `cd frontend && npm test`
Expected: 全过

- [ ] **Step 5: 提交**

```bash
git add frontend/src/api/chat.ts frontend/src/stores/chat.ts frontend/src/views/ChatView.vue
git commit -m "feat: 问答页展示检索摘要与 token 用量"
```

---

## Task 4: 用户管理页

**Files:**
- Modify: `frontend/src/types/index.ts`（用户载荷类型）
- Create: `frontend/src/api/users.ts`
- Create: `frontend/src/views/UserListView.vue`
- Modify: `frontend/src/router/index.ts`（加 `users` 路由）
- Modify: `frontend/src/views/LayoutView.vue`（菜单加入口）

**Interfaces:**
- Consumes: `GET/POST /api/users`、`PATCH /api/users/{id}`（M1 已有）
- Produces: `listUsers` / `createUser` / `updateUser`

> 后端的三条规则决定了这个页面的形状，**UI 必须提前体现它们**：
> 用户名唯一（409）、不能停用当前登录账号（400）、不能移除最后一个管理员（409）。
> 前端置灰只是提前告知，**后端仍是唯一裁判**。

- [ ] **Step 1: 加类型**

`frontend/src/types/index.ts` 末尾追加：

```ts
export interface UserCreatePayload {
  username: string
  password: string
  role: UserRole
}

/** 全部可选，只发要改的字段。后端按「键是否存在」判断意图，
 *  显式的 null 对 role / is_active 这类 NOT NULL 列无意义，别发。 */
export interface UserUpdatePayload {
  password?: string
  role?: UserRole
  is_active?: boolean
}
```

- [ ] **Step 2: 写 API 包装**

新建 `frontend/src/api/users.ts`：

```ts
import client from './client'
import type { UserCreatePayload, UserInfo, UserUpdatePayload } from '@/types'

export async function listUsers(): Promise<UserInfo[]> {
  const { data } = await client.get<UserInfo[]>('/users')
  return data
}

export async function createUser(payload: UserCreatePayload): Promise<UserInfo> {
  const { data } = await client.post<UserInfo>('/users', payload)
  return data
}

export async function updateUser(id: string, payload: UserUpdatePayload): Promise<UserInfo> {
  const { data } = await client.patch<UserInfo>(`/users/${id}`, payload)
  return data
}
```

- [ ] **Step 3: 写页面**

新建 `frontend/src/views/UserListView.vue`：

```vue
<script setup lang="ts">
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, onMounted, reactive, ref } from 'vue'

import { extractErrorMessage } from '@/api/client'
import { createUser, listUsers, updateUser } from '@/api/users'
import { useAuthStore } from '@/stores/auth'
import type { UserInfo, UserRole } from '@/types'

const auth = useAuthStore()

const users = ref<UserInfo[]>([])
const loading = ref(false)
const saving = ref(false)
const dialogVisible = ref(false)
const form = reactive<{ username: string; password: string; role: UserRole }>({
  username: '',
  password: '',
  role: 'user',
})

// 在职管理员数量：后端会拒绝「移除最后一个管理员」，前端据此提前置灰
const activeAdminCount = computed(
  () => users.value.filter((u) => u.role === 'admin' && u.is_active).length,
)

function isSelf(user: UserInfo): boolean {
  return auth.user?.id === user.id
}

/** 这名用户是「最后一个在职管理员」吗——降级或停用他都会被后端拒绝 */
function isLastAdmin(user: UserInfo): boolean {
  return user.role === 'admin' && user.is_active && activeAdminCount.value <= 1
}

function roleDisabled(user: UserInfo): boolean {
  return isSelf(user) || isLastAdmin(user)
}

function activeDisabled(user: UserInfo): boolean {
  return isSelf(user) || isLastAdmin(user)
}

async function load(): Promise<void> {
  loading.value = true
  try {
    users.value = await listUsers()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  } finally {
    loading.value = false
  }
}

function openCreate(): void {
  form.username = ''
  form.password = ''
  form.role = 'user'
  dialogVisible.value = true
}

async function submitCreate(): Promise<void> {
  saving.value = true
  try {
    await createUser({
      username: form.username.trim(),
      password: form.password,
      role: form.role,
    })
    dialogVisible.value = false
    ElMessage.success('用户已创建')
    await load()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  } finally {
    saving.value = false
  }
}

async function patch(user: UserInfo, payload: Record<string, unknown>): Promise<void> {
  try {
    await updateUser(user.id, payload)
    ElMessage.success('已保存')
    await load()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
    // 失败后重新拉一次：乐观改过的 UI 必须回到服务端的真实状态
    await load()
  }
}

/** `$event` 在模板里是 any，所以在入口收窄一次，别把 any 漏进 patch() */
function onRoleChange(user: UserInfo, value: unknown): void {
  const role = value as UserRole
  if (role === user.role) return
  void patch(user, { role })
}

function onActiveChange(user: UserInfo, value: unknown): void {
  const isActive = Boolean(value)
  if (isActive === user.is_active) return
  void patch(user, { is_active: isActive })
}

async function resetPassword(user: UserInfo): Promise<void> {
  let value: string
  try {
    const result = await ElMessageBox.prompt(
      `为「${user.username}」设置新密码（至少 8 位）`,
      '重置密码',
      { inputType: 'password', inputPattern: /^.{8,}$/, inputErrorMessage: '密码至少 8 位' },
    )
    value = result.value
  } catch {
    return
  }
  await patch(user, { password: value })
}

onMounted(load)
</script>

<template>
  <div class="user-page">
    <div class="user-toolbar">
      <h2 class="user-heading">用户管理</h2>
      <el-button type="primary" @click="openCreate">新建用户</el-button>
    </div>

    <p class="user-hint">
      角色只有「管理员」和「普通用户」两种。管理员可以建知识库、上传文档、管理用户；
      普通用户可以提问和查看知识库。停用后该账号将无法登录。
    </p>

    <el-table v-loading="loading" :data="users" border>
      <el-table-column prop="username" label="用户名" min-width="180">
        <template #default="{ row }">
          {{ row.username }}
          <el-tag v-if="isSelf(row)" size="small" type="info">当前账号</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="角色" width="160">
        <template #default="{ row }">
          <el-select
            :model-value="row.role"
            :disabled="roleDisabled(row)"
            size="small"
            @change="onRoleChange(row, $event)"
          >
            <el-option label="管理员" value="admin" />
            <el-option label="普通用户" value="user" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="140">
        <template #default="{ row }">
          <el-switch
            :model-value="row.is_active"
            :disabled="activeDisabled(row)"
            active-text="启用"
            inactive-text="停用"
            inline-prompt
            @change="onActiveChange(row, $event)"
          />
        </template>
      </el-table-column>
      <el-table-column label="创建时间" width="180">
        <template #default="{ row }">
          {{ new Date(row.created_at).toLocaleString() }}
        </template>
      </el-table-column>
      <el-table-column label="操作" width="120">
        <template #default="{ row }">
          <el-button link type="primary" @click="resetPassword(row)">重置密码</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialogVisible" title="新建用户" width="480px">
      <el-form label-position="top" @submit.prevent="submitCreate">
        <el-form-item label="用户名" required>
          <el-input v-model="form.username" placeholder="3–64 个字符" maxlength="64" />
        </el-form-item>
        <el-form-item label="初始密码" required>
          <el-input v-model="form.password" type="password" placeholder="至少 8 位" />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="form.role">
            <el-option label="普通用户" value="user" />
            <el-option label="管理员" value="admin" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.user-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.user-heading {
  margin: 0;
  font-size: 18px;
}

.user-hint {
  margin: 0 0 16px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
</style>
```

> `roleDisabled` / `activeDisabled` 都包含 `isSelf`——后端会因「不能停用当前登录账号」
> 返回 400，也会因「不能移除最后一个管理员」返回 409。**两条都必须置灰**，
> 否则用户点下去才吃报错。

- [ ] **Step 4: 挂路由与菜单**

`frontend/src/router/index.ts` 的 `children` 里，`kbs` 之后加：

```ts
        {
          path: 'users',
          name: 'users',
          component: () => import('@/views/UserListView.vue'),
          // 用户管理是管理员功能（设计文档第 10 节）
          meta: { adminOnly: true },
        },
```

`frontend/src/views/LayoutView.vue` 的 `el-menu` 里，`kbs` 之后加：

```vue
        <el-menu-item v-if="auth.isAdmin" index="users">用户</el-menu-item>
```

并在 `handleNavigate` 上方的 `activeNav` 里把 users 也算进去：

```ts
const NAV_NAMES = ['chat', 'kbs', 'users']

// 文档管理页挂在知识库下面，菜单上仍算「知识库」，否则进去后高亮会消失
const activeNav = computed(() =>
  typeof route.name === 'string' && NAV_NAMES.includes(route.name)
    ? route.name
    : route.name === 'documents'
      ? 'kbs'
      : 'chat',
)
```

> 上面是**替换** M3 里那个只判断 chat/kbs 的 `activeNav`。

- [ ] **Step 5: 类型检查与全量前端测试**

Run: `cd frontend && npm run build`
Expected: 成功

Run: `cd frontend && npm test`
Expected: 全过

- [ ] **Step 6: 提交**

```bash
git add frontend/src/types/index.ts frontend/src/api/users.ts frontend/src/views/UserListView.vue frontend/src/router/index.ts frontend/src/views/LayoutView.vue
git commit -m "feat: 用户管理页"
```

---

## Task 5: 验收与文档

**Files:**
- Modify: `docs/M1-验收与中间件清单.md`（追加 M4 一节）
- Modify: `CLAUDE.md`（**现在仍是「只有 M1 建好了」，已经严重过期**）
- Modify: `.superpowers/sdd/progress.md`

- [ ] **Step 1: 跑全量自动测试**

```bash
cd backend && .venv/Scripts/python.exe -m alembic upgrade head   # 应用 0003
cd backend && .venv/Scripts/python.exe -m pytest -q
cd frontend && npm test
cd frontend && npm run build
```

> 若本机连不上测试库，Docker-free 的子集用：
> `pytest tests/test_security.py tests/test_health.py tests/test_config.py tests/test_logging_setup.py tests/test_chunking.py tests/test_embedding.py tests/test_parsers_docx.py tests/test_parsers_pdf.py tests/test_parsers_text.py tests/test_parsers_url.py tests/test_rerank.py tests/test_retrieval.py tests/test_think_filter.py tests/test_prompt.py tests/test_chat_client.py tests/test_qa.py tests/test_storage_objects.py -q`

- [ ] **Step 2: 人工走一遍主流程**

验收标准是设计文档第 15 节那句：**非技术人员能独立完成上传到提问的全流程。**

- [ ] 管理员登录 → 建一个知识库 → 进文档管理 → **拖 2 个文件进去**
- [ ] 上传区显示逐条状态；列表里进度条从「解析中」一路走到「已完成 100%」
- [ ] 勾选两个文档 → 批量重新摄取 → 两条都重新处理
- [ ] 制造一个失败文档（传一个扫描版 PDF）→ 进度条变红、失败原因可读、点「重试」
- [ ] 进用户管理 → 新建一个普通用户 → 用该账号登录 → **看不到「用户」菜单**，且直接访问 `/users` 被弹回问答页
- [ ] 用管理员把该用户停用 → 该用户登录失败
- [ ] 问答页提问 → 顶部下拉显示命中条数与耗时

- [ ] **Step 3: 记录**

在 `docs/M1-验收与中间件清单.md` 末尾追加「七、M4 验收」：日期、对哪台机器、
哪几项通过、**哪几项没通过及原因**。

`CLAUDE.md` 的「What this is」一节目前写着「Only M1 (skeleton) is built」，
**必须改**：M2 摄取、M3 问答、M4 前端完整都已建成。同时把新增的关键约定补进去
（`progress` 字段的含义、批量操作是前端循环、用户管理的两条后端保护）。

`.superpowers/sdd/progress.md` 追加 M4 的逐任务记录。

- [ ] **Step 4: 提交**

```bash
git add docs/M1-验收与中间件清单.md CLAUDE.md
git commit -m "docs: M4 验收记录与 CLAUDE.md 更新"
```
