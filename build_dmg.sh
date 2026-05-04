#!/bin/bash
# 构建 StockMonitor.dmg 安装镜像
# 用法: ./build_dmg.sh [version]

set -e
VERSION="${1:-1.0.0}"

ROOT="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
DIST="$ROOT/dist"
STAGING="$DIST/staging"
DMG_NAME="StockMonitor-$VERSION.dmg"
DMG_PATH="$DIST/$DMG_NAME"
VOL_NAME="StockMonitor"

GREEN='\033[0;32m'; BOLD='\033[1m'; NC='\033[0m'
info() { echo -e "${GREEN}[✓]${NC} $1"; }
step() { echo -e "\n${BOLD}>>>${NC} $1"; }

step "清理旧的产物"
rm -rf "$DIST"
mkdir -p "$STAGING/stock-monitor"
info "目录已重置: $DIST"

step "复制源码到 staging（排除敏感文件 + venv）"
# 用 rsync 排除掉用户私有数据
rsync -a \
    --exclude='.env' \
    --exclude='.venv' \
    --exclude='logs' \
    --exclude='state.json' \
    --exclude='events.log' \
    --exclude='settings.json' \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    --exclude='.DS_Store' \
    --exclude='.claude' \
    --exclude='.git' \
    --exclude='dist' \
    --exclude='installer' \
    --exclude='build_dmg.sh' \
    --exclude='*.dmg' \
    --exclude='com.user.stockmonitor.plist' \
    "$ROOT/" "$STAGING/stock-monitor/"
info "源码已复制（共 $(find "$STAGING/stock-monitor" -type f | wc -l | tr -d ' ') 个文件）"

step "复制安装器脚本"
cp "$ROOT/installer/Install.command" "$STAGING/Install.command"
cp "$ROOT/installer/Uninstall.command" "$STAGING/Uninstall.command"
cp "$ROOT/installer/README.txt" "$STAGING/README.txt"
cp "$ROOT/installer/com.user.stockmonitor.plist.template" "$STAGING/com.user.stockmonitor.plist.template"
chmod +x "$STAGING/Install.command" "$STAGING/Uninstall.command"
info "安装器已就位"

step "校验：.env / state.json / events.log 不在 staging"
LEAKED=$(find "$STAGING" \( -name ".env" -o -name "state.json" -o -name "events.log" \) 2>/dev/null || true)
if [ -n "$LEAKED" ]; then
    echo "❌ 发现敏感文件泄露！中止打包："
    echo "$LEAKED"
    exit 1
fi
info "✓ 无敏感文件泄露"

step "用 hdiutil 制作 DMG"
hdiutil create \
    -volname "$VOL_NAME" \
    -srcfolder "$STAGING" \
    -ov \
    -format UDZO \
    "$DMG_PATH" \
    > /dev/null
SIZE=$(du -h "$DMG_PATH" | cut -f1)
info "DMG 已生成: $DMG_PATH ($SIZE)"

step "完成"
echo ""
echo "  📦 $DMG_PATH"
echo "  📏 大小: $SIZE"
echo ""
echo "  挂载验证: open $DMG_PATH"
echo "  发布: gh release create v$VERSION $DMG_PATH"
echo ""
