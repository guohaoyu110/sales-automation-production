"""
配置管理模块
管理应用程序配置和环境变量
"""

import os
from typing import Optional
from pydantic import BaseModel, Field
from dotenv import load_dotenv

from src.utils.key_config import apply_streamlit_secrets

# 加载环境变量
load_dotenv()


class LLMConfig(BaseModel):
    """LLM配置"""
    provider: str = Field("openai", description="LLM提供商：openai, deepseek等")
    api_key: str = Field(..., description="API密钥")
    base_url: str = Field("https://api.openai.com/v1", description="API基础URL")
    model: str = Field("gpt-4", description="模型名称")
    temperature: float = Field(0.1, ge=0.0, le=2.0, description="温度参数")
    max_tokens: int = Field(2000, ge=1, le=4000, description="最大token数（completion）")
    
    @classmethod
    def from_env(cls) -> "LLMConfig":
        """从环境变量创建配置。环境变量优先，未设置时读取 Streamlit secrets（见 key_config）"""
        apply_streamlit_secrets()
        return cls(
            provider=os.getenv("LLM_PROVIDER", "openai"),
            api_key=os.getenv("OPENAI_API_KEY", ""),
            base_url=os.getenv("OPENAI_API_BASE", "https://api.openai.com/v1"),
            model=os.getenv("OPENAI_MODEL", "gpt-4"),
            temperature=float(os.getenv("LLM_TEMPERATURE", "0.1")),
            max_tokens=int(os.getenv("LLM_MAX_TOKENS", "2000"))
        )


class BusinessConfig(BaseModel):
    """业务配置"""
    bulk_threshold: int = Field(10, ge=1, description="批量阈值（>此数量享受折扣）")
    bulk_discount: float = Field(0.10, ge=0.0, le=1.0, description="批量折扣率")
    margin_redline: float = Field(0.15, ge=0.0, le=1.0, description="毛利红线（最大总折扣）")
    confidence_threshold: float = Field(0.7, ge=0.0, le=1.0, description="置信度阈值")
    
    @classmethod
    def from_env(cls) -> "BusinessConfig":
        """从环境变量创建配置"""
        return cls(
            bulk_threshold=int(os.getenv("BULK_THRESHOLD", "10")),
            bulk_discount=float(os.getenv("BULK_DISCOUNT", "0.10")),
            margin_redline=float(os.getenv("MARGIN_REDLINE", "0.15")),
            confidence_threshold=float(os.getenv("CONFIDENCE_THRESHOLD", "0.7"))
        )


class AppConfig(BaseModel):
    """应用程序配置"""
    env: str = Field("development", description="环境：development, testing, production")
    debug: bool = Field(True, description="调试模式")
    port: int = Field(8501, ge=1, le=65535, description="应用程序端口")
    timeout_seconds: int = Field(30, ge=1, description="请求超时时间（秒）")
    max_retries: int = Field(3, ge=0, description="最大重试次数")
    
    @classmethod
    def from_env(cls) -> "AppConfig":
        """从环境变量创建配置"""
        return cls(
            env=os.getenv("APP_ENV", "development"),
            debug=os.getenv("APP_DEBUG", "true").lower() == "true",
            port=int(os.getenv("APP_PORT", "8501")),
            timeout_seconds=int(os.getenv("REQUEST_TIMEOUT", "30")),
            max_retries=int(os.getenv("MAX_RETRIES", "3"))
        )


class AgentConfig(BaseModel):
    """Agent完整配置"""
    llm: LLMConfig
    business: BusinessConfig
    app: AppConfig
    
    @classmethod
    def from_env(cls) -> "AgentConfig":
        """从环境变量创建完整配置"""
        return cls(
            llm=LLMConfig.from_env(),
            business=BusinessConfig.from_env(),
            app=AppConfig.from_env()
        )


# 全局配置实例
_config: Optional[AgentConfig] = None


def get_config() -> AgentConfig:
    """获取全局配置（单例模式）"""
    global _config
    if _config is None:
        _config = AgentConfig.from_env()
    return _config


def reload_config() -> AgentConfig:
    """重新加载配置"""
    global _config
    _config = AgentConfig.from_env()
    return _config


if __name__ == "__main__":
    # 测试配置加载
    print("=== 配置管理测试 ===")
    
    config = get_config()
    print(f"LLM配置: {config.llm.provider} - {config.llm.model}")
    print(f"业务配置: 批量阈值={config.business.bulk_threshold}, 折扣={config.business.bulk_discount*100}%")
    print(f"应用配置: 环境={config.app.env}, 端口={config.app.port}")
    
    # 验证环境变量
    print(f"\n环境变量验证:")
    print(f"OPENAI_API_KEY: {'已设置' if os.getenv('OPENAI_API_KEY') else '未设置'}")
    print(f"OPENAI_API_BASE: {os.getenv('OPENAI_API_BASE', '默认')}")
    print(f"OPENAI_MODEL: {os.getenv('OPENAI_MODEL', '默认')}")
