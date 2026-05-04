#!/bin/bash
# Stock Monitor 卸载脚本
set -e
APP_DIR="$HOME/Applications/StockMonitor"
PLIST_DST="$HOME/Library/LaunchAgents/com.user.stockmonitor.plist"

GREEN='\033[0;32m'; YELLOW='\033[0;33m'; NC='\033[0m'
info() { echo -e "${GREEN}[✓]${NC} $1"; }
warn() { echo -e "${YELLOW}[!]${NC} $1"; }

clear
echo "==========================================="
echo "  Stock Monitor 卸载程序"
echo "==========================================="
echo ""

# 停止 launchd
if [ -f "$PLIST_DST" ]; then
    launchctl unload "$PLIST_DST" 2>/dev/null || true
    rm -f "$PLIST_DST"
    info "已停止 launchd 服务并删除配置"
else
    warn "launchd 配置不存在（可能已经卸载过了）"
fi

# 询问是否删除应用文件夹（含数据）
if [ -d "$APP_DIR" ]; then
    REPLY=$(osascript << 'EOF'
button returned of (display dialog "是否同时删除 ~/Applications/StockMonitor 文件夹？

⚠️ 这会删除：
  • 所有源码
  • Python 虚拟环境
  • 您的 .env 邮件配置
  • settings.json (股票列表 + 阈值)
  • events.log (历史警报记录)
  • logs/" buttons {"取消", "保留数据", "全部删除"} default button "保留数据" with title "Stock Monitor 卸载")
EOF
)
    if [ "$REPLY" = "全部删除" ]; then
        rm -rf "$APP_DIR"
        info "已删除 $APP_DIR"
    else
        warn "保留 $APP_DIR （只是停止了服务）"
    fi
fi

echo ""
echo "==========================================="
echo "  卸载完成"
echo "==========================================="
echo ""

osascript -e 'display notification "Stock Monitor 已卸载" with title "Stock Monitor"'

read -p "按 Enter 关闭..."
