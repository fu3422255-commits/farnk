from pydantic import BaseModel
from typing import List, Optional

# 用户数据传输对象（DTO）
class UserBase(BaseModel):
    username: str
    email: str

class UserCreate(UserBase):
    password: str  # 注册时需要的密码字段

class UserOut(UserBase):
    id: int

    class Config:
        from_attributes = True  # 更新为 Pydantic V2 的新配置，orm_mode 改为 from_attributes

class Token(BaseModel):
    access_token: str
    token_type: str

# 角色模型
class RoleBase(BaseModel):
    name: str
    description: Optional[str] = None

class RoleCreate(RoleBase):
    pass

class RoleOut(RoleBase):
    id: int

    class Config:
        from_attributes = True  # 同上，更新为 Pydantic V2 配置

# 用户角色关联模型
class UserRoleBase(BaseModel):
    user_id: int
    role_id: int

class UserRoleCreate(UserRoleBase):
    pass

class UserRoleOut(UserRoleBase):
    id: int

    class Config:
        from_attributes = True  # 同上，更新为 Pydantic V2 配置
