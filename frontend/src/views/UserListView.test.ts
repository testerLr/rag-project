import { mount } from '@vue/test-utils'
import ElementPlus, { ElSelect } from 'element-plus'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useAuthStore } from '@/stores/auth'
import type { UserInfo } from '@/types'
import UserListView from './UserListView.vue'

vi.mock('@/api/users', () => ({
  listUsers: vi.fn(),
  createUser: vi.fn(),
  updateUser: vi.fn(),
}))

import { createUser, listUsers, updateUser } from '@/api/users'

function user(id: string, role: 'admin' | 'user', isActive = true): UserInfo {
  return {
    id,
    username: `u-${id}`,
    role,
    is_active: isActive,
    created_at: '2026-10-01T00:00:00+00:00',
  }
}

async function mountPage(users: UserInfo[], me: UserInfo) {
  vi.mocked(listUsers).mockResolvedValue(users)
  const pinia = createPinia()
  setActivePinia(pinia)
  useAuthStore().user = me

  const wrapper = mount(UserListView, { global: { plugins: [ElementPlus, pinia] } })
  await vi.waitFor(() => expect(wrapper.findAll('.el-table__row').length).toBe(users.length))
  return wrapper
}

/**
 * 每一行「角色」列里的选择器。
 *
 * **注意选择器**：Element Plus 的 `.el-select` 根元素不带 `is-disabled`，
 * 禁用态在内层的 `.el-select__wrapper` 上。断言错地方会得到「禁用没生效」的假信号。
 * 行的顺序与传入的 users 一致。
 */
function roleSelects(wrapper: Awaited<ReturnType<typeof mountPage>>) {
  return wrapper.findAll('.el-table__row .el-select__wrapper')
}

/** el-switch 则相反，禁用态就在根元素的 is-disabled 类上 */
function activeSwitches(wrapper: Awaited<ReturnType<typeof mountPage>>) {
  return wrapper.findAll('.el-table__row .el-switch')
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('UserListView', () => {
  it('最后一个在职管理员那一行被置灰', async () => {
    const me = user('1', 'admin')
    const wrapper = await mountPage([me], me)

    // 同一行同时命中「最后一个管理员」和「不能停用自己」，两个控件都该禁用
    expect(roleSelects(wrapper)[0].classes()).toContain('is-disabled')
    expect(activeSwitches(wrapper)[0].classes()).toContain('is-disabled')
  })

  it('还有别的管理员时，非本人的行可以改角色', async () => {
    const me = user('1', 'admin')
    const other = user('2', 'admin')
    const wrapper = await mountPage([me, other], me)

    // 第 1 行是自己 → 禁用；第 2 行不是自己也不是最后一个管理员 → 可改
    expect(roleSelects(wrapper)[0].classes()).toContain('is-disabled')
    expect(roleSelects(wrapper)[1].classes()).not.toContain('is-disabled')
  })

  it('普通用户行可以启停用', async () => {
    const me = user('1', 'admin')
    const other = user('2', 'user')
    const wrapper = await mountPage([me, other], me)

    expect(activeSwitches(wrapper)[1].classes()).not.toContain('is-disabled')
  })

  it('用户名过短时不发请求，直接给中文提示', async () => {
    const me = user('1', 'admin')
    const wrapper = await mountPage([me], me)

    await wrapper.find('.user-toolbar button').trigger('click')
    const inputs = wrapper.findAll('.el-dialog input')
    await inputs[0].setValue('ab') // 少于 3 个字符
    await inputs[1].setValue('password123')
    await wrapper.find('.el-dialog__footer button.el-button--primary').trigger('click')

    await vi.waitFor(() => expect(wrapper.find('.el-dialog__footer button').exists()).toBe(true))
    expect(createUser).not.toHaveBeenCalled()
  })

  it('密码过短时不发请求', async () => {
    const me = user('1', 'admin')
    const wrapper = await mountPage([me], me)

    await wrapper.find('.user-toolbar button').trigger('click')
    const inputs = wrapper.findAll('.el-dialog input')
    await inputs[0].setValue('zhangsan')
    await inputs[1].setValue('short')
    await wrapper.find('.el-dialog__footer button.el-button--primary').trigger('click')

    expect(createUser).not.toHaveBeenCalled()
  })

  it('校验通过时按填写的值发请求，用户名去掉首尾空格', async () => {
    const me = user('1', 'admin')
    vi.mocked(createUser).mockResolvedValue(user('9', 'user'))
    const wrapper = await mountPage([me], me)

    await wrapper.find('.user-toolbar button').trigger('click')
    const inputs = wrapper.findAll('.el-dialog input')
    await inputs[0].setValue('  zhangsan  ')
    await inputs[1].setValue('password123')
    await wrapper.find('.el-dialog__footer button.el-button--primary').trigger('click')

    await vi.waitFor(() => expect(createUser).toHaveBeenCalled())
    expect(createUser).toHaveBeenCalledWith({
      username: 'zhangsan',
      password: 'password123',
      role: 'user',
    })
  })

  it('改角色时把新角色发给后端', async () => {
    const me = user('1', 'admin')
    const other = user('2', 'user')
    vi.mocked(updateUser).mockResolvedValue({ ...other, role: 'admin' })
    const wrapper = await mountPage([me, other], me)

    wrapper.findAllComponents(ElSelect)[1].vm.$emit('change', 'admin')

    await vi.waitFor(() => expect(updateUser).toHaveBeenCalled())
    expect(updateUser).toHaveBeenCalledWith('2', { role: 'admin' })
  })

  it('后端拒绝时把中文原因弹出来', async () => {
    const me = user('1', 'admin')
    const other = user('2', 'user')
    vi.mocked(updateUser).mockRejectedValue(new Error('boom'))
    const wrapper = await mountPage([me, other], me)

    wrapper.findAllComponents(ElSelect)[1].vm.$emit('change', 'admin')

    await vi.waitFor(() => expect(updateUser).toHaveBeenCalled())
    // 失败后必须重拉，让控件回到服务端的真实状态
    await vi.waitFor(() => expect(listUsers).toHaveBeenCalledTimes(2))
  })
})
