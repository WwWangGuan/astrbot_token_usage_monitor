# astrbot_token_usage_monitor

AstrBot API 用量监测插件。自动监测各 API 账号的每日用量与剩余额度，支持群内命令查询与每日定时推送。

## 功能

- 实时查询 Packy 格式（`/dashboard/billing/usage`）与 OpenGo 格式（`/usage` 百分比）账号用量
- 支持多账号，按会话独立管理
- 每日定时推送到指定 QQ 群（默认 23:45）
- 群内命令查询当日用量与剩余额度

## 安装

1. 将本仓库克隆到 AstrBot 插件目录 `data/plugins/`：
   ```bash
   cd <astrbot>/data/plugins
   git clone https://github.com/WwWangGuan/astrbot_token_usage_monitor.git
   ```
2. 在 AstrBot 管理面板中重载插件。
3. 在插件配置中填写要监测的 API 账号（可参考 `config.example.json`）。

## 用法

- 群内发送 `/用量`、`/usage`、`/token_usage`、`/额度` 或 `/余额` 查询全部账号用量。
- 发送 `/用量 <账号名>` 只查询指定账号。
- 在插件配置中设置 `enable_daily_push: true` 与 `push_group_id`、`push_time` 后，插件会每天定时把用量报告推送到指定群。

## 配置说明

| 字段 | 说明 |
| --- | --- |
| `name` | 账号别名，命令查询时使用 |
| `type` | 接口类型：`packy`（cf.api.fan 等）/ `opengo`（opencode.ai 格式） |
| `api_base` | 接口 Base URL |
| `api_key` | API Key（请勿提交到公开仓库） |
| `unit_divisor` | 用量单位除数，仅 packy 使用（接口返回分，除以 100 得到美元） |
| `enable_daily_push` | 是否启用每日定时推送 |
| `push_group_id` | 每日推送目标 QQ 群号 |
| `push_time` | 每日推送时间（HH:MM） |

## 依赖

- AstrBot
- `httpx`

## 说明

- Packy 账号统计的是 USD 用量；OpenGo 账号返回滚动/周/月用量百分比。
- 每日推送目前固定使用 QQ 平台会话格式（`aiocqhttp:GroupMessage:<群号>`）。
- 数据持久化文件为插件数据目录下的 `state.json`，不会包含在 git 仓库中。

## License

GPL-3.0