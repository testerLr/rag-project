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
      redirect: { name: 'kbs' },
      children: [
        {
          path: 'kbs',
          name: 'kbs',
          component: () => import('@/views/KnowledgeBaseListView.vue'),
        },
      ],
    },
    {
      path: '/:pathMatch(.*)*',
      redirect: { name: 'kbs' },
    },
  ],
})

router.beforeEach(async (to) => {
  const isPublic = to.meta.public === true
  const hasToken = localStorage.getItem(TOKEN_KEY) !== null

  if (isPublic) {
    return hasToken ? { name: 'kbs' } : true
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
  return true
})

export default router
