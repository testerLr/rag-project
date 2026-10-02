<script setup lang="ts">
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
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
  selectableDocuments,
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
// 只用到 clearSelection，按结构类型标注即可，不必引 Element Plus 的实例类型
const tableRef = ref<{ clearSelection: () => void } | null>(null)
const urlDialogVisible = ref(false)
const urlForm = reactive({ url: '', name: '' })

let timer: ReturnType<typeof setInterval> | null = null

const polling = computed(() => hasInFlight(items.value))

// 正在处理的文档不允许被勾选。重试会被后端 409 挡下；删除虽然后端允许，
// 但删一条正在摄取的文档会和 worker 抢——事务里刚删掉行，worker 那边还在写切片。
// 这是保守选择，不是后端的要求
const selectableSelected = computed(() => selectableDocuments(selected.value))

async function load(): Promise<void> {
  try {
    items.value = await listDocuments(kbId)
    // 表格按 row-key 记住的是勾选状态，但 `selected` 持有的是**旧对象**。
    // 不重映射的话它读到的是过期的 status（比如某行已经开始处理了却还显示可操作），
    // 而且被删掉的行会一直留在里面。按 id 换成新数组里的对象。
    selected.value = selected.value
      .map((row) => items.value.find((item) => item.id === row.id))
      .filter((row): row is DocumentItem => row !== undefined)
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  }
}

/** 批量操作后清掉勾选。不清的话按钮还在，再点一次会把刚排队的文档重复投递
 *  （PENDING 不在后端的「处理中」集合里，第二次不会 409） */
function clearSelection(): void {
  tableRef.value?.clearSelection()
  selected.value = []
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

// 用具名函数而不是模板内联箭头：模板里的参数类型标注很脆，
// 换个 tsconfig 就报错，具名函数有正常的类型检查
function isSelectable(row: DocumentItem): boolean {
  return !isInFlight(row.status)
}

/** 逐个上传。**串行**：并发几个大文件会让 50MB 的读流把内存顶上去，
 *  而且失败时的报错会混在一起分不清是哪个文件。 */
async function uploadAll(files: File[]): Promise<void> {
  if (files.length === 0) return
  if (uploading.value) {
    // 上一批还在传。这里不排队也不并发：并发两批会让 uploadEntries 被整体替换，
    // 第一批的循环还在改一个已经不在渲染里的旧数组，进度列表互相覆盖、
    // uploading 也会被前一批提前置回 false
    ElMessage.warning('还有文件在上传，请等这批结束后再选')
    return
  }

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
  clearSelection()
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
  clearSelection()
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
</script>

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
      <input ref="fileInput" type="file" multiple hidden :accept="ACCEPT" @change="onPick" />
    </div>

    <div v-if="uploadEntries.length > 0" class="doc-uploads">
      <div class="doc-uploads-head">
        <span>本次上传</span>
        <el-button link :disabled="uploading" @click="clearUploadEntries">清除</el-button>
      </div>
      <div
        v-for="entry in uploadEntries"
        :key="entry.file.name + entry.file.size"
        class="doc-upload-row"
      >
        <span class="doc-upload-name">{{ entry.file.name }}</span>
        <el-tag v-if="entry.state === 'done'" type="success" size="small">已上传</el-tag>
        <el-tag v-else-if="entry.state === 'failed'" type="danger" size="small">失败</el-tag>
        <el-tag v-else-if="entry.state === 'uploading'" type="primary" size="small">上传中</el-tag>
        <el-tag v-else type="info" size="small">排队中</el-tag>
        <span v-if="entry.detail" class="doc-error">{{ entry.detail }}</span>
      </div>
    </div>

    <div v-if="selected.length > 0" class="doc-batch">
      <span>
        已选 {{ selected.length }} 个<template v-if="selected.length > selectableSelected.length">
          ，其中 {{ selected.length - selectableSelected.length }} 个正在处理、暂不可操作</template
        >
      </span>
      <el-button size="small" :disabled="selectableSelected.length === 0" @click="batchReingest">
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

    <!-- row-key + reserve-selection 是必须的：轮询每 2 秒整体替换 items，
         Element Plus 在数据数组换引用时会 clearSelection()，勾选会被清空——
         而「刚上传完还在处理时批量操作」正是这个功能存在的理由。
         row-key 让表格按 id 记住勾选，reserve-selection 才生效。 -->
    <el-table
      v-loading="loading"
      ref="tableRef"
      :data="items"
      border
      row-key="id"
      @selection-change="onSelectionChange"
    >
      <el-table-column
        type="selection"
        width="46"
        :reserve-selection="true"
        :selectable="isSelectable"
      />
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
          <el-button link type="primary" :disabled="isInFlight(row.status)" @click="reingest(row)">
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
          <el-input v-model="urlForm.url" placeholder="https://..." maxlength="2048" />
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

<style scoped>
.doc-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.doc-title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.doc-heading {
  margin: 0;
  font-size: 18px;
}

.doc-dropzone {
  border: 1px dashed var(--el-border-color);
  border-radius: 8px;
  padding: 20px;
  text-align: center;
  cursor: pointer;
  transition:
    border-color 0.2s,
    background-color 0.2s;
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

.doc-muted {
  color: var(--el-text-color-placeholder);
}

.doc-error {
  color: var(--el-color-danger);
  font-size: 13px;
}
</style>
