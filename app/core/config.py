"""Application configuration.

Configuration is split in two places:

- ``config.yaml``     -> non-sensitive settings (ports, names, defaults...).
- ``credentials.env`` -> secrets (connection URIs, access keys, passwords).

Both file locations can be overridden with the ``NILO_CONFIG_FILE`` and
``NILO_CREDENTIALS_FILE`` environment variables. Real environment variables
always take precedence, which is what makes container deployment easy: the
image ships ``config.yaml`` and the runtime injects secrets / overrides as
env vars (see docker-compose.yml).

Precedence (highest first): init args > env vars > credentials.env > config.yaml.
"""

import os
from functools import lru_cache
from urllib.parse import quote_plus

from pydantic import Field, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)
from typing import Annotated, Self

CONFIG_FILE = os.getenv("NILO_CONFIG_FILE", "config.yaml")
CREDENTIALS_FILE = os.getenv("NILO_CREDENTIALS_FILE", "credentials.env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=CREDENTIALS_FILE,
        env_file_encoding="utf-8",
        yaml_file=CONFIG_FILE,
        yaml_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- General (config.yaml) ---
    PROJECT_NAME: str = "NILO"
    ENVIRONMENT: str = "development"
    API_V1_PREFIX: str = "/api/v1"
    DEBUG: bool = True

    # --- Infra host: MongoDB + MinIO (config.yaml) ---
    # Cambia solo NILO_INFRA_HOST si la API corre en otra máquina (p. ej. VM) y
    # Mongo/MinIO están en el host físico. 127.0.0.1 = misma máquina vía puertos publicados.
    NILO_INFRA_HOST: str = "127.0.0.1"
    MONGODB_PORT: int = 27018
    MINIO_API_PORT: int = 9002
    # Presigned MinIO URLs para nilo-node/navegador (host:puerto). Si no se define,
    # se usa NILO_INFRA_HOST. En producción HTTPS (nilomed.eu) usa un hostname público
    # distinto de la IP LAN y MINIO_PUBLIC_SECURE=true (ver docs/10.minio_browser_uploads.md).
    MINIO_PUBLIC_HOST: str | None = None
    # Puerto público para presignadas (p. ej. 443 detrás de nginx). Por defecto 443 si
    # MINIO_PUBLIC_SECURE, si no MINIO_API_PORT.
    MINIO_PUBLIC_PORT: int | None = None

    # --- MongoDB (config.yaml + credentials.env passwords) ---
    # Normalmente derivados de NILO_INFRA_HOST; docker-compose los sobreescribe (mongo:27017).
    MONGODB_HOST: str | None = None
    MONGODB_DB: str = "nilo"
    # Admin credentials, used ONLY at startup to provision the app user/db.
    MONGODB_ADMIN_USER: str = "admin"
    MONGODB_ADMIN_PASSWORD: str = "upaelo"
    MONGODB_ADMIN_AUTH_SOURCE: str = "admin"
    # Application user (auto-created/updated at startup) used for all normal
    # operations. It authenticates against the application database itself.
    MONGODB_APP_USER: str = "nilo"
    MONGODB_APP_PASSWORD: str = "nilo"
    # When true, connect as admin at startup to ensure the app user + db exist.
    # Set to false if you connect directly with an already-provisioned user.
    MONGODB_PROVISION: bool = True

    # --- MinIO / S3 object storage ---
    # Derivado de NILO_INFRA_HOST salvo override (p. ej. minio:9000 en docker-compose).
    MINIO_ENDPOINT: str | None = None
    MINIO_PUBLIC_ENDPOINT: str | None = None
    MINIO_ACCESS_KEY: str = "minioadmin"  # credentials.env
    MINIO_SECRET_KEY: str = "minioadmin"  # credentials.env
    MINIO_SECURE: bool = False  # config.yaml (conexión API → MinIO interna)
    # HTTPS en URLs presignadas (navegador / mixed content). Si no se define, usa MINIO_SECURE.
    MINIO_PUBLIC_SECURE: bool | None = None
    MINIO_BUCKET: str = "nilo-data"  # config.yaml
    # How long presigned PUT URLs stay valid, in seconds.
    MINIO_PRESIGN_EXPIRY: int = 3600  # config.yaml
    # Presigned GET batch (revisión de sesión entera).
    MINIO_DOWNLOAD_EXPIRY: int = 86400  # 24 h
    # Presigned GET por fichero (visualizar landmarks, audio, etc.).
    MINIO_VIEW_EXPIRY: int = 3600  # 60 min
    # Subida directa vía API (multipart). Landmarks MediaPipe 1–2 min pueden ser varios MiB.
    MAX_PROXY_UPLOAD_BYTES: int = 64 * 1024 * 1024  # 64 MiB (JSON; más si el cliente envía .gz)
    # Enable server-side encryption (SSE-S3) as bucket default. Requires a KMS
    # configured on the MinIO server (see docker-compose.yml).
    MINIO_SSE: bool = True  # config.yaml

    # --- Speech-to-text (faster-whisper / Whisper) ---
    TRANSCRIPTION_ENABLED: bool = True
    WHISPER_MODEL: str = "small"
    WHISPER_LANGUAGE: str = "es"
    WHISPER_DEVICE: str = "cpu"
    WHISPER_COMPUTE_TYPE: str = "int8"
    # Tras subir nota de voz (multipart), transcribir en segundo plano.
    AUTO_TRANSCRIBE_VOICE_NOTES: bool = False
    TRANSCRIPTION_MAX_AUDIO_SECONDS: float = 600.0
    # Cargar/descargar Whisper al arrancar la API (evita latencia en el 1.er usuario).
    WHISPER_WARMUP_ON_STARTUP: bool = True
    # Rendimiento en CPU: base/tiny + beam_size 1 suele bastar para notas cortas.
    WHISPER_BEAM_SIZE: int = 1
    WHISPER_CPU_THREADS: int = 0  # 0 = dejar que faster-whisper elija (≈ núm. cores)
    # Serializa inferencias Whisper (evita thrashing en VMs pequeñas).
    WHISPER_MAX_CONCURRENT: int = 1

    # --- MQTT (Mosquitto; órdenes a dispositivos / nilo-node) ---
    MQTT_ENABLED: bool = True
    MQTT_HOST: str = "mosquitto"
    MQTT_PORT: int = 1883
    MQTT_USER: str = "nilo"
    MQTT_PASSWORD: str = "nilo"  # credentials.env — cambiar en producción
    MQTT_CLIENT_ID: str = "nilo-api"
    MQTT_KEEPALIVE: int = 60
    MQTT_SUBSCRIBE_TOPICS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "nilo/commands/#",
            "nilo/orders/#",
            "nilo/nodes/+/events",
            "nilo/nodes/+/responses",
            "nilo/nodes/events",
            "nilo/test/#",
        ]
    )
    MQTT_STATUS_TOPIC: str = "nilo/api/status"
    MQTT_REQUIRE_HEALTH: bool = False
    MQTT_INBOX_TOPIC_PREFIX: str = "nilo/test/"
    MQTT_INBOX_MAX: int = 200
    MQTT_LAB_DEFAULT_TOPIC: str = "nilo/test/web"
    # Texto para la UI (host público del broker vía nginx stream, no el host Docker).
    MQTT_PUBLIC_BROKER_HOST: str = ""
    MQTT_COMMANDS_TOPIC_TEMPLATE: str = "nilo/commands/{node_short_id}"
    # Respuestas RPC del nodo (nilo-node publica aquí con el mismo request_id).
    MQTT_NODE_HEALTH_TIMEOUT_SEC: float = 8.0
    # Token opcional (NILO_LOCAL_API_TOKEN en el nodo si require_message_token).
    MQTT_NODE_MESSAGE_TOKEN: str = ""
    # Si el paciente tiene node_id, monitoring/start exige health MQTT antes de activar.
    MQTT_MONITORING_REQUIRE_NODE_HEALTH: bool = True

    # --- Backups (config.yaml) ---
    BACKUP_DIR: str = "backups"
    BACKUP_RETENTION_DAYS: int = 14
    BACKUP_MINIO_EXCLUDE_CATEGORY: str = "video"

    # --- Disk monitoring (health endpoint) ---
    DISK_WARN_USED_PERCENT: float = 85.0
    DISK_CRITICAL_USED_PERCENT: float = 95.0
    # Comma-separated in env DISK_CHECK_PATHS; YAML list also supported.
    DISK_CHECK_PATHS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["/", "/var/minio-data", "/var/mongo-data"]
    )

    @field_validator("MINIO_PUBLIC_SECURE", mode="before")
    @classmethod
    def empty_public_secure(cls, value: object) -> bool | None:
        if value is None or value == "":
            return None
        return value  # type: ignore[return-value]

    @field_validator("MINIO_PUBLIC_PORT", mode="before")
    @classmethod
    def empty_public_port(cls, value: object) -> int | None:
        if value is None or value == "":
            return None
        return value  # type: ignore[return-value]

    @field_validator("DISK_CHECK_PATHS", mode="before")
    @classmethod
    def parse_disk_check_paths(cls, value: object) -> list[str]:
        if value is None:
            return ["/"]
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return ["/"]
            return [p.strip() for p in stripped.split(",") if p.strip()]
        if isinstance(value, (list, tuple)):
            return [str(item).strip() for item in value if str(item).strip()]
        return ["/"]

    def disk_check_paths_list(self) -> list[str]:
        return list(self.DISK_CHECK_PATHS) if self.DISK_CHECK_PATHS else ["/"]

    @field_validator("MQTT_SUBSCRIBE_TOPICS", mode="before")
    @classmethod
    def parse_mqtt_topics(cls, value: object) -> list[str]:
        if value is None:
            return ["nilo/commands/#"]
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return ["nilo/commands/#"]
            return [t.strip() for t in stripped.split(",") if t.strip()]
        if isinstance(value, (list, tuple)):
            return [str(t).strip() for t in value if str(t).strip()]
        return ["nilo/commands/#"]

    def mqtt_subscribe_topics_list(self) -> list[str]:
        return (
            list(self.MQTT_SUBSCRIBE_TOPICS)
            if self.MQTT_SUBSCRIBE_TOPICS
            else ["nilo/commands/#"]
        )

    # --- Security / JWT ---
    JWT_SECRET_KEY: str = "CHANGE_ME_IN_PRODUCTION"  # credentials.env
    JWT_ALGORITHM: str = "HS256"  # config.yaml
    # Short-lived access token; refreshed via the long-lived refresh token.
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60  # config.yaml
    REFRESH_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 30  # config.yaml (30 days)

    # --- Field-level encryption (patient data at rest) ---
    # base64-encoded master key (>= 32 bytes). Generate with:
    #   python -c "import base64,os; print(base64.b64encode(os.urandom(32)).decode())"
    ENCRYPTION_MASTER_KEY: str = ""  # credentials.env

    # --- Bootstrap root user (created on startup if it does not exist) ---
    ROOT_EMAIL: str = "root@nilomed.eu"  # credentials.env
    ROOT_PASSWORD: str = "changeme"  # credentials.env
    ROOT_FULL_NAME: str = "NILO Root"  # config.yaml

    # --- Seed demo users (created on startup when SEED_USERS is true) ---
    # Handy so you can log in right after `docker compose up`. Disable in prod.
    SEED_USERS: bool = False  # config.yaml
    SEED_CLINICIAN_EMAIL: str = "clinician@nilomed.eu"  # credentials.env
    SEED_CLINICIAN_PASSWORD: str = "changeme"  # credentials.env
    SEED_PATIENT_EMAIL: str = "patient@nilomed.eu"  # credentials.env
    SEED_PATIENT_PASSWORD: str = "changeme"  # credentials.env

    # --- User photos (config.yaml) ---
    # Photos are stored as base64 in the DB (encrypted), not as physical files.
    # Max accepted decoded image size, in bytes (kept small since it lives in
    # the user document and is base64-encoded + encrypted).
    MAX_PHOTO_BYTES: int = 2 * 1024 * 1024

    # --- Video / recording defaults (config.yaml) ---
    # Default duration (seconds) of an archival video chunk. Hybrid strategy:
    # short HLS segments for live view + consolidated archive chunks.
    DEFAULT_VIDEO_CHUNK_SECONDS: int = 300
    # Duration (seconds) of the short live HLS segments.
    DEFAULT_HLS_SEGMENT_SECONDS: int = 6

    # --- CORS (config.yaml; override with CORS_ORIGINS env, comma-separated) ---
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "http://192.168.1.43:8080",
            "https://192.168.1.43:8080",
            "http://localhost:8080",
            "https://localhost:8080",
            "http://127.0.0.1:8080",
            "https://127.0.0.1:8080",
        ]
    )

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        """Accept YAML list or env var as comma-separated origins."""
        if value is None:
            return []
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped == "*":
                return ["*"]
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        if isinstance(value, (list, tuple)):
            return [str(item).strip() for item in value if str(item).strip()]
        return value  # type: ignore[return-value]

    # Optional regex for dev/LAN (tablets often use hostname instead of IP).
    # Set to empty string in production. Env: CORS_ORIGIN_REGEX=...
    CORS_ORIGIN_REGEX: str | None = None

    @model_validator(mode="after")
    def derive_infra_connection_settings(self) -> Self:
        host = self.NILO_INFRA_HOST.strip()
        if self.MONGODB_HOST is None:
            object.__setattr__(self, "MONGODB_HOST", host)
        if self.MINIO_ENDPOINT is None:
            object.__setattr__(
                self, "MINIO_ENDPOINT", f"{host}:{self.MINIO_API_PORT}"
            )
        if self.MINIO_PUBLIC_ENDPOINT is None:
            public_host = (self.MINIO_PUBLIC_HOST or host).strip()
            pub_secure = (
                self.MINIO_PUBLIC_SECURE
                if self.MINIO_PUBLIC_SECURE is not None
                else self.MINIO_SECURE
            )
            public_port = self.MINIO_PUBLIC_PORT
            if public_port is None:
                public_port = 443 if pub_secure else self.MINIO_API_PORT
            if pub_secure and public_port == 443:
                public_endpoint = public_host
            elif not pub_secure and public_port == 80:
                public_endpoint = public_host
            else:
                public_endpoint = f"{public_host}:{public_port}"
            object.__setattr__(self, "MINIO_PUBLIC_ENDPOINT", public_endpoint)
        return self

    def minio_presign_secure(self) -> bool:
        """Whether presigned GET/PUT URLs must use https://."""
        if self.MINIO_PUBLIC_SECURE is not None:
            return self.MINIO_PUBLIC_SECURE
        return self.MINIO_SECURE

    @property
    def mongodb_admin_uri(self) -> str:
        """Connection URI using admin credentials (for provisioning only)."""
        user = quote_plus(self.MONGODB_ADMIN_USER)
        pw = quote_plus(self.MONGODB_ADMIN_PASSWORD)
        return (
            f"mongodb://{user}:{pw}@{self.MONGODB_HOST}:{self.MONGODB_PORT}"
            f"/?authSource={self.MONGODB_ADMIN_AUTH_SOURCE}"
        )

    @property
    def mongodb_app_uri(self) -> str:
        """Connection URI using the application user against its database."""
        user = quote_plus(self.MONGODB_APP_USER)
        pw = quote_plus(self.MONGODB_APP_PASSWORD)
        return (
            f"mongodb://{user}:{pw}@{self.MONGODB_HOST}:{self.MONGODB_PORT}"
            f"/{self.MONGODB_DB}?authSource={self.MONGODB_DB}"
        )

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


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
