"""全局应用状态：监控循环和 HTTP API 共享同一个实例

settings.json schema:
  {
    "version": 2,
    "global": { "drop_large", "drop_small", "rise_large", "rise_small" },
    "market_cap_boundary": 10000000000,
    "tickers": [
      { "symbol", "name", "cap", "market_cap",
        "drop_threshold", "rise_threshold", "enabled" }
    ]
  }
v1（旧版）schema 是 tickers: { sym: {drop_threshold, rise_threshold, enabled} }，
向上迁移时缺失 name/cap/market_cap 字段会从 config.yaml 兜底。
"""
from __future__ import annotations
import asyncio
import json
import logging
import math
from collections import deque
from pathlib import Path
from typing import Optional, Callable

from state_machine import TickerState

log = logging.getLogger(__name__)


class AppState:
    """单例。监控循环写、HTTP 读/写。"""

    def __init__(self, root: Path):
        self.root = root
        self.settings_path = root / "settings.json"
        self.state_path = root / "state.json"
        self.events_path = root / "events.log"

        self.tickers: dict[str, TickerState] = {}
        self.events: deque[dict] = deque(maxlen=500)
        self.last_poll_at: Optional[str] = None
        self.last_poll_status: str = "starting"
        self.market_open: bool = False
        self.current_date: Optional[str] = None

        self.global_drop_large: float = 0.02
        self.global_drop_small: float = 0.04
        self.global_rise_large: float = 0.02
        self.global_rise_small: float = 0.04
        self.market_cap_boundary: float = 10_000_000_000

        # 启动时由 monitor.py 注入，供 add_ticker 使用（同步阻塞调用）
        self.market_cap_fetcher: Optional[Callable[[str], tuple[str, float]]] = None

        self._lock = asyncio.Lock()

    # ---- settings.json 持久化 ----
    def load_settings(self) -> bool:
        """返回 True 表示 settings 文件存在且加载成功（含 ticker 列表）。"""
        if not self.settings_path.exists():
            return False
        try:
            data = json.loads(self.settings_path.read_text())
        except Exception as e:
            log.warning(f"settings.json 解析失败 ({e})，使用默认")
            return False

        g = data.get("global", {})
        self.global_drop_large = g.get("drop_large", self.global_drop_large)
        self.global_drop_small = g.get("drop_small", self.global_drop_small)
        self.global_rise_large = g.get("rise_large", self.global_rise_large)
        self.global_rise_small = g.get("rise_small", self.global_rise_small)
        self.market_cap_boundary = data.get("market_cap_boundary", self.market_cap_boundary)

        tickers_field = data.get("tickers")

        # v2 新版：list of full ticker dicts
        if isinstance(tickers_field, list):
            for entry in tickers_field:
                sym = entry["symbol"]
                self.tickers[sym] = TickerState(
                    symbol=sym,
                    name=entry.get("name", sym),
                    market_cap=float(entry.get("market_cap", 0)),
                    cap=entry.get("cap", "small"),
                    drop_threshold=entry.get("drop_threshold",
                        self.global_drop_large if entry.get("cap") == "large" else self.global_drop_small),
                    rise_threshold=entry.get("rise_threshold",
                        self.global_rise_large if entry.get("cap") == "large" else self.global_rise_small),
                    enabled=entry.get("enabled", True),
                )
            return True

        # v1 旧版：dict 仅含阈值，需要外部 seed 提供 name/cap
        if isinstance(tickers_field, dict):
            log.info("检测到 v1 settings.json，等待 seed 后迁移到 v2")
            self._legacy_v1_overrides = tickers_field
            return False  # 让上层从 config.yaml seed

        return True

    def apply_v1_overrides(self):
        """在 seed 完之后，把 v1 的阈值/启用覆盖叠加到现有 tickers。"""
        v1 = getattr(self, "_legacy_v1_overrides", None)
        if not v1:
            return
        for sym, cfg in v1.items():
            t = self.tickers.get(sym)
            if not t:
                continue
            if "drop_threshold" in cfg:
                t.drop_threshold = cfg["drop_threshold"]
            if "rise_threshold" in cfg:
                t.rise_threshold = cfg["rise_threshold"]
            if "enabled" in cfg:
                t.enabled = cfg["enabled"]
        self._legacy_v1_overrides = None
        self.save_settings()

    def save_settings(self):
        data = {
            "version": 2,
            "global": {
                "drop_large": self.global_drop_large,
                "drop_small": self.global_drop_small,
                "rise_large": self.global_rise_large,
                "rise_small": self.global_rise_small,
            },
            "market_cap_boundary": self.market_cap_boundary,
            "tickers": [
                {
                    "symbol": t.symbol,
                    "name": t.name,
                    "cap": t.cap,
                    "market_cap": t.market_cap,
                    "drop_threshold": t.drop_threshold,
                    "rise_threshold": t.rise_threshold,
                    "enabled": t.enabled,
                }
                for t in self.tickers.values()
            ],
        }
        self.settings_path.write_text(json.dumps(data, indent=2, ensure_ascii=False))

    # ---- state.json 持久化（跨重启保留当日 dayHigh/dayLow） ----
    def load_runtime_state(self):
        if not self.state_path.exists():
            return
        try:
            data = json.loads(self.state_path.read_text())
        except Exception:
            return
        self.current_date = data.get("date")
        states = data.get("tickers", {})
        for sym, s in states.items():
            t = self.tickers.get(sym)
            if not t:
                continue
            t.day_high = s.get("day_high") or 0.0
            t.day_low = s.get("day_low") or float("inf")
            t.drop_armed = s.get("drop_armed", True)
            t.rise_armed = s.get("rise_armed", True)
            t.drop_alert_count = s.get("drop_alert_count", 0)
            t.rise_alert_count = s.get("rise_alert_count", 0)

    def save_runtime_state(self):
        data = {
            "date": self.current_date,
            "tickers": {
                sym: {
                    "day_high": t.day_high if t.day_high > 0 else None,
                    "day_low": t.day_low if math.isfinite(t.day_low) else None,
                    "drop_armed": t.drop_armed,
                    "rise_armed": t.rise_armed,
                    "drop_alert_count": t.drop_alert_count,
                    "rise_alert_count": t.rise_alert_count,
                }
                for sym, t in self.tickers.items()
            },
        }
        self.state_path.write_text(json.dumps(data, indent=2))

    # ---- 事件日志 ----
    def append_event(self, event: dict):
        self.events.appendleft(event)
        try:
            with self.events_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")
        except Exception as e:
            log.warning(f"events.log 写入失败: {e}")

    def todays_events(self) -> list[dict]:
        if not self.current_date:
            return list(self.events)
        return [e for e in self.events if e.get("ts", "").startswith(self.current_date)]

    # ---- 跨日重置 ----
    def reset_if_new_day(self, today_et: str):
        if self.current_date == today_et:
            return
        log.info(f"新交易日 {today_et}（旧 {self.current_date}），重置所有状态")
        self.current_date = today_et
        for t in self.tickers.values():
            t.reset_for_new_day()
        self.save_runtime_state()

    # ---- 阈值更新（API 调用） ----
    async def update_global_thresholds(self, drop_large=None, drop_small=None,
                                        rise_large=None, rise_small=None,
                                        apply_to_all=False):
        async with self._lock:
            if drop_large is not None:
                self.global_drop_large = drop_large
            if drop_small is not None:
                self.global_drop_small = drop_small
            if rise_large is not None:
                self.global_rise_large = rise_large
            if rise_small is not None:
                self.global_rise_small = rise_small

            if apply_to_all:
                for t in self.tickers.values():
                    if t.cap == "large":
                        t.drop_threshold = self.global_drop_large
                        t.rise_threshold = self.global_rise_large
                    else:
                        t.drop_threshold = self.global_drop_small
                        t.rise_threshold = self.global_rise_small
            self.save_settings()

    async def update_ticker(self, symbol: str, drop_threshold=None,
                             rise_threshold=None, enabled=None):
        async with self._lock:
            t = self.tickers.get(symbol)
            if not t:
                raise KeyError(symbol)
            if drop_threshold is not None:
                t.drop_threshold = drop_threshold
            if rise_threshold is not None:
                t.rise_threshold = rise_threshold
            if enabled is not None:
                t.enabled = enabled
            self.save_settings()

    # ---- 增删股票 ----
    async def add_ticker(self, symbol: str, name: Optional[str] = None) -> TickerState:
        symbol = symbol.upper().strip()
        if not symbol:
            raise ValueError("股票代码为空")
        async with self._lock:
            if symbol in self.tickers:
                raise ValueError(f"{symbol} 已存在")
            if not self.market_cap_fetcher:
                raise RuntimeError("market_cap_fetcher 未设置")

            # yfinance 是同步阻塞，扔到线程池
            loop = asyncio.get_event_loop()
            fetched_name, market_cap = await loop.run_in_executor(
                None, self.market_cap_fetcher, symbol
            )
            if market_cap == 0 and fetched_name == "":
                raise ValueError(f"无法识别股票代码 {symbol}（yfinance 返回空）")

            cap = "large" if market_cap >= self.market_cap_boundary else "small"
            drop_th = self.global_drop_large if cap == "large" else self.global_drop_small
            rise_th = self.global_rise_large if cap == "large" else self.global_rise_small
            display_name = name or fetched_name or symbol

            t = TickerState(
                symbol=symbol,
                name=display_name,
                market_cap=market_cap,
                cap=cap,
                drop_threshold=drop_th,
                rise_threshold=rise_th,
                enabled=True,
            )
            self.tickers[symbol] = t
            self.save_settings()
            log.info(f"添加股票: {symbol} {display_name} 市值=${market_cap/1e9:.2f}B 分类={cap}")
            return t

    async def remove_ticker(self, symbol: str):
        symbol = symbol.upper().strip()
        async with self._lock:
            if symbol not in self.tickers:
                raise KeyError(symbol)
            del self.tickers[symbol]
            self.save_settings()
            self.save_runtime_state()
            log.info(f"删除股票: {symbol}")

    # ---- 序列化给前端 ----
    def snapshot(self) -> dict:
        return {
            "last_poll_at": self.last_poll_at,
            "last_poll_status": self.last_poll_status,
            "market_open": self.market_open,
            "current_date": self.current_date,
            "global_thresholds": {
                "drop_large": self.global_drop_large,
                "drop_small": self.global_drop_small,
                "rise_large": self.global_rise_large,
                "rise_small": self.global_rise_small,
            },
            "market_cap_boundary": self.market_cap_boundary,
            "tickers": [t.to_dict() for t in self.tickers.values()],
            "todays_events": self.todays_events(),
        }
