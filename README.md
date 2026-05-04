# Stock Monitor

> 本地跑的美股盘中实时监控。盘中追踪当日**最高/最低**点，一旦出现回撤或反弹达到阈值，邮件警报 + Web UI 显示。

[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-macOS%2012%2B-lightgrey.svg)]()
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)]()

![dashboard preview](https://img.shields.io/badge/Web%20UI-localhost%3A8787-success)

## 📦 一键安装（推荐）

1. 去 [Releases](../../releases/latest) 下载最新 `StockMonitor-x.y.z.dmg`
2. 双击挂载，里面有：
   - `Install.command` — 双击运行（首次会被 macOS 拦：右键 → 打开 → 确认）
   - `Uninstall.command` — 双击卸载
3. 安装时会弹两个对话框让你输入 Gmail 邮箱 + [应用专用密码](https://myaccount.google.com/apppasswords)
4. 安装完成后浏览器自动打开 `http://localhost:8787`

> 系统要求：**macOS 12+**（自带 Python 3.9）。低版本需要 `brew install python3`。

## 功能

- 盘中（美东 09:30-16:00）每 60 秒拉一次行情
- **回撤警报**：从当日最高点跌幅 ≥ 阈值（大盘 2% / 小盘 4%）
- **反弹警报**：从当日最低点涨幅 ≥ 阈值（大盘 2% / 小盘 4%）
- 状态机：触发后必须**创新极值**才能再次触发，避免刷屏；跨日重置
- 启动时按市值（$10B 边界）自动分类大/小盘
- **Web UI** 实时查看状态、修改阈值、看今日警报历史
- Gmail SMTP 发邮件
- launchd 守护：开机自启 + 崩溃自动重启

## 文件结构

```
stock-monitor/
├── monitor.py        # 主程序：监控循环 + HTTP 服务
├── state_machine.py  # 每只股票的状态机
├── app_state.py      # 全局状态，监控/HTTP 共享
├── server.py         # FastAPI 路由
├── notifier.py       # 邮件
├── config.yaml       # 启动配置（股票列表、市值边界等，重启生效）
├── settings.json     # 用户阈值（API 实时改动，热生效）
├── state.json        # 当日 dayHigh/dayLow（重启不丢）
├── events.log        # 历史警报追加日志
├── .env              # SMTP 凭据（600 权限）
├── web/              # 前端
│   ├── index.html
│   └── app.js
├── logs/             # 运行日志
├── com.user.stockmonitor.plist
└── .venv/            # Python 虚拟环境
```

## 快速开始

### 1. 装依赖

```bash
cd /Users/shenmingjie/Documents/trading/stock-monitor
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 配置

`.env` 已经有 Gmail SMTP 凭据；`config.yaml` 是股票列表。如要加股票，编辑 `config.yaml` 的 `tickers`。

### 3. 手动跑一次（测试）

```bash
source .venv/bin/activate
python monitor.py --port 8787
```

启动后：
- 浏览器打开 **http://localhost:8787** 看 UI
- 终端会打印每只股票的市值分类
- 盘外会提示"已收盘"，盘中自动开拉

`Ctrl+C` 停止。

### 4. 设置开机自启（launchd）

```bash
ln -sf /Users/shenmingjie/Documents/trading/stock-monitor/com.user.stockmonitor.plist \
  ~/Library/LaunchAgents/com.user.stockmonitor.plist

launchctl load ~/Library/LaunchAgents/com.user.stockmonitor.plist
launchctl list | grep stockmonitor
```

之后开机自动启动，崩溃自动重启，HTTP 服务永远在 `http://<mac-mini-ip>:8787`。

### 卸载

```bash
launchctl unload ~/Library/LaunchAgents/com.user.stockmonitor.plist
rm ~/Library/LaunchAgents/com.user.stockmonitor.plist
```

### 重启服务（改了 config.yaml 后）

```bash
launchctl kickstart -k gui/$(id -u)/com.user.stockmonitor
```

> 改 `settings.json`（阈值/启用）通过 Web UI 操作即可，不需要重启。

## Web UI 功能

打开 `http://localhost:8787`：

- **顶部状态条**：运行中 / 盘外 / 错误，当前美东日期，最后一次轮询时间
- **全局阈值**：大/小盘的下跌/上涨阈值，可勾选"覆盖所有股票自定义"批量应用
- **今日警报**：实时刷新，显示触发时间、类型、代码、极值/现价、幅度
- **股票列表**：每只股票当前价、日高、日低、回撤%、反弹%、自定义阈值、武装/已触发态、启用开关、保存按钮

每 5 秒自动刷新。修改阈值后点"保存"，**不需要重启服务**——下一次轮询直接用新阈值。

## 状态机语义

每只股票维护两个独立状态机：**回撤** 和 **反弹**。

```
状态：armed（武装中，可触发）  ←→  triggered（已触发，等待复位）

回撤状态机：
  - 每次拉到新价 → 更新 dayHigh（若创新高）
  - 创新高 → armed = True（重置武装）
  - armed=True 且 (dayHigh - price)/dayHigh ≥ 阈值 → 警报，armed = False

反弹状态机对称（dayLow + 上涨幅度）。
```

意味着：每个"高点"（或"低点”）对应**一次警报机会**。要再触发，必须先创新高/新低重置武装。

## 远程访问（局域网）

mac mini 的局域网 IP 假如是 `192.168.1.50`，那其他设备打开 `http://192.168.1.50:8787` 就能看 UI。
检查防火墙没拦 8787 端口。

## 日志

- `logs/monitor.log` — 程序运行日志（INFO 级，含每次轮询、触发警报）
- `logs/launchd.out.log` / `logs/launchd.err.log` — launchd 抓的标准输出/错误
- `events.log` — 警报事件追加日志（一行一个 JSON）

实时查看：

```bash
tail -f logs/monitor.log
```

## 故障排查

- **没收到启动邮件** → 检查 `.env` 里 `SMTP_PASSWORD` 是不是 16 位 App Password（不是 Google 密码）
- **市值都是 0** → yfinance 偶尔返回 None，重启就好
- **盘中收不到警报** → 看 `logs/monitor.log` 里有没有 `轮询 @ ...` 这行；没有的话检查时区
- **想清掉今天已触发记录** → 删 `state.json` 重启
- **Web UI 改了阈值不生效** → 看 `settings.json` 是否更新；若已更新，下次轮询自动应用

## 安全

- `.env` 设了 600 权限（只有你能读）
- `.gitignore` 排除了 `.env`、`logs/`、`state.json`、`events.log`
- App Password 泄露后随时去 https://myaccount.google.com/apppasswords 撤销重发
- HTTP 服务监听 `0.0.0.0:8787`，**没有鉴权**——仅限局域网。如果暴露公网请加反向代理 + Basic Auth
