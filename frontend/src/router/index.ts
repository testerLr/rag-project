import { createRouter, createWebHistory } from 'vue-router'

import { TOKEN_KEY } from '@/api/client'
import { useAuthStore } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true },
    },
    {
      path: '/',
      component: () => import('@/views/LayoutView.vue'),
      redirect: { name: 'chat' },
      children: [
        {
          path: 'chat',
          name: 'chat',
          component: () => import('@/views/ChatView.vue'),
        },
        {
          path: 'kbs',
          name: 'kbs',
          component: () => import('@/views/KnowledgeBaseListView.vue'),
        },
        {
          path: 'kbs/:kbId/documents',
          name: 'documents',
          component: () => import('@/views/DocumentListView.vue'),
          // 文档管理是管理员功能（设计文档第 10 节）
          meta: { adminOnly: true },
        },
        {
          path: 'users',
          name: 'users',
          component: () => import('@/views/UserListView.vue'),
          // 用户管理是管理员功能（设计文档第 10 节）
          meta: { adminOnly: true },
        },
      ],
    },
    {
      path: '/:pathMatch(.*)*',
      redirect: { name: 'chat' },
    },
  ],
})

router.beforeEach(async (to) => {
  const isPublic = to.meta.public === true
  const hasToken = localStorage.getItem(TOKEN_KEY) !== null

  if (isPublic) {
    return hasToken ? { name: 'chat' } : true
  }

  if (!hasToken) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }

  const auth = useAuthStore()
  if (auth.user === null) {
    // 刷新页面后内存里的用户信息没了，但 token 还在，需要重新拉一次
    try {
      await auth.fetchMe()
    } catch {
      auth.logout()
      return { name: 'login' }
    }
  }

  // 必须在 fetchMe 之后判：刷新页面时 store 是空的，此时 isAdmin 恒为 false，
  // 会把管理员也挡在外面
  if (to.meta.adminOnly === true && !auth.isAdmin) {
    return { name: 'kbs' }
  }
  return true
})

export default router
