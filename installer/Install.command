#!/bin/bash
# Stock Monitor 一键安装脚本
# 双击运行，自动建 venv → 装依赖 → 写 .env → 注册 launchd → 打开 Web UI

set -e
DMG_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
APP_DIR="$HOME/Applications/StockMonitor"
PLIST_DST="$HOME/Library/LaunchAgents/com.user.stockmonitor.plist"

# 漂亮一点的日志
GREEN='\033[0;32m'; YELLOW='\033[0;33m'; RED='\033[0;31m'; BOLD='\033[1m'; NC='\033[0m'
info()  { echo -e "${GREEN}[✓]${NC} $1"; }
warn()  { echo -e "${YELLOW}[!]${NC} $1"; }
error() { echo -e "${RED}[✗]${NC} $1"; }
step()  { echo -e "\n${BOLD}>>>${NC} $1"; }

clear
echo -e "${BOLD}===========================================${NC}"
echo -e "${BOLD}  Stock Monitor 安装程序${NC}"
echo -e "${BOLD}===========================================${NC}\n"

# 1. 检查 Python 3.9+
step "检查 Python 3"
if ! command -v python3 &> /dev/null; then
    error "未找到 python3。请先安装 Python 3.9+"
    osascript -e 'display alert "未找到 Python 3" message "请先安装 Python 3.9+。\n推荐: brew install python3" as critical'
    exit 1
fi
PYTHON_VER=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
info "Python $PYTHON_VER"
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then
    error "Python 版本过低（需要 3.9+）"
    exit 1
fi

# 2. 复制项目到 ~/Applications/StockMonitor
step "安装到 $APP_DIR"
if [ -d "$APP_DIR" ]; then
    warn "$APP_DIR 已存在，将覆盖（保留 .env 和 state.json）"
    # 备份用户数据
    [ -f "$APP_DIR/.env" ] && cp "$APP_DIR/.env" /tmp/.stockmonitor.env.bak
    [ -f "$APP_DIR/settings.json" ] && cp "$APP_DIR/settings.json" /tmp/.stockmonitor.settings.bak
    [ -f "$APP_DIR/state.json" ] && cp "$APP_DIR/state.json" /tmp/.stockmonitor.state.bak
    [ -d "$APP_DIR/.venv" ] && KEEP_VENV=1 || KEEP_VENV=0
fi

mkdir -p "$APP_DIR"
# 用 rsync 复制，排除 .venv（旧的）让重新建
rsync -a --exclude='.venv' --exclude='logs' --exclude='__pycache__' \
      --exclude='*.pyc' --exclude='.DS_Store' \
      "$DMG_DIR/stock-monitor/" "$APP_DIR/"
mkdir -p "$APP_DIR/logs"

# 还原备份
[ -f /tmp/.stockmonitor.env.bak ] && mv /tmp/.stockmonitor.env.bak "$APP_DIR/.env" && info "已保留旧 .env"
[ -f /tmp/.stockmonitor.settings.bak ] && mv /tmp/.stockmonitor.settings.bak "$APP_DIR/settings.json" && info "已保留旧 settings.json"
[ -f /tmp/.stockmonitor.state.bak ] && mv /tmp/.stockmonitor.state.bak "$APP_DIR/state.json"
info "源码已复制"

# 3. 建 venv
step "创建 Python 虚拟环境"
cd "$APP_DIR"
if [ ! -d "$APP_DIR/.venv" ]; then
    python3 -m venv .venv
    info "venv 已创建"
fi

# 4. 装依赖
step "安装 Python 依赖（首次约需 1-2 分钟）"
.venv/bin/pip install --upgrade pip --quiet
.venv/bin/pip install -r requirements.txt --quiet
info "依赖安装完成"

# 5. 配置 .env（仅当不存在时）
if [ ! -f "$APP_DIR/.env" ]; then
    step "配置 Gmail SMTP"
    echo "需要 Gmail 应用专用密码（不是账号密码）"
    echo "生成方法: https://myaccount.google.com/apppasswords"
    echo ""

    USER_EMAIL=$(osascript << 'EOF'
text returned of (display dialog "请输入 Gmail 邮箱地址（用于发送和接收警报）:" default answer "" with title "Stock Monitor 配置 1/2")
EOF
)

    APP_PASSWORD=$(osascript << 'EOF'
text returned of (display dialog "请输入 Gmail 应用专用密码（16 位）:

注意：这不是您的 Google 账号密码。
请去 https://myaccount.google.com/apppasswords 生成。" default answer "" with title "Stock Monitor 配置 2/2" with hidden answer)
EOF
)

    # 去掉空格
    APP_PASSWORD=$(echo "$APP_PASSWORD" | tr -d ' ')

    cat > "$APP_DIR/.env" << EOF
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=$USER_EMAIL
SMTP_PASSWORD=$APP_PASSWORD
EMAIL_TO=$USER_EMAIL
EMAIL_FROM_NAME=Stock Monitor
EOF
    chmod 600 "$APP_DIR/.env"
    info "邮件凭据已写入 .env (仅本机可读)"
fi

# 6. 生成 launchd plist (替换路径)
step "注册开机自启 (launchd)"
mkdir -p "$HOME/Library/LaunchAgents"
sed "s|__APP_DIR__|$APP_DIR|g" "$DMG_DIR/com.user.stockmonitor.plist.template" > "$PLIST_DST"

# 卸载旧的（如果存在）
launchctl unload "$PLIST_DST" 2>/dev/null || true
launchctl load "$PLIST_DST"
info "launchd 已加载，开机自启已开启"

# 7. 等服务起来
step "启动服务"
echo -n "等待端口 8787 就绪..."
for i in $(seq 1 30); do
    if curl -s http://localhost:8787/healthz > /dev/null 2>&1; then
        echo " ✓"
        break
    fi
    sleep 1
    echo -n "."
done

# 8. 打开浏览器
open http://localhost:8787

# 9. 完成
echo ""
echo -e "${GREEN}${BOLD}===========================================${NC}"
echo -e "${GREEN}${BOLD}  ✓ 安装完成${NC}"
echo -e "${GREEN}${BOLD}===========================================${NC}"
echo ""
echo "  Web UI:   http://localhost:8787"
echo "  应用目录: $APP_DIR"
echo "  日志:     $APP_DIR/logs/monitor.log"
echo ""
echo "  开机自启已开启。重启 Mac 后服务会自动运行。"
echo "  即使 Mac 熄屏，监控也会继续（前提是没进入睡眠）。"
echo ""
echo "  如果 Mac 经常睡眠导致漏报，可以在 系统设置 → 节能 里"
echo "  把 \"自动休眠\" 关掉（mac mini 不影响日常使用）。"
echo ""

osascript -e 'display notification "Web UI 已打开 http://localhost:8787" with title "Stock Monitor" subtitle "安装完成"'

read -p "按 Enter 关闭此窗口..."
