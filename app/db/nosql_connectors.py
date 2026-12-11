"""Conectores a los motores NoSQL (MongoDB, Cassandra y Neo4j)."""
from __future__ import annotations

import importlib
import subprocess
import time
from typing import Any, Iterable

from config.settings import Settings


class MongoConnector:
    def __init__(self, s: Settings):
        from pymongo import MongoClient
        self.client = MongoClient(s.mongo_uri, serverSelectionTimeoutMS=8000)
        self.db_name = s.mongo_database

    def ping(self) -> str:
        return self.client.server_info()["version"]

    def reset(self):
        self.client.drop_database(self.db_name)
        return self.client[self.db_name]

    def close(self):
        self.client.close()


def _connection_class():
    """cassandra-driver en Python 3.12 ya no trae asyncore: probamos reactores."""
    for mod, cls in (("cassandra.io.libevreactor", "LibevConnection"),
                     ("cassandra.io.asyncioreactor", "AsyncioConnection"),
                     ("cassandra.io.asyncorereactor", "AsyncoreConnection")):
        try:
            return getattr(importlib.import_module(mod), cls)
        except Exception:  # noqa: BLE001
            continue
    return None


class CassandraConnector:
    """Ejecuta CQL mediante el driver oficial; si no está disponible, recurre a
    `docker exec <contenedor> cqlsh` (ambas vías permitidas por la guía)."""

    def __init__(self, s: Settings):
        self.s = s
        self.mode = "driver"
        self._cluster = self._session = None

    def connect(self, retries: int = 10):
        last: Exception | None = None
        for _ in range(retries):
            try:
                from cassandra.cluster import Cluster
                kwargs: dict[str, Any] = {"port": self.s.cassandra_port, "connect_timeout": 15}
                cc = _connection_class()
                if cc is not None:
                    kwargs["connection_class"] = cc
                self._cluster = Cluster([self.s.cassandra_host], **kwargs)
                self._session = self._cluster.connect()
                self._session.default_timeout = 60
                self.mode = "driver"
                return self
            except Exception as exc:  # noqa: BLE001
                last = exc
                time.sleep(3)
        if self._cqlsh_available():
            self.mode = "cqlsh"
            return self
        raise ConnectionError(f"No fue posible conectar con Cassandra: {last}")

    def _cqlsh_available(self) -> bool:
        try:
            r = subprocess.run(["docker", "exec", self.s.cassandra_container, "cqlsh", "-e", "SELECT now() FROM system.local"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            return r.returncode == 0
        except Exception:  # noqa: BLE001
            return False

    def ping(self) -> str:
        self.connect(retries=2)
        if self.mode == "driver":
            row = self._session.execute("SELECT release_version FROM system.local").one()
            return f"{row.release_version} (driver)"
        return "cqlsh vía docker exec"

    def execute_all(self, statements: Iterable[str]) -> None:
        stmts = list(statements)
        if self.mode == "driver":
            for st in stmts:
                self._session.execute(st)
            return
        # Se envía en UTF-8 explícito: en Windows la codificación por defecto es cp1252
        # y las tildes/eñes llegarían corruptas a cqlsh.
        script = "\n".join(s.rstrip(";") + ";" for s in stmts)
        r = subprocess.run(["docker", "exec", "-i", "-e", "LANG=C.UTF-8", "-e", "PYTHONIOENCODING=utf-8",
                            self.s.cassandra_container, "cqlsh", "--encoding=utf8"],
                           input=script.encode("utf-8"), capture_output=True, timeout=900)
        err = r.stderr.decode("utf-8", errors="replace")
        if r.returncode != 0 or "Error" in err:
            raise RuntimeError(err.strip()[:500])

    def close(self):
        if self._cluster:
            self._cluster.shutdown()


class Neo4jConnector:
    def __init__(self, s: Settings):
        from neo4j import GraphDatabase
        self.driver = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_user, s.neo4j_password))

    def ping(self) -> str:
        info = self.driver.get_server_info()
        return info.agent

    def run(self, query: str, **params):
        with self.driver.session() as session:
            return session.run(query, **params).consume()

    def close(self):
        self.driver.close()
