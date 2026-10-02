import { defineStore } from 'pinia'
import { ref } from 'vue'

import type { ChatDoneData } from '@/api/chat'
import type { ChatMessage } from '@/types'

export const useChatStore = defineStore('chat', () => {
  const messages = ref<ChatMessage[]>([])
  const streaming = ref(false)
  // 最近一次问答的检索摘要，给页面顶部那个下拉用。只留最后一次——
  // 页面要的是「本次检索」，留历史只会让人分不清是哪一次
  const lastMeta = ref<ChatDoneData | null>(null)

  function setMeta(data: ChatDoneData | null): void {
    lastMeta.value = data
  }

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
    lastMeta.value = null
  }

  return { messages, streaming, lastMeta, setMeta, append, replaceLast, appendToLast, reset }
})
