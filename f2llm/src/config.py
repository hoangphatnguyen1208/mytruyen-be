import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    model_dir: str
    catalog_dsn: str
    rabbitmq_url: str

    @classmethod
    def from_env(cls):
        return cls(
            model_dir=os.getenv("MODEL_DIR", "/opt/f2/model"),
            catalog_dsn=os.environ["CATALOG_DSN"].replace("postgresql+asyncpg://", "postgresql://"),
            rabbitmq_url=os.environ["RABBITMQ_URL"],
        )
