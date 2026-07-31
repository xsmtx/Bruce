"""Configuration loading: config/default.yaml as base, environment variables as overrides.

Env vars use double-underscore nesting with the BRUCE_ prefix, e.g.
BRUCE_LLM__MODEL=llama3 overrides llm.model.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "default.yaml"


class AppConfig(BaseModel):
    name: str = "Bruce"
    data_dir: str = "data"


class ServerConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8420
    cors_origins: list[str] = []
    api_token: str | None = None


class LLMConfig(BaseModel):
    provider: str = "ollama"
    base_url: str = "http://localhost:11434"
    model: str = "qwen2.5:7b"
    api_key: str = "not-needed"
    temperature: float = 0.7
    max_history_turns: int = 20
    # Ollama-only: without this, Ollama unloads the model between calls on
    # some setups (observed: every single request paying a ~5s cold-load
    # penalty, even consecutive tool-loop rounds within one turn), which
    # shows up as both slow replies and CPU/RAM spikes from repeatedly
    # reading a multi-GB model off disk. Keeps it resident in VRAM instead.
    keep_alive: str = "30m"


class MemoryConfig(BaseModel):
    sqlite_path: str = "data/bruce.db"
    chroma_path: str = "data/chroma"
    chroma_collection: str = "bruce_memory"
    classifier_model: str | None = None
    max_retrieved_facts: int = 6
    # Embeddings are generated locally via Ollama (no cloud calls, no HF downloads).
    embedding_model: str = "nomic-embed-text"


class PluginsConfig(BaseModel):
    enabled: list[str] = []


class PersonalityConfig(BaseModel):
    base_traits: list[str] = []
    language_policy: str = ""


class VoiceConfig(BaseModel):
    enabled: bool = False  # mic access is opt-in
    sample_rate: int = 16000

    # Pretrained model name, or a filesystem path to a custom .onnx model.
    wake_word_model_path: str = "hey_jarvis"
    wake_word_threshold: float = 0.5

    vad_model_path: str = "data/models/silero_vad.onnx"
    vad_threshold: float = 0.5
    silence_timeout_ms: int = 900
    max_utterance_seconds: int = 30

    stt_model_size: str = "small"
    stt_device: str = "cuda"
    stt_compute_type: str = "int8_float16"

    tts_voices: dict[str, str] = {
        "en": "data/voices/en_US-amy-medium.onnx",
        "tr": "data/voices/tr_TR-dfki-medium.onnx",
    }

    input_device: str | int | None = None
    output_device: str | int | None = None
    barge_in_enabled: bool = True


class ScreenConfig(BaseModel):
    screenshot_dir: str = "data/screenshots"
    # Not on PATH by default after a standard Tesseract install.
    tesseract_path: str = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


class VisionConfig(BaseModel):
    enabled: bool = False  # requires `ollama pull moondream:1.8b` first
    model: str = "moondream:1.8b"
    capture_interval_seconds: int = 45
    min_notification_interval_seconds: int = 300
    # Fraction of a downscaled thumbnail that must differ before the vision
    # model is even invoked — the actual "budget" mechanism, not just the
    # capture interval.
    change_threshold: float = 0.02
    monitor_index: int = 0


class SearchConfig(BaseModel):
    enabled: bool = False  # opt-in — first run may index a large tree
    watched_paths: list[str] = []  # absolute paths; nothing indexed by default
    scan_interval_seconds: int = 300
    sqlite_path: str = "data/search_index.db"
    chroma_collection: str = "bruce_file_index"
    max_file_size_mb: int = 20
    max_results: int = 10


class MCPServerConfig(BaseModel):
    name: str
    transport: str  # "stdio" | "http"
    command: str | None = None  # stdio
    args: list[str] = []  # stdio
    env: dict[str, str] | None = None  # stdio
    url: str | None = None  # http (remote, streamable HTTP)
    # Human-set trust decision — never derived from the server's own tool
    # annotations (the MCP spec itself warns clients must not trust a
    # server's self-reported readOnlyHint/destructiveHint for this).
    default_safety_level: str = "HIGH"


class MCPConfig(BaseModel):
    servers: list[MCPServerConfig] = []  # seeded into the DB once; API-managed from then on


class AgentsConfig(BaseModel):
    enabled: bool = False  # opt-in, matching Voice/Vision/Search's exact pattern
    max_review_rounds: int = 2


class WebConfig(BaseModel):
    enabled: bool = False  # opt-in — Bruce's first plugin reaching the public internet
    max_search_results: int = 5
    max_fetch_chars: int = 4000  # caps how much of a fetched page's text enters context


class NewsConfig(BaseModel):
    enabled: bool = False
    feed_urls: list[str] = []  # user-chosen, trusted sources; nothing by default
    max_headlines: int = 8


class Settings(BaseSettings):
    """Root settings object. config/default.yaml supplies defaults; env vars (BRUCE_*) override.

    Source priority (highest to lowest): init kwargs > env vars > .env file > YAML.
    """

    model_config = SettingsConfigDict(
        env_prefix="BRUCE_",
        env_nested_delimiter="__",
        env_file=".env",
        yaml_file=DEFAULT_CONFIG_PATH,
        extra="ignore",
    )

    app: AppConfig = AppConfig()
    server: ServerConfig = ServerConfig()
    llm: LLMConfig = LLMConfig()
    memory: MemoryConfig = MemoryConfig()
    plugins: PluginsConfig = PluginsConfig()
    personality: PersonalityConfig = PersonalityConfig()
    voice: VoiceConfig = VoiceConfig()
    screen: ScreenConfig = ScreenConfig()
    vision: VisionConfig = VisionConfig()
    search: SearchConfig = SearchConfig()
    mcp: MCPConfig = MCPConfig()
    agents: AgentsConfig = AgentsConfig()
    web: WebConfig = WebConfig()
    news: NewsConfig = NewsConfig()

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            YamlConfigSettingsSource(settings_cls),
            file_secret_settings,
        )

    @property
    def data_dir(self) -> Path:
        d = PROJECT_ROOT / self.app.data_dir
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def sqlite_url(self) -> str:
        path = PROJECT_ROOT / self.memory.sqlite_path
        path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{path.as_posix()}"

    @property
    def chroma_path(self) -> Path:
        path = PROJECT_ROOT / self.memory.chroma_path
        path.mkdir(parents=True, exist_ok=True)
        return path

    def resolve_path(self, relative: str) -> Path:
        """Resolve a config-relative path (e.g. a model file) against PROJECT_ROOT."""
        return PROJECT_ROOT / relative


@lru_cache
def get_settings() -> Settings:
    return Settings()
