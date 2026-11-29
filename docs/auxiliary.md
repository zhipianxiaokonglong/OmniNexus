# 动作旁路（Auxiliary Director）

> 可选插件 · 默认关闭 · 管理界面：`/settings` → 「动作旁路」

## 1. 它是什么

旁路把现有 `AuxiliaryTagger` 升级为可插拔的 `AuxiliaryDirector`：

- 一次模型调用同时产出 **情绪标签** 和 **语义动作**；
- 复用主路的 `Gateway`、`RoutePlan`、`ProviderService`、`CustomProviderStore`、`SecretBox`；
- 支持 `inherit`（跟随主路）和 `custom`（独立 URL / Key / model）；
- 动作只是语义 id，厂商映射留在下游（Dounai / LVE / VTS / 内置 Live2D）。

## 2. 隔离边界

旁路只读取：

- 当前回答文本（截断到 `max_chars`）；
- 入站 `metadata.avatar_actions` 动作白名单。

旁路**不读取**：

- persona、prompt profile、system prompt；
- 历史消息、会话标题、用户输入；
- 图片、音频、文件；
- 密钥（Key 仍由自定义提供方管理）。

失败只丢动作，主回答、标签、TTS、存档不受影响。

旁路有独立熔断：连续 3 次 timeout/error 后暂停 10 分钟，成功一次清零；`GET /v1/auxiliary`
的 `state` 暴露 `circuit_open / consecutive_failures / circuit_until`。改配置会立即清零熔断。

任何非 loopback 端点默认拒绝（包括 `inherit` 使用远程主模型）；必须显式
`allow_remote_answer_text=true`。

## 3. 配置

`config/default.yaml`：

```yaml
auxiliary:
  enabled: false
  mode: inherit          # inherit | custom | disabled
  provider_ref: ""
  actions_enabled: true
  max_actions: 2
  action_min_chars: 20
  action_max_tokens: 160
  emotion_enabled: true
  confidence_threshold: 0.55
  min_chars: 240
  max_chars: 2000
  timeout_s: 4
  max_concurrency: 1
  fallback_to_main: false
  allow_remote_answer_text: false
```

运行时通过 `PUT /v1/auxiliary` 修改，写入本机 `app_settings`，立即生效。旧
`tagging.enabled=true` 会映射为 `inherit` + 只做情绪精修（不生成动作）。

### 模式

| mode | 模型 | 失败行为 |
| --- | --- | --- |
| `inherit` | 主路 plan | 跟随主路 |
| `custom` | `providerRef` 精确模型 | 不跨 provider 回退；`fallbackToMain=true` 才回主路 |
| `disabled` | 不调用 | — |

`providerRef` 使用现有自定义提供方：`custom:<provider_uuid>:<model>`，或内置 `provider:model`。

## 4. 管理界面

`/settings` 的「动作旁路」卡片提供：

- 启用开关、三种模式；
- 绑定模型下拉（来自 `/v1/models`）；
- 动作/情绪开关、最多动作数、最短字符、超时、置信度、token 上限；
- `custom` 失败回退主路、远程端点发送同意；
- 「测试旁路」：固定发送 `ping`，显示状态、模式和延迟；
- 「保存旁路设置」：`PUT /v1/auxiliary`。

保存后下一轮对话生效，不需要重启服务。

## 5. 动作契约

入站：

```json
{"metadata": {"avatar_actions": ["comfort", "wave", "nod", "shy"]}}
```

出站 `final`：

```json
{
  "actions": [
    {"id": "wave", "at": "start", "intensity": 0.8}
  ]
}
```

- 只接受白名单内的 id；
- `[a-z0-9_-]`、小写、去重、最多 16 个入站 / 8 个出站；
- `at` 为 `start` 或 `end`；
- 旁路关闭时 `actions` 字段完全省略，旧消费方看到与 1.0 相同的形状；
- `actions` 写入消息 metadata，回放时恢复；不写入正文或 TTS 文本。

## 6. API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/v1/auxiliary` | 读取设置与契约版本 |
| PUT | `/v1/auxiliary` | 更新设置 |
| POST | `/v1/auxiliary/probe` | 固定 `ping` 探活 |

`GET/PUT` 不返回任何密钥；`probe` 不发送用户内容。

## 7. 下游接入（Dounai）

- 宿主把当前形象能映射的动作键作为 `metadata.avatar_actions` 发送；
  Dounai 取 `lveActionMotions` 的键，最多 16 个。
- 宿主解析 `final.actions`，`at=start` 立即播放，`at=end` 排队到本轮说话结束。
- `actions` 不进入正文和 TTS；存档仅保存语义 id，回放时恢复。
- 旁路关闭时 `actions` 字段省略，宿主行为与旧版本一致。

## 8. 测试

- 单元：`tests/test_auxiliary.py`
- API / 端到端：`tests/test_auxiliary_api.py`
- 覆盖：disabled 零网络、inherit/custom 绑定、远程同意、白名单/去重/上限、
  非法 JSON/超时、custom 不回退、`actions` 持久化/回放、独立 provider。
