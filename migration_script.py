# migration_script.py
"""密码迁移脚本"""
import bcrypt
from passlib.context import CryptContext
from sqlalchemy.orm import Session

old_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def migrate_user_password(user, db: Session):
    """迁移单个用户密码"""
    # 假设用户下次登录时输入原密码
    # 这时用 passlib 验证，然后用新方法重新哈希
    pass


def migrate_all_passwords_on_login():
    """在用户登录时渐进式迁移"""
    # 在登录验证函数中:
    # 1. 先尝试新方法验证
    # 2. 如果失败，尝试旧方法验证
    # 3. 如果旧方法成功，用新方法重新哈希并保存
    pass