# OpenCode Quota for Home Assistant

把 **OpenCode Go 订阅**的额度用量做成 Home Assistant 传感器，方便做告警自动化
（额度快用完 / 被限流时提醒）。

> 只读集成：仅调用额度查询接口，不会消耗额度、不会改任何账号设置。

## 它做什么

OpenCode Go 线路提供三档额度窗口，本集成把它们各自拆成三个传感器：

| 窗口 | 含义 | 说明 |
|---|---|---|
| `rolling` | 滚动窗口 | 短期窗口（社区资料约 5 小时） |
| `weekly` | 周窗口 | 每周重置 |
| `monthly` | 月窗口 | 锚定订阅日，不是自然月 |

每个窗口生成：

- `sensor.*_used` —— **已用**百分比（服务端原始语义）
- `sensor.*_remaining` —— **剩余**百分比（`100 - used`，自己算）
- `sensor.*_resets_at` —— 权威重置时间（UTC）

外加：

- `sensor.opencode_quota_status` —— `ok` / `rate-limited` / `degraded` / `unknown`
- `binary_sensor.opencode_quota_low` —— 任一窗口已用超过阈值（默认 80%）即为 `on`

> ⚠️ 两个关键点：
> 1. `percent` 是**已用**不是剩余，用户最容易搞混，所以两个都暴露。
> 2. `status` 不一定 `ok`——窗口可能**提前被限流关闭**（`rate-limited`），
>    此时 `percent` 可能还没到 100。判断健康请看 `quota_status`，不要只看百分比。

## 安装

### HACS（推荐）

1. HACS → 集成 → 右上角 ⋮ → 自定义存储库
2. 添加 `https://github.com/AmPlace/hass-opencode-quota`，类别选「集成」
3. 安装后重启 Home Assistant
4. 设置 → 设备与服务 → 添加集成 → 搜索 **OpenCode Quota**

### 手动

把 `custom_components/opencode_quota` 整个目录拷到 HA 的
`config/custom_components/` 下，重启 HA。

## 配置

只需要一个 **OpenCode Go 的 API key**（`oc_sk_` 开头）。

- 设置 → 设备与服务 → 添加集成 → OpenCode Quota → 粘贴 key
- 保存时集成会**真实请求一次**校验 key，无效会直接报错，不会存坏 key

选项（集成页面 → 配置）：

| 选项 | 默认 | 说明 |
|---|---|---|
| 轮询间隔 | 300 秒 | 60–3600 可调 |
| 额度紧张阈值 | 80% | `binary_sensor` 触发线 |

## 告警自动化示例

```yaml
automation:
  - alias: OpenCode 额度紧张提醒
    trigger:
      - platform: state
        entity_id: binary_sensor.opencode_quota_low
        to: "on"
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: OpenCode 额度告急
          message: >-
            {{ state_attr('binary_sensor.opencode_quota_low', 'triggered_windows') }}
            窗口已接近上限
```

月额度用尽（被限流）时：

```yaml
  - alias: OpenCode 被限流
    trigger:
      - platform: state
        entity_id: sensor.opencode_quota_status
        to: "rate-limited"
    action:
      - service: notify.mobile_app_your_phone
        data:
          message: OpenCode 月额度已用尽，接口返回 rate-limited
```

## 数据来源与实测说明

接口：`GET https://opencode.ai/zen/go/v1/usage`（Bearer key）。

本集成的行为基于**真机实测**（2026-12-09），非纯文档推断：

| 事实 | 证据 |
|---|---|
| 接口返回三窗口 `status/percent/resetsAt` | 实测 HTTP 200，结构一致 |
| `percent` 为已用百分比 | 实测 monthly 用尽时 `percent=100` 且 `status=rate-limited` |
| `status` 可为 `rate-limited` | 实测命中 |
| 必须带 `User-Agent` | 空 UA → Cloudflare `403 / error code: 1010`；任意 UA（curl/CLI/Chrome）→ 200 |
| 无效 key → 401 `AuthError` | 实测 |
| `/zen/v1/usage`（Zen 按量线路）→ 404 | 实测，故本集成只支持 Go 线路 |

**未实现**（避免误导）：Console 余额（`balanceMicroCents`）需要浏览器登录态
session cookie，API key 访问会 403，因此本集成**不做**余额与按模型花费。
如果你的需求是余额/账单，需要另走 Console OAuth 设备码流程。

## 隐私

- API key 存在 HA config entry，不进日志、不进 diagnostics
- 本集成不收集任何使用数据、不向上游上报

## 开发

```bash
# HA 集成测试需要真实 Home Assistant + 官方测试插件（Python 3.12）
python3.12 -m venv .venv
.venv/bin/pip install homeassistant pytest pytest-asyncio \
    pytest-homeassistant-custom-component aiohttp
.venv/bin/python -m pytest tests/ -q      # 21 passed
```

测试分两层：

- `tests/test_api.py` —— 纯解析逻辑，不联网（百分比语义、剩余计算、
  `rate-limited` 识别、UTC 解析、缺窗口不虚构、异常输入）
- `tests/test_integration.py` —— **真实启动 HA 实例**加载集成，断言实体数量、
  状态值、阈值行为、缺失窗口变 unavailable、401 触发 reauth 全流程

## License

Apache License 2.0（见 `LICENSE`）
