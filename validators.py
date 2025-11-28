import re
from typing import List, Optional
from .exceptions import ValidationError


def validate_email(email: str) -> bool:
    """验证邮箱格式"""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return bool(re.match(pattern, email))


def validate_password_strength(password: str) -> bool:
    """验证密码强度"""
    if len(password) < 8:
        return False

    # 检查包含字母和数字
    has_letter = bool(re.search(r'[a-zA-Z]', password))
    has_digit = bool(re.search(r'\d', password))

    return has_letter and has_digit


def validate_phone_number(phone: str) -> bool:
    """验证手机号格式"""
    pattern = r'^1[3-9]\d{9}$'
    return bool(re.match(pattern, phone))


def validate_sql_table_name(table_name: str) -> bool:
    """验证SQL表名安全性"""
    if not table_name or not table_name.strip():
        return False

    # 检查是否包含危险字符或SQL关键字
    dangerous_patterns = [
        ';', '--', '/*', '*/', 'union', 'select', 'drop',
        'delete', 'insert', 'update', 'exec', 'xp_', '`'
    ]

    table_lower = table_name.lower()
    return not any(pattern in table_lower for pattern in dangerous_patterns)


def validate_file_extension(filename: str, allowed_extensions: List[str]) -> bool:
    """验证文件扩展名"""
    if not filename:
        return False

    extension = filename.rsplit('.', 1)[-1].lower()
    return extension in allowed_extensions


def validate_chart_type(chart_type: str) -> bool:
    """验证图表类型"""
    valid_types = {
        'bar', 'line', 'pie', 'funnel', 'gauge', 'radar',
        'scatter', 'heatmap', 'sankey', 'wordcloud', 'treemap', 'boxplot'
    }
    return chart_type in valid_types


def validate_pagination_params(page: int, page_size: int) -> None:
    """验证分页参数"""
    if page < 1:
        raise ValidationError("页码必须大于0")

    if page_size < 1 or page_size > 1000:
        raise ValidationError("每页数量必须在1-1000之间")


def sanitize_input(text: str, max_length: Optional[int] = None) -> str:
    """净化用户输入"""
    if not text:
        return ""

    # 移除前后空格
    sanitized = text.strip()

    # 限制长度
    if max_length and len(sanitized) > max_length:
        sanitized = sanitized[:max_length]

    # 移除潜在的XSS危险字符
    sanitized = re.sub(r'<script.*?</script>', '', sanitized, flags=re.IGNORECASE)
    sanitized = sanitized.replace('<', '&lt;').replace('>', '&gt;')

    return sanitized


def validate_numeric_range(value: float, min_val: float, max_val: float) -> bool:
    """验证数值范围"""
    return min_val <= value <= max_val


def validate_list_length(items: List, min_length: int = 0, max_length: int = None) -> bool:
    """验证列表长度"""
    if len(items) < min_length:
        return False

    if max_length and len(items) > max_length:
        return False

    return True