<script setup lang="ts">
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, onMounted, reactive, ref } from 'vue'

import { extractErrorMessage } from '@/api/client'
import { createUser, listUsers, updateUser } from '@/api/users'
import { useAuthStore } from '@/stores/auth'
import type { UserInfo, UserRole, UserUpdatePayload } from '@/types'

const auth = useAuthStore()

const users = ref<UserInfo[]>([])
const loading = ref(false)
const saving = ref(false)
const dialogVisible = ref(false)
const form = reactive<{ username: string; password: string; role: UserRole }>({
  username: '',
  password: '',
  role: 'user',
})

// 在职管理员数量：后端会拒绝「移除最后一个管理员」，前端据此提前置灰
const activeAdminCount = computed(
  () => users.value.filter((u) => u.role === 'admin' && u.is_active).length,
)

function isSelf(user: UserInfo): boolean {
  return auth.user?.id === user.id
}

/** 这名用户是「最后一个在职管理员」吗——降级或停用他都会被后端拒绝 */
function isLastAdmin(user: UserInfo): boolean {
  return user.role === 'admin' && user.is_active && activeAdminCount.value <= 1
}

function roleDisabled(user: UserInfo): boolean {
  return isSelf(user) || isLastAdmin(user)
}

function activeDisabled(user: UserInfo): boolean {
  return isSelf(user) || isLastAdmin(user)
}

async function load(): Promise<void> {
  loading.value = true
  try {
    users.value = await listUsers()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  } finally {
    loading.value = false
  }
}

function openCreate(): void {
  form.username = ''
  form.password = ''
  form.role = 'user'
  dialogVisible.value = true
}

async function submitCreate(): Promise<void> {
  // 前端先校验，且规则与后端 app/schemas/user.py 对齐。
  // **不校验的话用户看到的是 pydantic 的英文**（"String should have at least
  // 3 characters"）——后端 422 的 detail[0].msg 会被 extractDetail 原样展示。
  // 这不是给后端脸色看：后端仍是唯一裁判，这里只是把话说明白。
  const username = form.username.trim()
  if (username.length < 3 || username.length > 64) {
    ElMessage.warning('用户名需要 3–64 个字符')
    return
  }
  if (form.password.length < 8 || form.password.length > 128) {
    ElMessage.warning('密码需要 8–128 位')
    return
  }

  saving.value = true
  try {
    await createUser({
      username,
      password: form.password,
      role: form.role,
    })
    dialogVisible.value = false
    ElMessage.success('用户已创建')
    await load()
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
  } finally {
    saving.value = false
  }
}

async function patch(user: UserInfo, payload: UserUpdatePayload): Promise<void> {
  try {
    // 后端返回改后的用户，直接替换那一行——省掉一次全量重拉和随之而来的转圈
    const updated = await updateUser(user.id, payload)
    users.value = users.value.map((u) => (u.id === updated.id ? updated : u))
    ElMessage.success('已保存')
  } catch (error) {
    ElMessage.error(extractErrorMessage(error))
    // 失败时重拉：控件绑的是服务端的值，但列表本身可能已经过期
    await load()
  }
}

/** `$event` 在模板里是 any，所以在入口收窄一次，别把 any 漏进 patch() */
function onRoleChange(user: UserInfo, value: unknown): void {
  const role = value as UserRole
  if (role === user.role) return
  void patch(user, { role })
}

function onActiveChange(user: UserInfo, value: unknown): void {
  const isActive = Boolean(value)
  if (isActive === user.is_active) return
  void patch(user, { is_active: isActive })
}

async function resetPassword(user: UserInfo): Promise<void> {
  let value: string
  try {
    const result = await ElMessageBox.prompt(
      `为「${user.username}」设置新密码（至少 8 位）`,
      '重置密码',
      { inputType: 'password', inputPattern: /^.{8,}$/, inputErrorMessage: '密码至少 8 位' },
    )
    value = result.value
  } catch {
    return
  }
  await patch(user, { password: value })
}

onMounted(load)
</script>

<template>
  <div class="user-page">
    <div class="user-toolbar">
      <h2 class="user-heading">用户管理</h2>
      <el-button type="primary" @click="openCreate">新建用户</el-button>
    </div>

    <p class="user-hint">
      角色只有「管理员」和「普通用户」两种。管理员可以建知识库、上传文档、管理用户；
      普通用户可以提问和查看知识库。停用后该账号将无法登录。
    </p>

    <el-table v-loading="loading" :data="users" border>
      <el-table-column prop="username" label="用户名" min-width="180">
        <template #default="{ row }">
          {{ row.username }}
          <el-tag v-if="isSelf(row)" size="small" type="info">当前账号</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="角色" width="160">
        <template #default="{ row }">
          <el-select
            :model-value="row.role"
            :disabled="roleDisabled(row)"
            size="small"
            @change="onRoleChange(row, $event)"
          >
            <el-option label="管理员" value="admin" />
            <el-option label="普通用户" value="user" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="140">
        <template #default="{ row }">
          <el-switch
            :model-value="row.is_active"
            :disabled="activeDisabled(row)"
            active-text="启用"
            inactive-text="停用"
            inline-prompt
            @change="onActiveChange(row, $event)"
          />
        </template>
      </el-table-column>
      <el-table-column label="创建时间" width="180">
        <template #default="{ row }">
          {{ new Date(row.created_at).toLocaleString() }}
        </template>
      </el-table-column>
      <el-table-column label="操作" width="120">
        <template #default="{ row }">
          <el-button link type="primary" @click="resetPassword(row)">重置密码</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialogVisible" title="新建用户" width="480px">
      <el-form label-position="top" @submit.prevent="submitCreate">
        <el-form-item label="用户名" required>
          <el-input v-model="form.username" placeholder="3–64 个字符" maxlength="64" />
        </el-form-item>
        <el-form-item label="初始密码" required>
          <el-input v-model="form.password" type="password" placeholder="至少 8 位" />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="form.role">
            <el-option label="普通用户" value="user" />
            <el-option label="管理员" value="admin" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.user-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.user-heading {
  margin: 0;
  font-size: 18px;
}

.user-hint {
  margin: 0 0 16px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
</style>
