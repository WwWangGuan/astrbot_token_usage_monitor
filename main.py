import asyncio
import json
import os
from datetime import date, datetime

import httpx

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.star import Context, Star, register
from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path


def _join(base: str, path: str) -> str:
    return base.rstrip("/") + "/" + path.lstrip("/")


@register("astrbot_token_usage_monitor", "opencode", "API 用量监测", "1.1.0")
class TokenUsageMonitor(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.config = config or {}
        self.accounts = self.config.get("accounts", [])

        self._tasks = []
        self._state_path = os.path.join(
            get_astrbot_plugin_data_path(), "astrbot_token_usage_monitor", "state.json"
        )
        os.makedirs(os.path.dirname(self._state_path), exist_ok=True)
        self._state = self._load_state()

    def _load_state(self) -> dict:
        try:
            with open(self._state_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _save_state(self) -> None:
        try:
            with open(self._state_path, "w", encoding="utf-8") as f:
                json.dump(self._state, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"[TokenUsage] 保存状态失败: {e}")

    def _get_account(self, name: str) -> dict:
        for acc in self.accounts:
            if str(acc.get("name", "")).lower() == name.lower():
                return acc
        return {}

    async def _query_packy(self, acc: dict) -> dict:
        base = str(acc.get("api_base", "")).rstrip("/")
        if base.endswith("/v1"):
            usage_url = base + "/dashboard/billing/usage"
            sub_url = base + "/dashboard/billing/subscription"
        else:
            usage_url = base + "/v1/dashboard/billing/usage"
            sub_url = base + "/v1/dashboard/billing/subscription"
        headers = {"Authorization": f"Bearer {acc.get('api_key', '')}"}
        divisor = float(acc.get("unit_divisor", 100)) or 100.0
        today = date.today().isoformat()
        async with httpx.AsyncClient(timeout=20) as client:
            usage_resp = await client.get(
                usage_url,
                params={"start_date": "2025-01-01", "end_date": today},
                headers=headers,
            )
            usage_resp.raise_for_status()
            raw = float(usage_resp.json().get("total_usage", 0))
            sub_data = {}
            try:
                sub_resp = await client.get(sub_url, headers=headers)
                if sub_resp.status_code == 200:
                    sub_data = sub_resp.json()
            except Exception:
                pass
        soft = float(sub_data.get("soft_limit_usd", 0))
        hard = float(sub_data.get("hard_limit_usd", 0))
        limit = min(soft, hard) if soft and hard else (soft or hard)
        return {"kind": "packy", "cumulative": raw / divisor, "limit": limit}

    async def _query_opengo(self, acc: dict) -> dict:
        base = str(acc.get("api_base", "")).rstrip("/")
        headers = {"Authorization": f"Bearer {acc.get('api_key', '')}"}
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(_join(base, "usage"), headers=headers)
            resp.raise_for_status()
            usage = resp.json().get("usage", {})
        def _pick(block: dict) -> tuple:
            pct = block.get("percent", 0)
            resets = block.get("resetsAt", "")
            return float(pct), resets
        rolling = _pick(usage.get("rolling", {}))
        weekly = _pick(usage.get("weekly", {}))
        monthly = _pick(usage.get("monthly", {}))
        return {"kind": "opengo", "rolling": rolling, "weekly": weekly, "monthly": monthly}

    async def _query(self, acc: dict) -> dict:
        if str(acc.get("type", "packy")).lower() == "opengo":
            return await self._query_opengo(acc)
        return await self._query_packy(acc)

    def _fmt_time(self, iso: str) -> str:
        if not iso:
            return "未知"
        try:
            return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().strftime("%m-%d %H:%M")
        except Exception:
            return iso[:16]

    def _build_report(self, name: str, data: dict) -> str:
        lines = [f"📊 {name} 用量报告"]
        if data["kind"] == "opengo":
            lines.append(f"滚动用量：{data['rolling'][0]:.1f}%")
            lines.append(f"周用量：{data['weekly'][0]:.1f}%（重置 {self._fmt_time(data['weekly'][1])}）")
            lines.append(f"月用量：{data['monthly'][0]:.1f}%（重置 {self._fmt_time(data['monthly'][1])}）")
        else:
            cumulative = data["cumulative"]
            limit = data["limit"]
            lines.append(f"今日用量：{self._compute_daily(name, cumulative):.4f} USD")
            lines.append(f"累计用量：{cumulative:.4f} USD")
            if limit and limit < 1_000_000:
                lines.append(f"剩余额度：{max(0.0, limit - cumulative):.4f} USD")
                lines.append(f"额度上限：{limit:.0f} USD")
            else:
                lines.append("剩余额度：接口未公开具体额度上限")
        return "\n".join(lines)

    def _compute_daily(self, name: str, cumulative: float) -> float:
        today = date.today().isoformat()
        key = f"{name}_{today}"
        if key not in self._state:
            self._state[key] = {"baseline": cumulative, "date": today}
            daily = 0.0
        else:
            daily = max(0.0, cumulative - float(self._state[key].get("baseline", cumulative)))
        self._state[key]["baseline"] = self._state[key].get("baseline", cumulative)
        self._save_state()
        return daily

    @filter.command("用量", alias={"usage", "token_usage", "额度", "余额"})
    async def query_usage(self, event: AstrMessageEvent, account_name: str = None):
        logger.info(
            f"[TokenUsage] 收到用量命令，message_str={event.get_message_str()!r} "
            f"is_at_or_wake_command={event.is_at_or_wake_command} 参数={account_name}"
        )
        if not self.accounts:
            yield event.plain_result("❌ 未配置任何 API 账号，请在插件配置中添加")
            return
        targets = self.accounts
        if account_name:
            acc = self._get_account(account_name)
            if not acc:
                yield event.plain_result(f"❌ 未找到账号：{account_name}")
                return
            targets = [acc]
        results = []
        for acc in targets:
            name = acc.get("name", "未命名")
            try:
                data = await self._query(acc)
                results.append(self._build_report(name, data))
            except Exception as e:
                logger.error(f"[TokenUsage] {name} 查询失败: {e}")
                results.append(f"❌ {name} 查询失败：{e}")
        text = "\n\n".join(results)
        logger.info(f"[TokenUsage] 命令回复：\n{text}")
        yield event.plain_result(text)

    async def initialize(self):
        for acc in self.accounts:
            if acc.get("enable_daily_push") and acc.get("push_group_id"):
                self._tasks.append(asyncio.create_task(self._daily_push_loop(acc)))
                logger.info(
                    f"[TokenUsage] {acc.get('name', '未命名')} 每日推送：{acc.get('push_time', '23:00')} -> 群 {acc.get('push_group_id')}"
                )

    async def terminate(self):
        for t in self._tasks:
            t.cancel()

    async def _daily_push_loop(self, acc: dict):
        try:
            hh, mm = str(acc.get("push_time", "23:00")).split(":")
            target = (int(hh), int(mm))
        except Exception:
            target = (23, 0)
        name = acc.get("name", "未命名")
        group = str(acc.get("push_group_id", ""))
        while True:
            now = datetime.now()
            next_run = now.replace(hour=target[0], minute=target[1], second=0, microsecond=0)
            if next_run <= now:
                next_run = next_run.replace(day=next_run.day + 1)
            wait_secs = (next_run - now).total_seconds()
            logger.info(f"[TokenUsage] {name} 下次推送：{next_run.strftime('%Y-%m-%d %H:%M')} -> 群 {group}")
            try:
                await asyncio.sleep(wait_secs)
            except asyncio.CancelledError:
                return
            try:
                data = await self._query(acc)
                text = self._build_report(name, data)
                session = f"aiocqhttp:GroupMessage:{group}"
                await self.context.send_message(session, MessageChain().message(text))
                logger.info(f"[TokenUsage] {name} 已推送用量报告到群 {group}")
            except Exception as e:
                logger.error(f"[TokenUsage] {name} 每日推送失败: {e}")
