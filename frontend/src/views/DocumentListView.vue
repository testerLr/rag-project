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
  statusLabel,
  statusTagType,
} from '@/utils/documentStatus'

const route = useRoute()
const router = useRouter()
const kbId = route.params.kbId as string

// 文档处理要几分钟，2 秒一次完全够用，而且断线自愈（设计文档 6.1）
const POLL_INTERVAL_MS = 2000

const items = ref<DocumentItem[]>([])
const loading = ref(false)
const uploading = ref(false)
const urlDialogVisible = ref(false)
const urlForm = reactive({ url: '', name: '' })

let timer: ReturnType<typeof setInterval> | null = null

const polling = computed(() => hasInFlight(items.value))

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

async function doUpload(file: File): Promise<void> {
  uploading.value = true
  try {
    await uploadDocument(kbId, file)
    ElMessage.success(`《${file.name}》已上传，正在后台处理`)
    await refresh()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  } finally {
    uploading.value = false
  }
  return undefined
}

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
      <div>
        <el-button :loading="uploading" @click="urlDialogVisible = true">
          添加网页链接
        </el-button>
        <el-upload
          :show-file-list="false"
          :auto-upload="true"
          :http-request="(options: any) => doUpload(options.file)"
        >
          <el-button type="primary" :loading="uploading">上传文档</el-button>
        </el-upload>
      </div>
    </div>

    <p class="doc-hint">
      支持 PDF / DOCX / Markdown / TXT，单个文件不超过 50MB。上传后会立刻出现在列表里，
      处理进度自动刷新。
    </p>

    <el-table v-loading="loading" :data="items" border>
      <el-table-column prop="name" label="名称" min-width="220" show-overflow-tooltip />
      <el-table-column label="来源" width="90">
        <template #default="{ row }">
          {{ row.source_type === 'url' ? '网页' : '文件' }}
        </template>
      </el-table-column>
      <el-table-column label="大小" width="100">
        <template #default="{ row }">
          {{ row.source_type === 'url' ? '—' : formatSize(row.size_bytes) }}
        </template>
      </el-table-column>
      <el-table-column label="状态" width="120">
        <template #default="{ row }">
          <el-tag :type="statusTagType(row.status)">{{ statusLabel(row.status) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="切片数" width="90">
        <template #default="{ row }">
          <span v-if="row.status === 'ready'">{{ row.chunk_count }}</span>
          <span v-else class="doc-muted">—</span>
        </template>
      </el-table-column>
      <el-table-column label="失败原因" min-width="240">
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
            重新摄取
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

.doc-hint {
  margin: 0 0 16px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}

.doc-muted {
  color: var(--el-text-color-placeholder);
}

.doc-error {
  color: var(--el-color-danger);
  font-size: 13px;
}
</style>
