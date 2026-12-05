from pathlib import Path
from typing import Literal
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

AI_AGENT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """AI Agent 运行配置，支持环境变量与 ai-agent/.env 注入。"""

    model_config = SettingsConfigDict(
        env_file=str(AI_AGENT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_mode: Literal["mock", "openai"] = Field(default="mock")
    llm_base_url: str = Field(default="https://api.openai.com/v1")
    llm_api_key: str = Field(default="")
    llm_model: str = Field(default="gpt-4o-mini")
    llm_temperature: float = Field(default=0.2)
    llm_timeout_seconds: float = Field(default=45.0)
    llm_max_tool_rounds: int = Field(default=6)

    park_api_base: str = Field(default="http://127.0.0.1:8080/api")
    park_supervisor_user: str = Field(default="supervisor")
    park_supervisor_pass: str = Field(default="Demo2026!")
    park_reporter_user: str = Field(default="reporter1")
    park_reporter_pass: str = Field(default="Demo2026!")
    auto_seed_demo_materials: bool = Field(default=True)

    agent_host: str = Field(default="127.0.0.1")
    agent_port: int = Field(default=8090)
    knowledge_path: Path = Field(default=AI_AGENT_ROOT / "app" / "knowledge" / "park_fault_kb.md")
    draft_store_path: Path = Field(default=AI_AGENT_ROOT / "data" / "drafts.json")
