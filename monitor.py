"""股票回撤/反弹监控主程序

启动方式：
  python monitor.py            # 监控循环 + HTTP 服务（默认端口 8787）
  python monitor.py --port 9000

监控逻辑：
  - 启动时按市值自动分类大/小盘，应用 settings.json 里的阈值
  - 美股盘中每 60s 拉一次行情，喂给每只股票的状态机
  - 状态机触发警报 → 邮件 + 写入事件日志
  - 同一只股票必须等极值（dayHigh/dayLow）创新才能再次触发
"""
from __future__ import annotations
import os
import sys
import asyncio
import logging
import argparse
from datetime import datetime, time as dt_time
from pathlib import Path
from typing import Optional

import yaml
import pytz
import yfinance as yf
import uvicorn
from dotenv import load_dotenv

from state_machine import TickerState
from app_state import AppState
from notifier import EmailNotifier
from server import build_app

# ---- 路径 ----
ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.yaml"
ENV_PATH = ROOT / ".env"
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)

# ---- 日志 ----
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "monitor.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("monitor")
ET = pytz.timezone("America/New_York")


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def is_market_open(cfg, now_et) -> bool:
    if now_et.weekday() >= 5:
        return False
    open_t = dt_time.fromisoformat(cfg["market_open"])
    close_t = dt_time.fromisoformat(cfg["market_close"])
    return open_t <= now_et.time() <= close_t


def fetch_market_caps(symbols: list[str]) -> dict[str, float]:
    """启动时拉每只股票的市值。"""
    caps = {}
    for sym in symbols:
        try:
            info = yf.Ticker(sym).info
            mc = info.get("marketCap") or 0
        except Exception as e:
            log.warning(f"{sym} 市值查询失败: {e}")
            mc = 0
        caps[sym] = float(mc)
    return caps


def fetch_prices(symbols: list[str]) -> dict[str, dict]:
    """批量拉当日分钟级行情。返回 {sym: {day_high, last, ts}}（注：day_high 为 yfinance 自己计算的当日最高）"""
    result = {}
    try:
        df = yf.download(
            tickers=" ".join(symbols),
            period="1d",
            interval="1m",
            group_by="ticker",
            progress=False,
            auto_adjust=False,
            threads=True,
        )
    except Exception as e:
        log.error(f"yf.download 失败: {e}")
        return result

    for sym in symbols:
        try:
            sub = df if len(symbols) == 1 else df[sym]
            sub = sub.dropna(subset=["High", "Low", "Close"])
            if sub.empty:
                continue
            last_row = sub.iloc[-1]
            ts = sub.index[-1]
            result[sym] = {
                "high": float(sub["High"].max()),
                "low": float(sub["Low"].min()),
                "last": float(last_row["Close"]),
                "ts": ts.isoformat() if hasattr(ts, "isoformat") else str(ts),
            }
        except Exception as e:
            log.warning(f"{sym} 行情解析失败: {e}")
    return result


def fetch_one_ticker_meta(symbol: str) -> tuple[str, float]:
    """给 add_ticker 用：返回 (display_name, market_cap)。未识别返回 ('', 0)。"""
    try:
        info = yf.Ticker(symbol).info
        # yfinance 的 info 拉不到时返回 {} 或缺字段
        mc = info.get("marketCap") or 0
        # 优先用中文/简称，回退到 longName/shortName/symbol
        name = info.get("longName") or info.get("shortName") or symbol
        if not mc and not info.get("longName") and not info.get("shortName"):
            return ("", 0.0)
        return (name, float(mc))
    except Exception as e:
        log.warning(f"{symbol} 元数据查询失败: {e}")
        return ("", 0.0)


# ---- 初始化 ----
def init_app_state(cfg) -> AppState:
    state = AppState(ROOT)
    boundary = cfg["market_cap_boundary"]
    large_th = cfg["large_cap_threshold"]
    small_th = cfg["small_cap_threshold"]

    state.global_drop_large = large_th
    state.global_drop_small = small_th
    state.global_rise_large = large_th
    state.global_rise_small = small_th
    state.market_cap_boundary = boundary
    state.market_cap_fetcher = fetch_one_ticker_meta

    # 优先尝试从 settings.json 加载（v2 含完整 ticker 列表）
    loaded = state.load_settings()

    if loaded and state.tickers:
        log.info(f"从 settings.json 加载 {len(state.tickers)} 只股票")
    else:
        # 首次启动 / v1 旧版 / settings 损坏 → 从 config.yaml seed
        log.info("从 config.yaml 种子加载，并拉取市值分类...")
        symbols = [t["symbol"] for t in cfg["tickers"]]
        caps = fetch_market_caps(symbols)

        for entry in cfg["tickers"]:
            sym = entry["symbol"]
            name = entry.get("name", sym)
            explicit_cap = entry.get("cap", "auto")
            market_cap = caps.get(sym, 0.0)

            if explicit_cap == "auto":
                cap = "large" if market_cap >= boundary else "small"
            else:
                cap = explicit_cap

            drop_th = entry.get("threshold") or (large_th if cap == "large" else small_th)
            rise_th = drop_th

            state.tickers[sym] = TickerState(
                symbol=sym, name=name, market_cap=market_cap, cap=cap,
                drop_threshold=drop_th, rise_threshold=rise_th, enabled=True,
            )
            log.info(f"  {sym:6s} {name:20s} 市值=${market_cap/1e9:7.2f}B  分类={cap}  阈值={drop_th*100:.1f}%")

        # 如果是 v1 迁移，把旧阈值/启用覆盖叠加上去
        state.apply_v1_overrides()
        state.save_settings()

    state.load_runtime_state()
    return state


# ---- 监控循环 ----
async def monitor_loop(state: AppState, cfg: dict, notifier: Optional[EmailNotifier]):
    poll = cfg["poll_interval"]
    log.info(f"监控循环启动，轮询间隔 {poll}s")

    while True:
        try:
            now_et = datetime.now(ET)
            today_et = now_et.strftime("%Y-%m-%d")
            state.reset_if_new_day(today_et)
            state.market_open = is_market_open(cfg, now_et)

            if not state.market_open:
                state.last_poll_status = "market_closed"
                await asyncio.sleep(min(poll, 60))
                continue

            symbols = list(state.tickers.keys())
            # yfinance 是同步阻塞，扔到线程池
            prices = await asyncio.to_thread(fetch_prices, symbols)

            if not prices:
                state.last_poll_status = "error"
                await asyncio.sleep(poll)
                continue

            for sym, q in prices.items():
                t = state.tickers[sym]
                # 先用 yfinance 批量返回的 high/low 同步极值（更准确）
                if q["high"] > t.day_high:
                    t.day_high = q["high"]
                    t.drop_armed = True
                if q["low"] < t.day_low:
                    t.day_low = q["low"]
                    t.rise_armed = True
                # 再用最新成交价喂状态机做触发判断
                events = t.update(q["last"], q["ts"])

                for ev in events:
                    log.warning(
                        f"⚠️ {ev['type'].upper()} {sym} {t.name} "
                        f"极值={ev['extreme_price']:.4f} 现价={ev['current_price']:.4f} "
                        f"幅度={ev['pct']*100:.2f}% 阈值={ev['threshold']*100:.2f}%"
                    )
                    state.append_event(ev)
                    if notifier:
                        try:
                            await asyncio.to_thread(_send_event_email, notifier, ev, t)
                        except Exception as e:
                            log.error(f"邮件发送失败 {sym}: {e}")

            state.last_poll_at = now_et.isoformat()
            state.last_poll_status = "ok"
            state.save_runtime_state()

        except Exception as e:
            log.exception(f"监控循环异常: {e}")
            state.last_poll_status = "error"

        await asyncio.sleep(poll)


def _send_event_email(notifier: EmailNotifier, ev: dict, t: TickerState):
    cap_label = "大盘" if t.cap == "large" else "小盘"
    if ev["type"] == "drop":
        subject = f"[警报↓] {t.symbol} {t.name} 自高点回撤 {ev['pct']*100:.2f}%"
        action = "回撤"
    else:
        subject = f"[警报↑] {t.symbol} {t.name} 自低点反弹 {ev['pct']*100:.2f}%"
        action = "反弹"

    body_text = (
        f"{t.symbol} ({t.name}) 触发{action}警报\n\n"
        f"极值价格: ${ev['extreme_price']:.4f}\n"
        f"当前价格: ${ev['current_price']:.4f}\n"
        f"{action}幅度: {ev['pct']*100:.2f}%\n"
        f"阈值 ({cap_label}): {ev['threshold']*100:.2f}%\n"
        f"时间: {ev['ts']}\n"
    )
    color = "#d32f2f" if ev["type"] == "drop" else "#2e7d32"
    arrow = "↓" if ev["type"] == "drop" else "↑"
    body_html = f"""
<html><body style="font-family: -apple-system, sans-serif;">
  <h2 style="color:{color};">{arrow} {t.symbol} {t.name} {action}警报</h2>
  <table style="border-collapse:collapse;">
    <tr><td style="padding:6px 12px;color:#666;">极值价格</td><td style="padding:6px 12px;font-weight:bold;">${ev['extreme_price']:.4f}</td></tr>
    <tr><td style="padding:6px 12px;color:#666;">当前价格</td><td style="padding:6px 12px;font-weight:bold;">${ev['current_price']:.4f}</td></tr>
    <tr><td style="padding:6px 12px;color:#666;">{action}幅度</td><td style="padding:6px 12px;font-weight:bold;color:{color};">{ev['pct']*100:.2f}%</td></tr>
    <tr><td style="padding:6px 12px;color:#666;">阈值 ({cap_label})</td><td style="padding:6px 12px;">{ev['threshold']*100:.2f}%</td></tr>
    <tr><td style="padding:6px 12px;color:#666;">时间</td><td style="padding:6px 12px;">{ev['ts']}</td></tr>
  </table>
</body></html>"""
    notifier._send(subject, body_text, body_html)


# ---- 主入口 ----
async def main_async(port: int):
    load_dotenv(ENV_PATH)
    cfg = load_config()

    log.info("=" * 60)
    log.info("Stock Monitor 启动")

    state = init_app_state(cfg)

    try:
        notifier = EmailNotifier()
        log.info("邮件通知器初始化成功")
    except Exception as e:
        log.warning(f"邮件通知器初始化失败（继续运行，仅前端报警）: {e}")
        notifier = None

    # FastAPI app
    app = build_app(state)

    config = uvicorn.Config(
        app, host="0.0.0.0", port=port, log_level="info",
        access_log=False,
    )
    server = uvicorn.Server(config)

    # 同时跑监控循环和 HTTP 服务
    monitor_task = asyncio.create_task(monitor_loop(state, cfg, notifier))
    server_task = asyncio.create_task(server.serve())

    log.info(f"HTTP 服务启动: http://localhost:{port}")
    log.info("监控循环就绪，盘外会 idle，等盘开。")

    done, pending = await asyncio.wait(
        [monitor_task, server_task],
        return_when=asyncio.FIRST_COMPLETED,
    )
    for task in pending:
        task.cancel()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8787)))
    args = parser.parse_args()
    try:
        asyncio.run(main_async(args.port))
    except KeyboardInterrupt:
        log.info("收到中断，退出")


if __name__ == "__main__":
    main()
