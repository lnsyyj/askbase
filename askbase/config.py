"""连接配置。

注意：密码与 AI Key 只保存在服务端内存，不回传给前端，也不落盘。
"""
from __future__ import annotations

from typing import Optional
from urllib.parse import quote_plus

from pydantic import BaseModel, Field, field_validator


class ConnectionConfig(BaseModel):
    dialect: str = Field(..., description="sqlite | postgresql | mysql")
    host: str = ""
    port: Optional[int] = None
    database: str = Field(..., description="SQLite 为文件路径，其它为库名")
    username: str = ""
    password: str = ""

    ai_base_url: str = "https://api.openai.com/v1"
    ai_api_key: str = ""
    ai_model: str = "gpt-4o-mini"

    sample_rows: int = Field(default=0, ge=0, le=20, description="每表发送到 AI 的脱敏样本行数，0 表示关闭")
    timeout_seconds: int = Field(default=10, ge=1, le=120)
    max_rows: int = Field(default=200, ge=1, le=5000)

    @field_validator("dialect")
    @classmethod
    def check_dialect(cls, v: str) -> str:
        v = v.lower()
        if v not in {"sqlite", "postgresql", "mysql"}:
            raise ValueError("dialect 只支持 sqlite / postgresql / mysql")
        return v

    @field_validator("ai_base_url")
    @classmethod
    def normalize_base_url(cls, v: str) -> str:
        return v.strip().rstrip("/")

    def dsn(self) -> str:
        """生成 SQLAlchemy DSN。凭据做 URL 编码。"""
        if self.dialect == "sqlite":
            path = self.database.replace("\\", "/")
            return f"sqlite:///{path}"
        user = quote_plus(self.username) if self.username else ""
        pwd = quote_plus(self.password) if self.password else ""
        auth = f"{user}:{pwd}@" if user or pwd else ""
        port = f":{self.port}" if self.port else ""
        driver = "postgresql+psycopg2" if self.dialect == "postgresql" else "mysql+pymysql"
        return f"{driver}://{auth}{self.host}{port}/{self.database}"

    @property
    def sqlglot_dialect(self) -> str:
        return {"sqlite": "sqlite", "postgresql": "postgres", "mysql": "mysql"}[self.dialect]

    def public_dict(self) -> dict:
        """可以安全出现在接口响应里的配置（不含密码与 Key）。"""
        return {
            "dialect": self.dialect,
            "host": self.host,
            "port": self.port,
            "database": self.database,
            "username": self.username,
            "ai_base_url": self.ai_base_url,
            "ai_model": self.ai_model,
            "sample_rows": self.sample_rows,
            "timeout_seconds": self.timeout_seconds,
            "max_rows": self.max_rows,
        }
