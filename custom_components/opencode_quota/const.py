"""常量定义。"""

DOMAIN = "opencode_quota"

# Go 订阅线路：API key 直接可读的额度接口（已实测 2026-12-09）
GO_USAGE_URL = "https://opencode.ai/zen/go/v1/usage"

# Cloudflare 会拒绝空 User-Agent（error code: 1010），必须带任意 UA。
# 实测：full-chrome / opencode-cli / curl 三种 UA 均 200；完全空 UA 才 403。
USER_AGENT = "opencode-quota-ha/1.0 (+https://github.com/AmPlace/hass-opencode-quota)"

DEFAULT_INTERVAL = 300          # 轮询间隔（秒）
DEFAULT_LOW_THRESHOLD = 80      # 已用百分比超过此值判定 quota_low
REQUEST_TIMEOUT = 20

CONF_API_KEY = "api_key"
CONF_INTERVAL = "interval"
CONF_LOW_THRESHOLD = "low_threshold"

# 三个额度窗口。对应月额度的 20% / 50% / 100%（社区逆向，官方未确认）。
WINDOWS = ("rolling", "weekly", "monthly")

WINDOW_LABELS = {
    "rolling": "滚动窗口",
    "weekly": "周窗口",
    "monthly": "月窗口",
}

# 窗口状态取值（服务端返回）
STATUS_OK = "ok"
STATUS_RATE_LIMITED = "rate-limited"
