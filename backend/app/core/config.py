"""
应用配置模块。

基于 pydantic-settings 实现类型安全的配置管理，支持从 `.env` 文件和环境变量加载配置。
所有配置项都可以通过环境变量覆盖，优先级：环境变量 > .env 文件 > 默认值。
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    应用全局配置，使用 pydantic-settings 实现。

    每个配置项默认值由 `default` 指定，可通过 `.env` 文件或同名的环境变量覆盖。
    `alias` 定义了环境变量中对应的键名。

    使用方式：
        settings = get_settings()  # 单例，全局复用
        print(settings.app_name)   # "AI Content Ops Assistant"
    """

    # ---- 基础应用配置 ----
    app_name: str = Field(
        default="AI Content Ops Assistant",
        alias="APP_NAME",
        description="应用名称，显示在 FastAPI 自动生成的文档标题中",
    )
    app_env: str = Field(
        default="local",
        alias="APP_ENV",
        description="当前运行环境：local / dev / staging / production",
    )
    app_host: str = Field(
        default="127.0.0.1",
        alias="APP_HOST",
        description="uvicorn 绑定的主机地址，仅在本机直接运行时有效",
    )
    app_port: int = Field(
        default=8001,
        alias="APP_PORT",
        description="uvicorn 绑定的端口号，默认为 8001 避免与 Windows 常见服务占用 8000 冲突",
    )

    # ---- 数据库配置 ----
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:password@localhost:5432/aicontent",
        alias="DATABASE_URL",
        description="数据库连接字符串，使用 asyncpg 异步驱动连接 PostgreSQL",
    )
    sql_echo: bool = Field(
        default=False,
        alias="SQL_ECHO",
        description="是否打印 SQL 语句到控制台，调试时开启",
    )
    storage_dir: str = Field(
        default=str(Path(__file__).resolve().parents[2] / "storage"),
        alias="STORAGE_DIR",
        description="本地生成资产保存目录，用于保存文章 Markdown、配图文案和图片文件",
    )
    storage_url_prefix: str = Field(
        default="/storage",
        alias="STORAGE_URL_PREFIX",
        description="本地生成资产的 HTTP 静态访问前缀",
    )

    # ---- 认证配置 ----
    auth_secret_key: str = Field(
        default="dev-change-me-demo2-auth-secret",
        alias="AUTH_SECRET_KEY",
        description="用于签发登录 Cookie JWT 的密钥；正式环境必须替换为随机强密钥",
    )
    auth_cookie_name: str = Field(
        default="demo2_auth",
        alias="AUTH_COOKIE_NAME",
        description="保存登录态的 HttpOnly Cookie 名称",
    )
    auth_cookie_max_age_seconds: int = Field(
        default=7 * 24 * 60 * 60,
        alias="AUTH_COOKIE_MAX_AGE_SECONDS",
        description="登录 Cookie 有效期，默认 7 天",
    )
    auth_cookie_secure: bool = Field(
        default=False,
        alias="AUTH_COOKIE_SECURE",
        description="是否只通过 HTTPS 发送登录 Cookie；本地开发默认关闭",
    )
    login_failure_limit: int = Field(
        default=3,
        alias="LOGIN_FAILURE_LIMIT",
        description="连续登录失败多少次后进入冷却",
    )
    login_cooldown_seconds: int = Field(
        default=60,
        alias="LOGIN_COOLDOWN_SECONDS",
        description="登录失败锁定后的冷却秒数",
    )
    password_min_length: int = Field(
        default=8,
        alias="PASSWORD_MIN_LENGTH",
        description="密码最小长度",
    )

    # ---- 功能开关 ----
    mock_mode: bool = Field(
        default=True,
        alias="MOCK_MODE",
        description=(
            "是否启用 Mock 模式。"
            "True 时使用内存检查点和模拟的 LLM / 图片服务，"
            "无需数据库即可运行。"
            "False 时连接真实的 PostgreSQL 和外部 AI 服务。"
        ),
    )
    text_llm_provider: str = Field(
        default="auto",
        alias="TEXT_LLM_PROVIDER",
        description="文字 LLM 提供方：auto / mock / volcengine",
    )
    volcengine_api_key: str = Field(
        default="",
        alias="VOLCENGINE_API_KEY",
        description="火山引擎 Ark API Key，留空时 auto 模式会回退到 Mock",
    )
    volcengine_base_url: str = Field(
        default="https://ark.cn-beijing.volces.com/api/v3",
        alias="VOLCENGINE_BASE_URL",
        description="火山引擎 Ark OpenAI-compatible API Base URL",
    )
    volcengine_model: str = Field(
        default="doubao-seed-1-8-251228",
        alias="VOLCENGINE_MODEL",
        description="火山引擎 Ark 模型名称",
    )
    volcengine_temperature: float = Field(
        default=0,
        alias="VOLCENGINE_TEMPERATURE",
        description="文字 LLM 采样温度",
    )
    image_provider: str = Field(
        default="auto",
        alias="IMAGE_PROVIDER",
        description="图片生成提供方：auto / mock / volcengine",
    )
    volcengine_image_model: str = Field(
        default="doubao-seedream-4-0-250828",
        alias="VOLCENGINE_IMAGE_MODEL",
        description="火山引擎 Ark 图片生成模型名称",
    )
    volcengine_image_size: str = Field(
        default="1024x1024",
        alias="VOLCENGINE_IMAGE_SIZE",
        description="图片生成尺寸，例如 1024x1024 / 2048x2048 / 2K",
    )
    volcengine_image_watermark: bool = Field(
        default=False,
        alias="VOLCENGINE_IMAGE_WATERMARK",
        description="是否为火山生成图片添加 AI 生成水印",
    )

    # ---- pydantic-settings 模型配置 ----
    model_config = SettingsConfigDict(
        # .env 文件位置：从 config.py 向上两级（core -> app -> backend）找到 .env
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",  # 忽略 .env 中未定义的额外键，避免启动报错
    )

    # ---- 派生属性：数据库连接 URL 转换 ----

    @property
    def sqlalchemy_database_url(self) -> str:
        """
        将通用的 database_url 统一转换为 asyncpg 格式。

        SQLAlchemy 2.0 异步引擎要求 URL scheme 为 `postgresql+asyncpg://`，
        此属性确保无论用户配置的是 `postgresql://` 还是 `postgres://` 都能正常工作。

        转换规则：
            postgresql://  -> postgresql+asyncpg://
            postgres://    -> postgresql+asyncpg://
            已包含 +asyncpg  -> 原样返回
        """
        if self.database_url.startswith("postgresql://"):
            return self.database_url.replace("postgresql://", "postgresql+asyncpg://", 1)
        if self.database_url.startswith("postgres://"):
            return self.database_url.replace("postgres://", "postgresql+asyncpg://", 1)
        return self.database_url

    @property
    def checkpoint_database_url(self) -> str:
        """
        将 database_url 转换为 psycopg 格式，供 LangGraph 的 Postgres checkpointer 使用。

        LangGraph 的 AsyncPostgresSaver 底层用的是 psycopg 连接池，要求 URL 以
        `postgresql://` 开头（不带 +asyncpg 或 +psycopg 后缀）。

        转换规则：
            postgresql+asyncpg:// -> postgresql://
            postgresql+psycopg:// -> postgresql://
            postgres+asyncpg://   -> postgresql://
            postgres://          -> postgresql://
            已经是 postgresql://  -> 原样返回
        """
        # 按优先级从特殊到一般依次尝试替换
        replacements = {
            "postgresql+asyncpg://": "postgresql://",
            "postgresql+psycopg://": "postgresql://",
            "postgres+asyncpg://": "postgresql://",
            "postgres://": "postgresql://",
        }
        for prefix, replacement in replacements.items():
            if self.database_url.startswith(prefix):
                return self.database_url.replace(prefix, replacement, 1)
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    """
    获取 Settings 的单例实例。

    使用 functools.lru_cache 缓存实例，确保整个应用生命周期中只创建一次 Settings 对象，
    避免重复读取 .env 文件和解析环境变量。

    Returns:
        Settings: 全局配置实例，内部字段从 .env 和环境变量加载
    """
    return Settings()
