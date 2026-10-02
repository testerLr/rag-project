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
