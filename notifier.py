"""邮件警报发送"""
import os
import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import formataddr
from datetime import datetime

log = logging.getLogger(__name__)


class EmailNotifier:
    def __init__(self):
        self.host = os.environ["SMTP_HOST"]
        self.port = int(os.environ["SMTP_PORT"])
        self.user = os.environ["SMTP_USER"]
        self.password = os.environ["SMTP_PASSWORD"]
        self.to = os.environ["EMAIL_TO"]
        self.from_name = os.environ.get("EMAIL_FROM_NAME", "Stock Monitor")

    def send_drawdown_alert(self, symbol, name, day_high, current_price,
                            drawdown_pct, threshold_pct, cap_label, ts):
        subject = f"[警报] {symbol} {name} 自高点回撤 {drawdown_pct*100:.2f}%"
        body_html = self._render_html(symbol, name, day_high, current_price,
                                       drawdown_pct, threshold_pct, cap_label, ts)
        body_text = (
            f"{symbol} ({name}) 触发回撤警报\n\n"
            f"当日最高价: ${day_high:.4f}\n"
            f"当前价格:   ${current_price:.4f}\n"
            f"回撤幅度:   {drawdown_pct*100:.2f}%\n"
            f"阈值 ({cap_label}): {threshold_pct*100:.2f}%\n"
            f"时间:       {ts}\n"
        )
        self._send(subject, body_text, body_html)

    def send_startup(self, classified):
        subject = "[启动] Stock Monitor 已上线"
        lines = ["监控器已启动，本次会话标的分类：\n"]
        large = [t for t in classified if t["cap"] == "large"]
        small = [t for t in classified if t["cap"] == "small"]
        lines.append(f"\n大盘股 (2% 阈值, {len(large)} 只):")
        for t in large:
            lines.append(f"  {t['symbol']:6s} {t['name']}  市值=${t['market_cap']/1e9:.1f}B")
        lines.append(f"\n小盘股 (4% 阈值, {len(small)} 只):")
        for t in small:
            lines.append(f"  {t['symbol']:6s} {t['name']}  市值=${t['market_cap']/1e9:.1f}B")
        body_text = "\n".join(lines)
        self._send(subject, body_text, f"<pre>{body_text}</pre>")

    def _render_html(self, symbol, name, day_high, current, dd, th, cap, ts):
        return f"""
<html><body style="font-family: -apple-system, sans-serif;">
  <h2 style="color:#d32f2f;">⚠️ {symbol} {name} 回撤警报</h2>
  <table style="border-collapse:collapse;">
    <tr><td style="padding:6px 12px;color:#666;">当日最高</td><td style="padding:6px 12px;font-weight:bold;">${day_high:.4f}</td></tr>
    <tr><td style="padding:6px 12px;color:#666;">当前价格</td><td style="padding:6px 12px;font-weight:bold;">${current:.4f}</td></tr>
    <tr><td style="padding:6px 12px;color:#666;">回撤幅度</td><td style="padding:6px 12px;font-weight:bold;color:#d32f2f;">{dd*100:.2f}%</td></tr>
    <tr><td style="padding:6px 12px;color:#666;">阈值 ({cap})</td><td style="padding:6px 12px;">{th*100:.2f}%</td></tr>
    <tr><td style="padding:6px 12px;color:#666;">时间</td><td style="padding:6px 12px;">{ts}</td></tr>
  </table>
</body></html>"""

    def _send(self, subject, text_body, html_body):
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = formataddr((self.from_name, self.user))
        msg["To"] = self.to
        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))
        with smtplib.SMTP(self.host, self.port, timeout=30) as s:
            s.starttls()
            s.login(self.user, self.password)
            s.send_message(msg)
        log.info(f"邮件已发送: {subject}")
