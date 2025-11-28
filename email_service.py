"""
邮件服务模块
提供邮件发送、验证码管理等功能
"""

import os
import logging
import random
import string
import smtplib
from datetime import datetime, timedelta
from typing import Tuple, Optional, List
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.header import Header

from .config import settings
from .redis_client import get_redis

logger = logging.getLogger(__name__)


class EmailService:
    """邮件服务类 - 改进版"""

    def __init__(self):
        """初始化邮件服务"""
        self.smtp_host = settings.smtp_host
        self.smtp_port = settings.smtp_port
        self.smtp_user = settings.smtp_user
        self.smtp_password = settings.smtp_password
        self.smtp_use_ssl = settings.smtp_use_ssl
        self.smtp_use_tls = settings.smtp_use_tls
        self.from_email = settings.smtp_from_email
        self.from_name = settings.smtp_from_name
        self.timeout = settings.email_timeout

        # Mock 模式（用于测试）
        self.mock_mode = os.getenv("FORCE_EMAIL_MOCK", "false").lower() == "true"

        # 验证码配置
        self.code_length = 6
        self.code_expire_seconds = 300  # 5分钟

    def _get_smtp_connection(self) -> Optional[smtplib.SMTP]:
        """
        获取 SMTP 连接

        Returns:
            SMTP 连接对象或 None
        """
        try:
            if self.smtp_use_ssl:
                # SSL 连接（QQ 邮箱使用 465 端口）
                server = smtplib.SMTP_SSL(
                    self.smtp_host,
                    self.smtp_port,
                    timeout=self.timeout
                )
            else:
                # 普通连接
                server = smtplib.SMTP(
                    self.smtp_host,
                    self.smtp_port,
                    timeout=self.timeout
                )

                # 如果需要 TLS
                if self.smtp_use_tls:
                    server.starttls()

            # 登录
            server.login(self.smtp_user, self.smtp_password)

            logger.debug(f"✅ SMTP connection established: {self.smtp_host}:{self.smtp_port}")
            return server

        except smtplib.SMTPAuthenticationError as e:
            logger.error(f"❌ SMTP authentication failed: {e}")
            logger.error("请检查 SMTP 用户名和密码（QQ邮箱需要使用授权码）")
        except smtplib.SMTPConnectError as e:
            logger.error(f"❌ SMTP connection failed: {e}")
            logger.error(f"无法连接到 {self.smtp_host}:{self.smtp_port}")
        except Exception as e:
            logger.error(f"❌ SMTP connection error: {e}")

        return None

    def send_email(
            self,
            to_email: str,
            subject: str,
            content: str,
            content_type: str = "plain",
            cc: Optional[List[str]] = None,
            bcc: Optional[List[str]] = None
    ) -> bool:
        """
        发送邮件

        Args:
            to_email: 收件人邮箱
            subject: 邮件主题
            content: 邮件内容
            content_type: 内容类型 (plain/html)
            cc: 抄送列表
            bcc: 密送列表

        Returns:
            是否发送成功
        """
        # Mock 模式
        if self.mock_mode:
            logger.info(f"🔧 [Mock] Email to {to_email}: {subject}")
            return True

        # 验证配置
        if not all([self.smtp_host, self.smtp_user, self.smtp_password]):
            logger.warning("❌ SMTP configuration incomplete")
            logger.warning("请在 .env 文件中配置: SMTP_HOST, SMTP_USER, SMTP_PASSWORD")
            return False

        try:
            # 创建邮件对象
            msg = MIMEMultipart('alternative')
            msg['From'] = f"{self.from_name} <{self.from_email}>"
            msg['To'] = to_email
            msg['Subject'] = Header(subject, 'utf-8')

            # 添加抄送
            if cc:
                msg['Cc'] = ', '.join(cc)

            # 添加邮件内容
            if content_type == "html":
                part = MIMEText(content, "html", "utf-8")
            else:
                part = MIMEText(content, "plain", "utf-8")

            msg.attach(part)

            # 收件人列表
            recipients = [to_email]
            if cc:
                recipients.extend(cc)
            if bcc:
                recipients.extend(bcc)

            # 获取 SMTP 连接
            server = self._get_smtp_connection()
            if not server:
                return False

            # 发送邮件
            server.send_message(msg)
            server.quit()

            logger.info(f"✅ Email sent successfully: to={to_email}, subject={subject}")
            return True

        except smtplib.SMTPRecipientsRefused as e:
            logger.error(f"❌ Email recipients refused: {e}")
        except smtplib.SMTPDataError as e:
            logger.error(f"❌ Email data error: {e}")
        except Exception as e:
            logger.error(f"❌ Email sending failed: {str(e)[:200]}")

        return False

    def send_verification_code(
            self,
            to_email: str,
            username: Optional[str] = None
    ) -> Tuple[bool, str]:
        """
        发送验证码邮件

        Args:
            to_email: 收件人邮箱
            username: 用户名（可选）

        Returns:
            (是否成功, 验证码)
        """
        # 生成验证码
        code = ''.join(random.choices(string.digits, k=self.code_length))

        # 邮件主题
        subject = f"【{settings.app_name}】邮箱验证码"

        # 邮件内容（纯文本）
        greeting = f"亲爱的 {username}，\n\n" if username else "您好！\n\n"

        content = f"""{greeting}您的 {settings.app_name} 验证码是：

{code}

验证码有效期为 {self.code_expire_seconds // 60} 分钟，请及时使用。
如非本人操作，请忽略此邮件。

---
{settings.app_name} 团队
"""

        # HTML 内容（更美观）
        content_html = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <style>
        body {{ font-family: 'Microsoft YaHei', Arial, sans-serif; line-height: 1.6; color: #333; }}
        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
        .header {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 30px; text-align: center; border-radius: 10px 10px 0 0; }}
        .content {{ background: #f8f9fa; padding: 30px; }}
        .code {{ 
            font-size: 32px; 
            font-weight: bold; 
            color: #667eea; 
            padding: 20px; 
            background: white; 
            border-radius: 8px;
            text-align: center;
            margin: 20px 0;
            letter-spacing: 5px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
        }}
        .footer {{ background: #e9ecef; padding: 20px; text-align: center; color: #666; font-size: 12px; border-radius: 0 0 10px 10px; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>📧 邮箱验证</h1>
        </div>
        <div class="content">
            <p>{greeting if username else "您好！"}</p>
            <p>您的 <strong>{settings.app_name}</strong> 验证码是：</p>
            <div class="code">{code}</div>
            <p style="color: #dc3545;">⏰ 验证码有效期为 <strong>{self.code_expire_seconds // 60} 分钟</strong>，请尽快完成验证。</p>
            <p>如果这不是您的操作，请忽略此邮件。</p>
        </div>
        <div class="footer">
            <p>此邮件由系统自动发送，请勿直接回复。</p>
            <p>© {datetime.now().year} {settings.app_name} - 企业级数据分析平台</p>
        </div>
    </div>
</body>
</html>
"""

        # 保存验证码到 Redis
        redis_client = get_redis()
        if redis_client:
            try:
                redis_key = f"verify_code:{to_email}"
                redis_client.setex(redis_key, self.code_expire_seconds, code)
                logger.debug(f"Verification code saved to Redis: {redis_key}")
            except Exception as e:
                logger.warning(f"Failed to save verification code to Redis: {e}")

        # 发送邮件（尝试发送 HTML，失败则发送纯文本）
        success = self.send_email(to_email, subject, content_html, "html")

        if not success:
            logger.warning("HTML email failed, trying plain text...")
            success = self.send_email(to_email, subject, content, "plain")

        if success:
            logger.info(f"✅ Verification code sent: {code} -> {to_email}")
        else:
            logger.warning(f"❌ Failed to send verification code to {to_email}")

        return success, code

    def check_verification_code(self, email: str, code: str) -> bool:
        """
        验证验证码

        Args:
            email: 邮箱
            code: 验证码

        Returns:
            是否验证通过
        """
        redis_client = get_redis()
        if not redis_client:
            logger.warning("❌ Redis not available, cannot verify code")
            return False

        try:
            redis_key = f"verify_code:{email}"
            stored_code = redis_client.get(redis_key)

            if stored_code and stored_code.decode('utf-8') == code:
                # 验证成功后删除验证码
                redis_client.delete(redis_key)
                logger.info(f"✅ Verification code validated: {email}")
                return True

            logger.warning(f"❌ Invalid verification code: {email}")
            return False

        except Exception as e:
            logger.error(f"❌ Error checking verification code: {e}")
            return False

    def send_welcome_email(self, to_email: str, username: str) -> bool:
        """
        发送欢迎邮件

        Args:
            to_email: 收件人邮箱
            username: 用户名

        Returns:
            是否发送成功
        """
        subject = f"欢迎使用 {settings.app_name} 平台"

        content = f"""亲爱的 {username}，

欢迎注册 {settings.app_name} 企业数据分析平台！

我们很高兴您加入我们的平台，开始您的数据分析和可视化之旅。

主要功能：
• 多维度数据分析
• 丰富的可视化图表
• 智能预测分析
• 团队协作功能

如有任何问题，请随时联系我们的支持团队。

祝您使用愉快！

---
{settings.app_name} 团队
"""

        content_html = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <style>
        body {{ font-family: 'Microsoft YaHei', Arial, sans-serif; line-height: 1.6; color: #333; }}
        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
        .header {{ background: linear-gradient(135deg, #4facfe 0%, #00f2fe 100%); color: white; padding: 30px; text-align: center; border-radius: 10px 10px 0 0; }}
        .content {{ background: #f8f9fa; padding: 30px; }}
        .feature {{ background: white; padding: 15px; margin: 10px 0; border-left: 4px solid #4facfe; border-radius: 5px; }}
        .footer {{ background: #e9ecef; padding: 20px; text-align: center; color: #666; font-size: 12px; border-radius: 0 0 10px 10px; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>🎉 欢迎加入！</h1>
        </div>
        <div class="content">
            <p>亲爱的 <strong>{username}</strong>，</p>
            <p>欢迎注册 <strong>{settings.app_name}</strong> 企业数据分析平台！</p>
            <p>我们很高兴您加入我们的平台，开始您的数据分析和可视化之旅。</p>

            <h3>主要功能：</h3>
            <div class="feature">📊 多维度数据分析</div>
            <div class="feature">📈 丰富的可视化图表</div>
            <div class="feature">🤖 智能预测分析</div>
            <div class="feature">👥 团队协作功能</div>

            <p>如有任何问题，请随时联系我们的支持团队。</p>
            <p>祝您使用愉快！</p>
        </div>
        <div class="footer">
            <p>此邮件由系统自动发送，请勿直接回复。</p>
            <p>© {datetime.now().year} {settings.app_name} - 企业级数据分析平台</p>
        </div>
    </div>
</body>
</html>
"""

        return self.send_email(to_email, subject, content_html, "html")

    def send_password_reset_email(
            self,
            to_email: str,
            username: str,
            reset_token: str,
            reset_url: Optional[str] = None
    ) -> bool:
        """
        发送密码重置邮件

        Args:
            to_email: 收件人邮箱
            username: 用户名
            reset_token: 重置令牌
            reset_url: 重置链接（可选）

        Returns:
            是否发送成功
        """
        # 如果没有提供重置链接，使用默认格式
        if not reset_url:
            base_url = os.getenv("FRONTEND_URL", "https://your-domain.com")
            reset_url = f"{base_url}/reset-password?token={reset_token}"

        subject = f"【{settings.app_name}】密码重置请求"

        content = f"""亲爱的 {username}，

我们收到了您的密码重置请求。

请点击以下链接重置您的密码：
{reset_url}

或使用以下重置码：
{reset_token}

该链接将在 1 小时后失效。

如果您没有请求重置密码，请忽略此邮件。

---
{settings.app_name} 团队
"""

        content_html = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <style>
        body {{ font-family: 'Microsoft YaHei', Arial, sans-serif; line-height: 1.6; color: #333; }}
        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
        .header {{ background: linear-gradient(135deg, #f093fb 0%, #f5576c 100%); color: white; padding: 30px; text-align: center; border-radius: 10px 10px 0 0; }}
        .content {{ background: #f8f9fa; padding: 30px; }}
        .button {{ 
            display: inline-block;
            padding: 15px 30px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white !important;
            text-decoration: none;
            border-radius: 25px;
            margin: 20px 0;
            font-weight: bold;
            box-shadow: 0 4px 15px rgba(102, 126, 234, 0.4);
        }}
        .token {{ 
            font-size: 18px; 
            font-weight: bold; 
            color: #f5576c; 
            padding: 15px; 
            background: white; 
            border-radius: 8px;
            text-align: center;
            margin: 20px 0;
            word-break: break-all;
        }}
        .footer {{ background: #e9ecef; padding: 20px; text-align: center; color: #666; font-size: 12px; border-radius: 0 0 10px 10px; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>🔐 密码重置</h1>
        </div>
        <div class="content">
            <p>亲爱的 <strong>{username}</strong>，</p>
            <p>我们收到了您的密码重置请求。</p>
            <p style="text-align: center;">
                <a href="{reset_url}" class="button">🔄 重置密码</a>
            </p>
            <p>或复制以下链接到浏览器：</p>
            <p style="color: #666; word-break: break-all; font-size: 12px;">{reset_url}</p>
            <p>重置码（备用）：</p>
            <div class="token">{reset_token}</div>
            <p style="color: #dc3545;">⏰ 该链接将在 <strong>1 小时</strong> 后失效。</p>
            <p style="color: #dc3545;">⚠️ 如果您没有请求重置密码，请忽略此邮件。</p>
        </div>
        <div class="footer">
            <p>此邮件由系统自动发送，请勿直接回复。</p>
            <p>© {datetime.now().year} {settings.app_name} - 企业级数据分析平台</p>
        </div>
    </div>
</body>
</html>
"""

        return self.send_email(to_email, subject, content_html, "html")

    def send_report_notification(
            self,
            to_emails: List[str],
            report_name: str,
            report_url: str,
            generated_by: str
    ) -> bool:
        """
        发送报表通知邮件

        Args:
            to_emails: 收件人列表
            report_name: 报表名称
            report_url: 报表链接
            generated_by: 生成人

        Returns:
            是否发送成功
        """
        subject = f"📊 报表通知：{report_name}"

        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        content_html = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <style>
        body {{ font-family: 'Microsoft YaHei', Arial, sans-serif; line-height: 1.6; color: #333; }}
        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
        .header {{ background: linear-gradient(135deg, #4facfe 0%, #00f2fe 100%); color: white; padding: 30px; text-align: center; border-radius: 10px 10px 0 0; }}
        .content {{ background: #f8f9fa; padding: 30px; }}
        .info {{ background: white; padding: 15px; border-radius: 8px; margin: 15px 0; }}
        .button {{ 
            display: inline-block;
            padding: 15px 30px;
            background: #4facfe;
            color: white !important;
            text-decoration: none;
            border-radius: 25px;
            margin: 20px 0;
        }}
        .footer {{ background: #e9ecef; padding: 20px; text-align: center; color: #666; font-size: 12px; border-radius: 0 0 10px 10px; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>📊 报表通知</h1>
        </div>
        <div class="content">
            <p>您好，</p>
            <p>您订阅的报表已生成完成：</p>
            <div class="info">
                <p><strong>报表名称：</strong>{report_name}</p>
                <p><strong>生成人：</strong>{generated_by}</p>
                <p><strong>生成时间：</strong>{current_time}</p>
            </div>
            <p style="text-align: center;">
                <a href="{report_url}" class="button">📈 查看报表</a>
            </p>
        </div>
        <div class="footer">
            <p>此邮件由系统自动发送，请勿直接回复。</p>
            <p>© {datetime.now().year} {settings.app_name}</p>
        </div>
    </div>
</body>
</html>
"""

        # 批量发送
        success_count = 0
        for email in to_emails:
            if self.send_email(email, subject, content_html, "html"):
                success_count += 1

        logger.info(f"Report notification sent to {success_count}/{len(to_emails)} recipients")
        return success_count > 0


# ==================== 全局实例和便捷函数 ====================

# 全局邮件服务实例
email_service = EmailService()


def send_email(
        to_email: str,
        subject: str,
        content: str,
        content_type: str = "plain",
        **kwargs
) -> bool:
    """发送邮件的便捷函数"""
    return email_service.send_email(to_email, subject, content, content_type, **kwargs)


def send_verify_code(to_email: str, username: Optional[str] = None) -> Tuple[bool, str]:
    """发送验证码的便捷函数"""
    return email_service.send_verification_code(to_email, username)


def check_verify_code(email: str, code: str) -> bool:
    """验证验证码的便捷函数"""
    return email_service.check_verification_code(email, code)


def send_welcome_email(to_email: str, username: str) -> bool:
    """发送欢迎邮件的便捷函数"""
    return email_service.send_welcome_email(to_email, username)


def send_password_reset_email(
        to_email: str,
        username: str,
        reset_token: str,
        reset_url: Optional[str] = None
) -> bool:
    """发送密码重置邮件的便捷函数"""
    return email_service.send_password_reset_email(to_email, username, reset_token, reset_url)


def send_report_notification(
        to_emails: List[str],
        report_name: str,
        report_url: str,
        generated_by: str
) -> bool:
    """发送报表通知的便捷函数"""
    return email_service.send_report_notification(to_emails, report_name, report_url, generated_by)