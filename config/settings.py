"""Configuración centralizada. Todas las credenciales se leen desde variables
de entorno o desde el archivo .env (excluido del control de versiones)."""
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env(key: str, default: str = "") -> str:
    return os.getenv(key, default)


@dataclass(frozen=True)
class Settings:
    # --- IA ---
    gemini_api_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY"))
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    max_correction_retries: int = field(default_factory=lambda: int(_env("MAX_CORRECTION_RETRIES", "5")))

    # --- PostgreSQL ---
    pg_host: str = field(default_factory=lambda: _env("PG_HOST", "localhost"))
    pg_port: int = field(default_factory=lambda: int(_env("PG_PORT", "5432")))
    pg_user: str = field(default_factory=lambda: _env("PG_USER", "poliglota"))
    pg_password: str = field(default_factory=lambda: _env("PG_PASSWORD"))
    pg_database: str = field(default_factory=lambda: _env("PG_DATABASE", "poliglota"))
    pg_sandbox_schema: str = "sandbox"

    # --- MySQL ---
    mysql_host: str = field(default_factory=lambda: _env("MYSQL_HOST", "localhost"))
    mysql_port: int = field(default_factory=lambda: int(_env("MYSQL_PORT", "3306")))
    mysql_user: str = field(default_factory=lambda: _env("MYSQL_USER", "root"))
    mysql_password: str = field(default_factory=lambda: _env("MYSQL_ROOT_PASSWORD"))
    mysql_sandbox_db: str = "poliglota_sandbox"

    # --- MongoDB ---
    mongo_uri: str = field(default_factory=lambda: _env(
        "MONGO_URI",
        f"mongodb://{quote_plus(_env('MONGO_USER', 'poliglota'))}:{quote_plus(_env('MONGO_PASSWORD'))}@"
        f"{_env('MONGO_HOST', 'localhost')}:{_env('MONGO_PORT', '27017')}/?authSource=admin"))
    mongo_database: str = field(default_factory=lambda: _env("MONGO_DATABASE", "poliglota_mongo"))

    # --- Cassandra ---
    cassandra_host: str = field(default_factory=lambda: _env("CASSANDRA_HOST", "localhost"))
    cassandra_port: int = field(default_factory=lambda: int(_env("CASSANDRA_PORT", "9042")))
    cassandra_keyspace: str = field(default_factory=lambda: _env("CASSANDRA_KEYSPACE", "poliglota_ks"))
    cassandra_container: str = field(default_factory=lambda: _env("CASSANDRA_CONTAINER", "poliglota-cassandra"))

    # --- Neo4j ---
    neo4j_uri: str = field(default_factory=lambda: _env("NEO4J_URI", "bolt://localhost:7687"))
    neo4j_user: str = field(default_factory=lambda: _env("NEO4J_USER", "neo4j"))
    neo4j_password: str = field(default_factory=lambda: _env("NEO4J_PASSWORD"))

    # --- Rango permitido de registros por tabla ---
    min_records: int = 1
    max_records: int = 50

    output_dir: Path = BASE_DIR / "salidas"


def get_settings() -> Settings:
    return Settings()
