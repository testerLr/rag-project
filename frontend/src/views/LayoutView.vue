<script setup lang="ts">
import { ElMessageBox } from 'element-plus'
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const roleLabel = computed(() => (auth.isAdmin ? '管理员' : '普通用户'))

const NAV_NAMES = ['chat', 'kbs', 'users']

// 文档管理页挂在知识库下面，菜单上仍算「知识库」，否则进去后高亮会消失
const activeNav = computed(() =>
  typeof route.name === 'string' && NAV_NAMES.includes(route.name)
    ? route.name
    : route.name === 'documents'
      ? 'kbs'
      : 'chat',
)

function handleNavigate(name: string): void {
  void router.push({ name })
}

async function handleLogout(): Promise<void> {
  try {
    await ElMessageBox.confirm('确定要退出登录吗？', '提示', { type: 'warning' })
  } catch {
    return
  }
  auth.logout()
  await router.push({ name: 'login' })
}
</script>

<template>
  <el-container class="layout">
    <el-header class="layout-header">
      <span class="layout-brand">RAG 知识库平台</span>

      <el-menu
        class="layout-nav"
        mode="horizontal"
        :default-active="activeNav"
        :ellipsis="false"
        @select="handleNavigate"
      >
        <el-menu-item index="chat">问答</el-menu-item>
        <el-menu-item index="kbs">知识库</el-menu-item>
        <el-menu-item v-if="auth.isAdmin" index="users">用户</el-menu-item>
      </el-menu>

      <div class="layout-user">
        <el-tag :type="auth.isAdmin ? 'success' : 'info'" size="small">
          {{ roleLabel }}
        </el-tag>
        <span class="layout-username">{{ auth.user?.username }}</span>
        <el-button link type="primary" @click="handleLogout">退出登录</el-button>
      </div>
    </el-header>

    <el-main>
      <router-view />
    </el-main>
  </el-container>
</template>

<style scoped>
.layout {
  min-height: 100vh;
}

.layout-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--el-border-color-light);
  background: #fff;
}

.layout-brand {
  font-size: 16px;
  font-weight: 600;
}

.layout-nav {
  flex: 1;
  margin-left: 24px;
  border-bottom: none;
}

.layout-user {
  display: flex;
  align-items: center;
  gap: 12px;
}

.layout-username {
  color: var(--el-text-color-regular);
}
</style>
