<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { computed, onMounted, onUnmounted, ref } from 'vue'

import { extractErrorMessage } from '@/api/client'
import { streamChat } from '@/api/chat'
import type { ChatDoneData } from '@/api/chat'
import { listKnowledgeBases } from '@/api/knowledgeBase'
import { useChatStore } from '@/stores/chat'
import type { KnowledgeBase } from '@/types'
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
  // 清掉上一次的摘要：不清的话新问题还在生成时，顶部显示的是**上一次**的
  // 命中数与耗时，「本次检索」这个说法就撒谎了
  chat.setMeta(null)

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
        onDone: handleDone,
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

function formatMs(ms?: number): string {
  if (ms === undefined) return '—'
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(ms)}ms`
}

function handleDone(data: ChatDoneData): void {
  chat.setMeta(data)
  chat.replaceLast({ streaming: false, requestId: data.request_id })
}

function onEnter(event: KeyboardEvent): void {
  // 中文输入法组词时按回车是「选词」而不是「发送」。不挡住的话，
  // 用户还没选完字就把半句话发出去了。keyCode 229 是老输入法的兜底信号
  if (event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  void send()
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

      <el-popover v-if="chat.lastMeta" placement="bottom-start" trigger="hover" :width="260">
        <template #reference>
          <el-tag type="info" size="small">
            命中 {{ chat.lastMeta.hit_count }} 条 · 检索
            {{ formatMs(chat.lastMeta.retrieve_ms) }} · 生成
            {{ formatMs(chat.lastMeta.generate_ms) }}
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

      <el-button link type="primary" :disabled="chat.streaming" @click="chat.reset()">
        清空对话
      </el-button>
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
        @keydown.enter.exact="onEnter"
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

.chat-meta-detail {
  font-size: 13px;
  line-height: 1.9;
  color: var(--el-text-color-regular);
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
