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
