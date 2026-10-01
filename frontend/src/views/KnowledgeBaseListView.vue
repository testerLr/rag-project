<script setup lang="ts">
import { ElMessage, ElMessageBox } from 'element-plus'
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'

import { extractErrorMessage } from '@/api/client'
import {
  createKnowledgeBase,
  deleteKnowledgeBase,
  listKnowledgeBases,
  updateKnowledgeBase,
} from '@/api/knowledgeBase'
import { useAuthStore } from '@/stores/auth'
import type { KnowledgeBase } from '@/types'

const auth = useAuthStore()
const router = useRouter()

function openDocuments(item: KnowledgeBase): void {
  router.push({ name: 'documents', params: { kbId: item.id } })
}

const items = ref<KnowledgeBase[]>([])
const loading = ref(false)
const saving = ref(false)

const dialogVisible = ref(false)
const editingId = ref<string | null>(null)
const form = reactive({ name: '', description: '' })

async function load(): Promise<void> {
  loading.value = true
  try {
    items.value = await listKnowledgeBases()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  } finally {
    loading.value = false
  }
}

function openCreate(): void {
  editingId.value = null
  form.name = ''
  form.description = ''
  dialogVisible.value = true
}

function openEdit(item: KnowledgeBase): void {
  editingId.value = item.id
  form.name = item.name
  form.description = item.description ?? ''
  dialogVisible.value = true
}

async function submit(): Promise<void> {
  if (!form.name.trim()) {
    ElMessage.warning('知识库名称不能为空')
    return
  }

  saving.value = true
  try {
    const payload = { name: form.name.trim(), description: form.description.trim() || null }
    if (editingId.value === null) {
      await createKnowledgeBase(payload)
      ElMessage.success('知识库创建成功')
    } else {
      await updateKnowledgeBase(editingId.value, payload)
      ElMessage.success('知识库已更新')
    }
    dialogVisible.value = false
    await load()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  } finally {
    saving.value = false
  }
}

async function remove(item: KnowledgeBase): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定删除知识库「${item.name}」吗？该操作不可撤销。`,
      '删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }

  try {
    await deleteKnowledgeBase(item.id)
    ElMessage.success('知识库已删除')
    await load()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  }
}

onMounted(load)
</script>

<template>
  <div class="kb-page">
    <div class="kb-toolbar">
      <h2 class="kb-heading">知识库</h2>
      <!-- 只有管理员能建库；普通用户看得到列表但没有这个按钮 -->
      <el-button v-if="auth.isAdmin" type="primary" @click="openCreate">
        新建知识库
      </el-button>
    </div>

    <el-table v-loading="loading" :data="items" border>
      <el-table-column prop="name" label="名称" min-width="160" />
      <el-table-column prop="description" label="描述" min-width="240">
        <template #default="{ row }">
          <span v-if="row.description">{{ row.description }}</span>
          <span v-else class="kb-muted">—</span>
        </template>
      </el-table-column>
      <el-table-column prop="embedding_model" label="嵌入模型" width="180" />
      <el-table-column prop="embedding_dim" label="维度" width="90" />
      <el-table-column label="创建时间" width="180">
        <template #default="{ row }">
          {{ new Date(row.created_at).toLocaleString('zh-CN') }}
        </template>
      </el-table-column>
      <el-table-column v-if="auth.isAdmin" label="操作" width="220">
        <template #default="{ row }">
          <el-button link type="primary" @click="openDocuments(row)">文档</el-button>
          <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
          <el-button link type="danger" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>

      <template #empty>
        <el-empty description="还没有知识库" />
      </template>
    </el-table>

    <el-dialog
      v-model="dialogVisible"
      :title="editingId === null ? '新建知识库' : '编辑知识库'"
      width="480px"
    >
      <el-form label-position="top" @submit.prevent="submit">
        <el-form-item label="名称" required>
          <el-input v-model="form.name" placeholder="例如：产品文档" maxlength="128" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input
            v-model="form.description"
            type="textarea"
            :rows="3"
            placeholder="选填"
            maxlength="2000"
          />
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.kb-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}

.kb-heading {
  margin: 0;
  font-size: 18px;
}

.kb-muted {
  color: var(--el-text-color-placeholder);
}
</style>
