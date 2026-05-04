"""FastAPI HTTP 服务：提供前端访问的 REST API + 静态文件"""
from __future__ import annotations  # 启用 PEP 604 type hints in 3.9
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Body
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app_state import AppState

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"


class GlobalThresholdsPayload(BaseModel):
    drop_large: Optional[float] = Field(None, ge=0, le=1)
    drop_small: Optional[float] = Field(None, ge=0, le=1)
    rise_large: Optional[float] = Field(None, ge=0, le=1)
    rise_small: Optional[float] = Field(None, ge=0, le=1)
    apply_to_all: bool = False


class TickerUpdatePayload(BaseModel):
    drop_threshold: Optional[float] = Field(None, ge=0, le=1)
    rise_threshold: Optional[float] = Field(None, ge=0, le=1)
    enabled: Optional[bool] = None


class TickerAddPayload(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=20)
    name: Optional[str] = Field(None, max_length=80)


def build_app(state: AppState) -> FastAPI:
    app = FastAPI(title="Stock Monitor")

    @app.get("/api/state")
    async def get_state():
        return state.snapshot()

    @app.get("/api/events")
    async def get_events(limit: int = 200):
        evs = list(state.events)[:limit]
        return {"events": evs}

    @app.post("/api/settings/global")
    async def update_global(payload: GlobalThresholdsPayload):
        await state.update_global_thresholds(
            drop_large=payload.drop_large,
            drop_small=payload.drop_small,
            rise_large=payload.rise_large,
            rise_small=payload.rise_small,
            apply_to_all=payload.apply_to_all,
        )
        return state.snapshot()

    @app.post("/api/settings/ticker/{symbol}")
    async def update_ticker(symbol: str, payload: TickerUpdatePayload):
        try:
            await state.update_ticker(
                symbol=symbol,
                drop_threshold=payload.drop_threshold,
                rise_threshold=payload.rise_threshold,
                enabled=payload.enabled,
            )
        except KeyError:
            raise HTTPException(404, f"未知 symbol: {symbol}")
        return state.tickers[symbol].to_dict()

    @app.post("/api/tickers")
    async def add_ticker(payload: TickerAddPayload):
        try:
            t = await state.add_ticker(payload.symbol, payload.name)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except RuntimeError as e:
            raise HTTPException(500, str(e))
        return t.to_dict()

    @app.delete("/api/tickers/{symbol}")
    async def delete_ticker(symbol: str):
        try:
            await state.remove_ticker(symbol)
        except KeyError:
            raise HTTPException(404, f"未知 symbol: {symbol}")
        return {"ok": True, "removed": symbol.upper()}

    # 静态前端
    if WEB_DIR.exists():
        @app.get("/")
        async def index():
            return FileResponse(WEB_DIR / "index.html")

        app.mount("/web", StaticFiles(directory=str(WEB_DIR)), name="web")

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "status": state.last_poll_status}

    return app
