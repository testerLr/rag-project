<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { onMounted, ref } from 'vue'

import { extractErrorMessage } from '@/api/client'
import { listKnowledgeBases } from '@/api/knowledgeBase'
import type { KnowledgeBase } from '@/types'

const items = ref<KnowledgeBase[]>([])
const loading = ref(false)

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

onMounted(load)
</script>

<template>
  <div class="kb-page">
    <h2 class="kb-heading">知识库</h2>

    <el-table v-loading="loading" :data="items" border>
      <el-table-column prop="name" label="名称" min-width="160" />
      <el-table-column prop="embedding_model" label="嵌入模型" width="180" />
      <el-table-column prop="embedding_dim" label="维度" width="90" />

      <template #empty>
        <el-empty description="还没有知识库" />
      </template>
    </el-table>
  </div>
</template>

<style scoped>
.kb-heading {
  margin: 0 0 16px;
  font-size: 18px;
}
</style>
