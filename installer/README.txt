==========================================
  Stock Monitor 安装说明
==========================================

【是什么】
美股盘中实时监控工具：当某只股票从当日最高点回撤 / 最低点反弹
达到设定阈值（大盘 2% / 小盘 4%）时，邮件警报 + Web UI 显示。

【安装】

1. 双击 Install.command
   - 第一次会被 macOS 拦：右键点击 → 选「打开」→ 确认打开
   - 终端会弹出，自动跑安装流程
   - 大约需要 1-2 分钟（要装 Python 依赖）

2. 中途会弹出两个对话框：
   - 输入您的 Gmail 邮箱地址
   - 输入 Gmail 应用专用密码（16 位）

   ⚠️ 应用专用密码 ≠ Google 账号密码
   生成方法（必须先开两步验证）：
   https://myaccount.google.com/apppasswords

3. 安装完成后浏览器自动打开 http://localhost:8787

【访问 Web UI】

  http://localhost:8787

  局域网内其他设备（手机/笔电）也能访问：
  http://<这台 Mac 的局域网 IP>:8787

【卸载】
  双击 Uninstall.command

【系统要求】
  macOS 12+ (自带 Python 3.9)
  - 如果 macOS 11 或更低，需要先 brew install python3

【熄屏 / 睡眠注意】
  Mac 熄屏不影响监控（屏幕关，CPU 还在）
  但 Mac 睡眠会暂停一切：
  - 笔记本：合上盖子会睡，建议设置外接电源时不睡眠
  - mac mini：默认不睡，没问题
  系统设置 → 电池 / 节能 → 把"使屏幕进入睡眠"和"防止电脑自动休眠"按需调整

【更多文档】
  GitHub: https://github.com/smjhhhh/stock-monitor

【故障排查】
  • 双击 .command 提示"无法打开" → 右键 → 打开 → 确认
  • 安装后 8787 端口打不开 → 看 ~/Applications/StockMonitor/logs/monitor.log
  • 收不到邮件 → 检查 Gmail 应用专用密码是否填错（16 位无空格）
  • 想重置今日警报记录 → 删除 ~/Applications/StockMonitor/state.json 后重启服务
