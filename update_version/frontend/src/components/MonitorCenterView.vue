<script setup lang="ts">
/**
 * 监控中心：把后端已实现但前端从未接线的能力集中到一个入口。
 *
 * 此前 /alerts/*、/community/*、/notifications/*、/audit/*、/llm/usage
 * 五组接口在 UI 里全部不可达 —— 后端有完整实现（规则类型、触发记录、
 * 热榜、渠道、审计统计、token 用量），用户却只能靠 curl 才能用到，
 * 等于这些能力对使用者不存在。这里按「出问题时最需要先看什么」排序：
 * 告警 → 通知 → 审计 → 用量 → 社区。
 */
import { ref, onMounted, h } from 'vue'
import {
  NCard, NButton, NSpace, NText, NTag, NDataTable, NEmpty, NSpin, NAlert,
  NInput, NInputNumber, NSelect, NPopconfirm, NModal, NFormItem, NGrid, NGi, NStatistic,
} from 'naive-ui'
import { v2Http } from '../api/hotAnalysis'
import { extractErrorMessage } from '../utils/formatters'
import { useAccount } from '../composables/useAccount'

// 复用全局账号状态：告警规则端点要求显式 user_id，但身份只能来自会话
const { currentUser, refresh: refreshAccount } = useAccount()

const emit = defineEmits<{ (e: 'back'): void }>()

/** 后端审计用 Unix 秒；兼容已是字符串的情况 */
function formatTs(v: string | number | undefined): string {
  if (v === undefined || v === null || v === '') return '-'
  const n = typeof v === 'number' ? v : Number(v)
  if (!Number.isFinite(n) || n <= 0) return String(v)
  const d = new Date(n * 1000)
  const p = (x: number) => String(x).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

const loading = ref(false)
const error = ref<string | null>(null)
const notice = ref<string | null>(null)

// ---- 告警 ----
interface RuleType { type: string; description: string; available: boolean }
interface AlertRule {
  id: number; name: string; rule_type: string
  params?: Record<string, unknown>; enabled: boolean
  cooldown_minutes?: number; created_at?: string
}
interface AlertTrigger {
  id: number; rule_id: number; rule_name?: string
  symbol?: string; triggered_at?: string; message?: string
}

const ruleTypes = ref<RuleType[]>([])
const rules = ref<AlertRule[]>([])
const triggers = ref<AlertTrigger[]>([])

// ---- 通知渠道 ----
interface Channel { id: number; channel_type: string; enabled: boolean }
const channels = ref<Channel[]>([])
const showChannelModal = ref(false)
const channelForm = ref({ channel_type: 'wechat_work', target: '' })
const savingChannel = ref(false)
// 后端 ChannelType 的四个取值（见 core/notifier.py）
const CHANNEL_OPTIONS = [
  { label: '企业微信 webhook', value: 'wechat_work' },
  { label: '钉钉 webhook', value: 'dingtalk' },
  { label: 'SMTP 邮件', value: 'email' },
  { label: 'Server 酱', value: 'serverchan' },
]

// ---- 审计 ----
interface AuditStats {
  days: number; total: number; errors: number
  by_action: { action: string; cnt: number }[]
}
interface AuditRow {
  id: number; action: string; user_id?: string
  resource_id?: string; created_at?: string; status?: string; error_message?: string
}
const auditStats = ref<AuditStats | null>(null)
const auditRows = ref<AuditRow[]>([])

// ---- LLM 用量 ----
interface LlmUsage {
  // 后端是 SQL 聚合直出：列名就是 COUNT(*) / SUM(total_tokens)
  by_provider: {
    provider: string
    'COUNT(*)': number
    'SUM(total_tokens)': number
  }[]
}
const llmUsage = ref<LlmUsage | null>(null)

// ---- 社区热榜 ----
interface HotItem { id: number; symbol?: string; name?: string; rank?: number; heat?: number; is_mock?: boolean }
const hotList = ref<HotItem[]>([])

// ---- 新建规则 ----
const showRuleModal = ref(false)
const ruleForm = ref({ name: '', rule_type: '', cooldown_minutes: 60 })
const savingRule = ref(false)

/**
 * 变更操作后的刷新：跳过社区热榜。
 *
 * 热榜要给 20 只票逐个富化行情，服务端有 8s 预算，最坏要等满 8 秒才返回。
 * 增删规则/渠道后如果走 loadAll()，用户点完「添加」要干等 8 秒才看到结果，
 * 期间连自己刚建的东西都看不到 —— 看起来就像操作失败了。
 */
async function refreshFast(): Promise<void> {
  const results = await Promise.allSettled([
    v2Http.get('/alerts/rule-types'),
    v2Http.get('/alerts/rules'),
    v2Http.get('/alerts/triggers'),
    v2Http.get('/notifications/channels'),
    v2Http.get('/audit/stats'),
    v2Http.get('/audit/recent'),
    v2Http.get('/llm/usage'),
  ])
  applyResults(results)
}

function applyResults(results: PromiseSettledResult<{ data: any }>[]): void {
  const [rt, rl, tg, ch, st, au, lu, hl] = results as any[]
    if (rt.status === 'fulfilled') ruleTypes.value = rt.value.data.rule_types || []
    if (rl.status === 'fulfilled') rules.value = rl.value.data.rules || []
    if (tg.status === 'fulfilled') triggers.value = tg.value.data.triggers || []
    if (ch.status === 'fulfilled') channels.value = ch.value.data.channels || []
    if (st.status === 'fulfilled') auditStats.value = st.value.data
    if (au.status === 'fulfilled') {
      const raw = au.value.data.logs || []
      auditRows.value = raw.map((r: AuditRow & { created_at: string | number }) => ({
        ...r,
        created_at: formatTs(r.created_at),
      }))
    }
    if (lu.status === 'fulfilled') llmUsage.value = lu.value.data
    if (hl && hl.status === 'fulfilled') {
      hotList.value = (hl.value.data.items || []).slice(0, 20)
    }
}

async function loadAll(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const results = await Promise.allSettled([
      v2Http.get('/alerts/rule-types'),
      v2Http.get('/alerts/rules'),
      v2Http.get('/alerts/triggers'),
      v2Http.get('/notifications/channels'),
      v2Http.get('/audit/stats'),
      v2Http.get('/audit/recent'),
      v2Http.get('/llm/usage'),
      v2Http.get('/community/hot-list'),
    ])
    applyResults(results)

    // 只在「全部失败」时报警：单个面板失败不该把整页打成错误
    const failed = results.filter((r) => r.status === 'rejected')
    if (failed.length === 8) {
      error.value = '监控数据加载失败，请稍后重试'
    } else if (failed.length > 0) {
      notice.value = `${failed.length} 项数据暂不可用（其余已正常加载）`
    }
  } catch (e: unknown) {
    error.value = extractErrorMessage(e, "操作失败，请稍后重试")
  } finally {
    loading.value = false
  }
}

async function createRule(): Promise<void> {
  if (!ruleForm.value.name.trim()) { error.value = '请填写规则名称'; return }
  if (!ruleForm.value.rule_type) { error.value = '请选择规则类型'; return }
  savingRule.value = true
  error.value = null
  try {
    // 端点契约要求显式传 user_id；真实值必须来自会话身份，
    // 不能用 v2Http 拼 /auth/status（那是 /api/v1 下的路径）。
    let uid = currentUser.value?.id
    if (!uid) {
      // 组件可能先于 useAccount 的首次 refresh 完成挂载；主动补拉一次，
      // 否则用户填完表点「创建」会静默失败（请求根本没发出，实测）。
      await refreshAccount().catch(() => undefined)
      uid = currentUser.value?.id
    }
    if (!uid) { error.value = '无法确认当前账号身份，请重新登录'; return }
    await v2Http.post('/alerts/rules', {
      user_id: uid,
      name: ruleForm.value.name.trim(),
      rule_type: ruleForm.value.rule_type,
      cooldown_minutes: ruleForm.value.cooldown_minutes,
    })
    showRuleModal.value = false
    ruleForm.value = { name: '', rule_type: '', cooldown_minutes: 60 }
    await refreshFast()
  } catch (e: unknown) {
    error.value = extractErrorMessage(e, "操作失败，请稍后重试")
  } finally {
    savingRule.value = false
  }
}

async function createChannel(): Promise<void> {
  if (!channelForm.value.target.trim()) { error.value = '请填写接收地址'; return }
  savingChannel.value = true
  error.value = null
  try {
    let uid = currentUser.value?.id
    if (!uid) {
      await refreshAccount().catch(() => undefined)
      uid = currentUser.value?.id
    }
    if (!uid) { error.value = '无法确认当前账号身份，请重新登录'; return }
    await v2Http.post('/notifications/channels', {
      user_id: uid,
      channel_type: channelForm.value.channel_type,
      target: channelForm.value.target.trim(),
    })
    showChannelModal.value = false
    channelForm.value = { channel_type: 'wechat_work', target: '' }
    await refreshFast()
  } catch (e: unknown) {
    error.value = extractErrorMessage(e, '创建通知渠道失败')
  } finally {
    savingChannel.value = false
  }
}

async function deleteChannel(id: number): Promise<void> {
  try {
    await v2Http.delete(`/notifications/channels/${id}`)
    await refreshFast()
  } catch (e: unknown) {
    error.value = extractErrorMessage(e, '删除通知渠道失败')
  }
}

async function toggleRule(rule: AlertRule): Promise<void> {
  try {
    await v2Http.put(`/alerts/rules/${rule.id}`, { enabled: !rule.enabled })
    await refreshFast()
  } catch (e: unknown) {
    error.value = extractErrorMessage(e, "操作失败，请稍后重试")
  }
}

async function deleteRule(id: number): Promise<void> {
  try {
    await v2Http.delete(`/alerts/rules/${id}`)
    await refreshFast()
  } catch (e: unknown) {
    error.value = extractErrorMessage(e, "操作失败，请稍后重试")
  }
}

const ruleColumns = [
  { title: '名称', key: 'name', ellipsis: { tooltip: true } },
  { title: '类型', key: 'rule_type', width: 140 },
  {
    title: '状态', key: 'enabled', width: 90,
    render: (r: AlertRule) => h(NTag, { type: r.enabled ? 'success' : 'default', size: 'small' },
      { default: () => (r.enabled ? '启用' : '停用') }),
  },
  { title: '冷却(分)', key: 'cooldown_minutes', width: 90 },
  {
    title: '操作', key: 'ops', width: 150,
    render: (r: AlertRule) => h(NSpace, { size: 8 }, {
      default: () => [
        h(NButton, { size: 'tiny', onClick: () => toggleRule(r) },
          { default: () => (r.enabled ? '停用' : '启用') }),
        h(NPopconfirm, { onPositiveClick: () => deleteRule(r.id) }, {
          trigger: () => h(NButton, { size: 'tiny', type: 'error' }, { default: () => '删除' }),
          default: () => '确认删除该规则？',
        }),
      ],
    }),
  },
]

const triggerColumns = [
  { title: '时间', key: 'triggered_at', width: 170 },
  { title: '规则', key: 'rule_name', width: 150 },
  { title: '标的', key: 'symbol', width: 100 },
  { title: '说明', key: 'message', ellipsis: { tooltip: true } },
]

const auditColumns = [
  { title: '时间', key: 'created_at', width: 170 },
  { title: '动作', key: 'action', width: 190, ellipsis: { tooltip: true } },
  { title: '资源', key: 'resource_id', width: 110, ellipsis: { tooltip: true } },
  { title: '用户', key: 'user_id', width: 110, ellipsis: { tooltip: true } },
  {
    title: '结果', key: 'status', width: 90,
    // error_message 为 None 时后端序列化成字符串 'None'，不能用真值判断
    render: (r: AuditRow) => {
      const bad = r.status === 'error' || r.status === 'failed'
        || (!!r.error_message && r.error_message !== 'None')
      return h(NTag, { type: bad ? 'error' : 'success', size: 'small' },
        { default: () => (bad ? '失败' : '成功') })
    },
  },
]

onMounted(loadAll)
</script>

<template>
  <div style="display: flex; flex-direction: column; gap: 16px">
    <n-card :bordered="false" style="border-radius: 14px">
      <n-space align="center" justify="space-between">
        <n-space align="center">
          <n-button quaternary size="small" @click="emit('back')">← 返回</n-button>
          <n-text strong style="font-size: 16px">🩺 监控中心</n-text>
          <n-text depth="3" style="font-size: 12px">告警规则 · 通知渠道 · 审计 · LLM 用量 · 社区热榜</n-text>
        </n-space>
        <n-space>
          <n-button size="small" :loading="loading" @click="loadAll">🔄 刷新</n-button>
          <n-button size="small" @click="showChannelModal = true">＋ 通知渠道</n-button>
          <n-button size="small" type="primary" @click="showRuleModal = true">＋ 新建告警规则</n-button>
        </n-space>
      </n-space>
      <n-alert v-if="error" type="error" :show-icon="true" style="margin-top: 12px" closable @close="error = null">
        {{ error }}
      </n-alert>
      <n-alert v-if="notice" type="warning" :show-icon="true" style="margin-top: 12px" closable @close="notice = null">
        {{ notice }}
      </n-alert>
    </n-card>

    <n-spin :show="loading">
      <!-- 概览 -->
      <n-grid :cols="4" :x-gap="12" style="margin-bottom: 16px">
        <n-gi>
          <n-card :bordered="false" size="small" style="border-radius: 12px">
            <n-statistic label="告警规则" :value="rules.length" />
          </n-card>
        </n-gi>
        <n-gi>
          <n-card :bordered="false" size="small" style="border-radius: 12px">
            <n-statistic label="近 7 天触发" :value="triggers.length" />
          </n-card>
        </n-gi>
        <n-gi>
          <n-card :bordered="false" size="small" style="border-radius: 12px">
            <n-statistic label="审计记录" :value="auditStats?.total ?? 0">
              <template #suffix>
                <n-text v-if="auditStats?.errors" type="error" style="font-size: 12px">
                  （{{ auditStats.errors }} 失败）
                </n-text>
              </template>
            </n-statistic>
          </n-card>
        </n-gi>
        <n-gi>
          <n-card :bordered="false" size="small" style="border-radius: 12px">
            <n-statistic label="通知渠道" :value="channels.length" />
          </n-card>
        </n-gi>
      </n-grid>

      <!-- 告警规则 -->
      <n-card :bordered="false" title="🔔 告警规则" size="small" style="border-radius: 12px; margin-bottom: 16px">
        <n-data-table
          v-if="rules.length"
          :columns="ruleColumns"
          :data="rules"
          :bordered="false"
          size="small"
          :row-key="(r: AlertRule) => r.id"
        />
        <n-empty v-else description="还没有告警规则。可用的规则类型见下方，点击「新建告警规则」开始。" />
        <div v-if="ruleTypes.length" style="margin-top: 10px">
          <n-text depth="3" style="font-size: 12px">可用类型：</n-text>
          <n-tag
            v-for="t in ruleTypes"
            :key="t.type"
            size="small"
            :type="t.available ? 'info' : 'default'"
            style="margin-left: 6px"
            :title="t.description"
          >
            {{ t.type }}
          </n-tag>
        </div>
      </n-card>

      <!-- 触发记录 -->
      <n-card :bordered="false" title="⚡ 最近触发" size="small" style="border-radius: 12px; margin-bottom: 16px">
        <n-data-table
          v-if="triggers.length"
          :columns="triggerColumns"
          :data="triggers.slice(0, 20)"
          :bordered="false"
          size="small"
        />
        <n-empty v-else description="暂无触发记录" />
      </n-card>

      <!-- 通知渠道 -->
      <n-card :bordered="false" title="📮 通知渠道" size="small" style="border-radius: 12px; margin-bottom: 16px">
        <n-data-table
          v-if="channels.length"
          :columns="[
            { title: '类型', key: 'channel_type', width: 160 },
            {
              title: '状态', key: 'enabled', width: 90,
              render: (r: Channel) => h(NTag, { type: r.enabled ? 'success' : 'default', size: 'small' },
                { default: () => (r.enabled ? '启用' : '停用') }),
            },
            {
              title: '操作', key: 'ops', width: 110,
              render: (r: Channel) => h(NPopconfirm, { onPositiveClick: () => deleteChannel(r.id) }, {
                trigger: () => h(NButton, { size: 'tiny', type: 'error' }, { default: () => '删除' }),
                default: () => '确认删除该渠道？',
              }),
            },
          ]"
          :data="channels"
          :bordered="false"
          size="small"
        />
        <n-empty v-else description="还没有通知渠道。告警触发后需要有渠道才能推送。" />
      </n-card>

      <!-- 审计 -->
      <n-card :bordered="false" title="📋 审计日志（近 7 天）" size="small" style="border-radius: 12px; margin-bottom: 16px">
        <n-data-table
          v-if="auditRows.length"
          :columns="auditColumns"
          :data="auditRows.slice(0, 30)"
          :bordered="false"
          size="small"
        />
        <n-empty v-else description="暂无审计记录" />
      </n-card>

      <!-- LLM 用量 -->
      <n-card :bordered="false" title="🧠 LLM 用量（近 30 天）" size="small" style="border-radius: 12px; margin-bottom: 16px">
        <n-data-table
          v-if="llmUsage?.by_provider?.length"
          :columns="[
            { title: '渠道', key: 'provider', width: 200 },
            {
              // 列名来自 SQL 聚合（COUNT(*)/SUM(...)），含特殊字符时 naive-ui
              // 的默认取值会失败，所以统一走 render 并显式转成字符串。
              title: '调用次数', key: 'calls', width: 120,
              render: (r: LlmUsage['by_provider'][number]) => String(r['COUNT(*)'] ?? 0),
            },
            {
              title: 'Token 总量', key: 'tokens',
              render: (r: LlmUsage['by_provider'][number]) =>
                Number(r['SUM(total_tokens)'] || 0).toLocaleString(),
            },
          ]"
          :data="llmUsage.by_provider"
          :bordered="false"
          size="small"
        />
        <n-empty v-else description="暂无 LLM 调用记录" />
      </n-card>

      <!-- 社区热榜 -->
      <n-card :bordered="false" title="🔥 社区热榜" size="small" style="border-radius: 12px">
        <n-data-table
          v-if="hotList.length"
          :columns="[
            { title: '排名', key: 'rank', width: 70 },
            { title: '代码', key: 'symbol', width: 110 },
            {
              // 行情降级时后端不再返回 name（否则会把「模拟{code}」当真名），
              // 这里显式提示，避免用户以为这只票没有名称
              title: '名称', key: 'name', width: 170,
              render: (r: HotItem) => (r.is_mock ? '（行情降级，名称不可用）' : (r.name || '-')),
            },
            { title: '热度', key: 'heat', width: 100 },
          ]"
          :data="hotList"
          :bordered="false"
          size="small"
        />
        <n-empty v-else description="暂无社区热榜数据" />
      </n-card>
    </n-spin>

    <n-modal v-model:show="showRuleModal" preset="card" title="新建告警规则" style="width: 420px">
      <n-form-item label="规则名称">
        <n-input v-model:value="ruleForm.name" placeholder="如：茅台开盘异动" />
      </n-form-item>
      <n-form-item label="规则类型">
        <n-select
          v-model:value="ruleForm.rule_type"
          :options="ruleTypes.map((t) => ({ label: `${t.type} — ${t.description}`, value: t.type }))"
          placeholder="选择规则类型"
        />
      </n-form-item>
      <n-form-item label="冷却时间（分钟）">
        <n-input-number v-model:value="ruleForm.cooldown_minutes" :min="1" :max="1440" style="width: 100%" />
      </n-form-item>
      <n-space justify="end">
        <n-button @click="showRuleModal = false">取消</n-button>
        <n-button type="primary" :loading="savingRule" @click="createRule">创建</n-button>
      </n-space>
    </n-modal>

    <n-modal v-model:show="showChannelModal" preset="card" title="添加通知渠道" style="width: 480px">
      <n-form-item label="渠道类型">
        <n-select v-model:value="channelForm.channel_type" :options="CHANNEL_OPTIONS" />
      </n-form-item>
      <n-form-item label="接收地址">
        <n-input
          v-model:value="channelForm.target"
          :placeholder="channelForm.channel_type === 'email'
            ? 'you@example.com'
            : channelForm.channel_type === 'serverchan'
              ? 'SCT... (SendKey)'
              : 'https://... webhook 地址'"
        />
      </n-form-item>
      <n-space justify="end">
        <n-button @click="showChannelModal = false">取消</n-button>
        <n-button type="primary" :loading="savingChannel" @click="createChannel">添加</n-button>
      </n-space>
    </n-modal>
  </div>
</template>
