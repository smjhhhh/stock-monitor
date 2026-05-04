"""每只股票的状态机：跟踪 dayHigh/dayLow + 触发态 + 极值复位"""
from __future__ import annotations
import math
from dataclasses import dataclass, field, asdict
from typing import Optional


@dataclass
class TickerState:
    symbol: str
    name: str
    market_cap: float
    cap: str  # "large" | "small"
    drop_threshold: float  # 回撤阈值，比如 0.02
    rise_threshold: float  # 反弹阈值，比如 0.02
    enabled: bool = True

    day_high: float = 0.0
    day_low: float = math.inf
    last_price: float = 0.0
    last_ts: Optional[str] = None

    # 边沿触发：True=武装中（可触发），False=已触发等待复位
    drop_armed: bool = True
    rise_armed: bool = True

    # 当日累计警报次数（用于 UI 展示）
    drop_alert_count: int = 0
    rise_alert_count: int = 0

    def update(self, price: float, ts: str) -> list[dict]:
        """喂一个新价格点，返回触发的事件列表。

        规则：
          - 价格创 dayHigh 新高 → drop 状态机重新武装
          - 价格创 dayLow 新低 → rise 状态机重新武装
          - 武装中且回撤/反弹达到阈值 → 触发警报，转已触发态
        """
        events: list[dict] = []
        if price <= 0:
            return events

        # 更新 dayHigh，若创新高则重置 drop_armed
        if price > self.day_high:
            self.day_high = price
            self.drop_armed = True

        # 更新 dayLow，若创新低则重置 rise_armed
        if price < self.day_low:
            self.day_low = price
            self.rise_armed = True

        self.last_price = price
        self.last_ts = ts

        if not self.enabled:
            return events

        # 检查回撤
        if self.day_high > 0 and self.drop_armed:
            drop = (self.day_high - price) / self.day_high
            if drop >= self.drop_threshold:
                self.drop_armed = False
                self.drop_alert_count += 1
                events.append({
                    "type": "drop",
                    "symbol": self.symbol,
                    "name": self.name,
                    "extreme_price": self.day_high,
                    "current_price": price,
                    "pct": drop,
                    "threshold": self.drop_threshold,
                    "ts": ts,
                })

        # 检查反弹
        if self.day_low < math.inf and self.day_low > 0 and self.rise_armed:
            rise = (price - self.day_low) / self.day_low
            if rise >= self.rise_threshold:
                self.rise_armed = False
                self.rise_alert_count += 1
                events.append({
                    "type": "rise",
                    "symbol": self.symbol,
                    "name": self.name,
                    "extreme_price": self.day_low,
                    "current_price": price,
                    "pct": rise,
                    "threshold": self.rise_threshold,
                    "ts": ts,
                })

        return events

    def reset_for_new_day(self):
        self.day_high = 0.0
        self.day_low = math.inf
        self.drop_armed = True
        self.rise_armed = True
        self.drop_alert_count = 0
        self.rise_alert_count = 0
        self.last_price = 0.0
        self.last_ts = None

    def drop_pct(self) -> float:
        if self.day_high > 0 and self.last_price > 0:
            return (self.day_high - self.last_price) / self.day_high
        return 0.0

    def rise_pct(self) -> float:
        if self.day_low < math.inf and self.day_low > 0 and self.last_price > 0:
            return (self.last_price - self.day_low) / self.day_low
        return 0.0

    def to_dict(self) -> dict:
        d = asdict(self)
        # math.inf 不能 JSON 序列化
        if not math.isfinite(d.get("day_low", 0.0)):
            d["day_low"] = None
        if d.get("day_high", 0.0) == 0.0:
            d["day_high"] = None
        d["drop_pct"] = self.drop_pct()
        d["rise_pct"] = self.rise_pct()
        return d
