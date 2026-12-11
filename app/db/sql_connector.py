"""Capa de acceso a MySQL y PostgreSQL (contenedores Docker).

Responsabilidades:
  * Validación real de un script dentro de una transacción con ROLLBACK.
  * Materialización del DDL corregido en la base sandbox.
  * Inspección del catálogo (information_schema).
  * Inserción fila a fila con clasificación de violaciones de restricciones.
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any, Iterable

from app.models.schema import Column, ForeignKey, SchemaInfo, Table
from app.utils.sql_utils import classify
from config.settings import Settings


@dataclass
class ConstraintViolation(Exception):
    kind: str                 # not_null | unique | fk | check | too_long | out_of_range | invalid | other
    message: str
    column: str | None = None
    constraint: str | None = None

    def __str__(self) -> str:
        return f"[{self.kind}] {self.message}"


_MYSQL_CODES = {1048: "not_null", 1364: "not_null", 1062: "unique", 1452: "fk", 1216: "fk",
                3819: "check", 1406: "too_long", 1264: "out_of_range", 1366: "invalid",
                1292: "invalid", 1265: "invalid", 1690: "out_of_range"}
_PG_STATES = {"23502": "not_null", "23505": "unique", "23503": "fk", "23514": "check",
              "22001": "too_long", "22003": "out_of_range", "22P02": "invalid",
              "22007": "invalid", "22008": "invalid", "23P01": "check"}


class SQLConnector:
    def __init__(self, settings: Settings, dialect: str):
        if dialect not in ("mysql", "postgres"):
            raise ValueError(f"Dialecto no soportado: {dialect}")
        self.s = settings
        self.dialect = dialect

    # ------------------------------------------------------------------ conexión
    def _connect(self, database: str | None = None, autocommit: bool = True, schema: str | None = None):
        if self.dialect == "mysql":
            import pymysql
            return pymysql.connect(host=self.s.mysql_host, port=self.s.mysql_port, user=self.s.mysql_user,
                                   password=self.s.mysql_password, database=database, autocommit=autocommit,
                                   charset="utf8mb4", connect_timeout=10,
                                   cursorclass=pymysql.cursors.DictCursor)
        import psycopg
        from psycopg.rows import dict_row
        opts = f"-c search_path={schema},public" if schema else None
        return psycopg.connect(host=self.s.pg_host, port=self.s.pg_port, user=self.s.pg_user,
                               password=self.s.pg_password, dbname=self.s.pg_database,
                               autocommit=autocommit, row_factory=dict_row, connect_timeout=10,
                               options=opts)

    def sandbox_connection(self):
        if self.dialect == "mysql":
            return self._connect(database=self.s.mysql_sandbox_db)
        return self._connect(schema=self.s.pg_sandbox_schema)

    @property
    def sandbox_name(self) -> str:
        return self.s.mysql_sandbox_db if self.dialect == "mysql" else self.s.pg_sandbox_schema

    def q(self, ident: str) -> str:
        """Cita un identificador según el motor."""
        if self.dialect == "mysql":
            return "`" + ident.replace("`", "``") + "`"
        return '"' + ident.replace('"', '""') + '"'

    def ping(self) -> str:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT VERSION() AS v" if self.dialect == "mysql" else "SELECT version() AS v")
            return str(cur.fetchone()["v"]).split(",")[0]

    # ------------------------------------------------------------------ validación
    def validate_in_transaction(self, statements: Iterable[str]) -> list[str]:
        """Ejecuta el script dentro de una transacción y SIEMPRE hace ROLLBACK.
        PostgreSQL: DDL transaccional real + esquema temporal (todo se revierte).
        MySQL: el DDL provoca COMMIT implícito, por eso además se usa una base
        efímera que se elimina al terminar, garantizando cero efectos colaterales."""
        errors: list[str] = []
        stmts = [s for s in statements if classify(s) not in ("db", "session")]
        if self.dialect == "postgres":
            temp = f"val_{uuid.uuid4().hex[:8]}"
            conn = self._connect(autocommit=False)
            try:
                with conn.cursor() as cur:
                    cur.execute(f'CREATE SCHEMA "{temp}"')
                    cur.execute(f'SET LOCAL search_path TO "{temp}"')
                    for idx, st in enumerate(stmts, 1):
                        cur.execute("SAVEPOINT sp")
                        try:
                            cur.execute(st)
                            cur.execute("RELEASE SAVEPOINT sp")
                        except Exception as exc:  # noqa: BLE001
                            cur.execute("ROLLBACK TO SAVEPOINT sp")
                            errors.append(self._fmt_error(idx, st, exc))
            finally:
                conn.rollback()
                conn.close()
            return errors

        temp = f"val_{uuid.uuid4().hex[:8]}"
        admin = self._connect()
        try:
            with admin.cursor() as cur:
                cur.execute(f"CREATE DATABASE `{temp}` CHARACTER SET utf8mb4")
            conn = self._connect(database=temp, autocommit=False)
            try:
                with conn.cursor() as cur:
                    cur.execute("START TRANSACTION")
                    for idx, st in enumerate(stmts, 1):
                        try:
                            cur.execute(st)
                        except Exception as exc:  # noqa: BLE001
                            errors.append(self._fmt_error(idx, st, exc))
                conn.rollback()
            finally:
                conn.close()
        finally:
            with admin.cursor() as cur:
                cur.execute(f"DROP DATABASE IF EXISTS `{temp}`")
            admin.close()
        return errors

    @staticmethod
    def _fmt_error(idx: int, stmt: str, exc: Exception) -> str:
        msg = str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__
        snippet = re.sub(r"\s+", " ", stmt)[:180]
        return f"[ejecución] sentencia #{idx}: {msg}\n    → {snippet}"

    # ------------------------------------------------------------------ materialización
    def materialize(self, statements: Iterable[str]) -> list[str]:
        """Recrea la sandbox y aplica SOLO el DDL. Devuelve las sentencias omitidas."""
        skipped: list[str] = []
        admin = self._connect()
        with admin.cursor() as cur:
            if self.dialect == "mysql":
                cur.execute(f"DROP DATABASE IF EXISTS `{self.sandbox_name}`")
                cur.execute(f"CREATE DATABASE `{self.sandbox_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
            else:
                cur.execute(f'DROP SCHEMA IF EXISTS "{self.sandbox_name}" CASCADE')
                cur.execute(f'CREATE SCHEMA "{self.sandbox_name}"')
        admin.close()
        with self.sandbox_connection() as conn, conn.cursor() as cur:
            for st in statements:
                kind = classify(st)
                if kind != "ddl":
                    skipped.append(st)
                    continue
                cur.execute(st)
        return skipped

    # ------------------------------------------------------------------ inspección
    def inspect_schema(self) -> SchemaInfo:
        sch = self.sandbox_name
        info = SchemaInfo(dialect=self.dialect, database=sch)
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("""SELECT table_name AS t FROM information_schema.tables
                           WHERE table_schema=%s AND table_type='BASE TABLE' ORDER BY table_name""", (sch,))
            for r in cur.fetchall():
                info.tables[r["t"]] = Table(name=r["t"])

            if self.dialect == "mysql":
                cur.execute("""SELECT table_name t, column_name c, data_type dt, column_type ct, is_nullable n,
                                      column_default d, character_maximum_length ml, numeric_precision np,
                                      numeric_scale ns, extra ex
                               FROM information_schema.columns WHERE table_schema=%s
                               ORDER BY table_name, ordinal_position""", (sch,))
            else:
                cur.execute("""SELECT table_name t, column_name c, data_type dt, udt_name ct, is_nullable n,
                                      column_default d, character_maximum_length ml, numeric_precision np,
                                      numeric_scale ns, is_identity ex
                               FROM information_schema.columns WHERE table_schema=%s
                               ORDER BY table_name, ordinal_position""", (sch,))
            enum_cache: dict[str, list[str]] = {}
            for r in cur.fetchall():
                if r["t"] not in info.tables:
                    continue
                col = self._build_column(r, cur, enum_cache)
                info.tables[r["t"]].columns.append(col)

            cur.execute("""SELECT tc.table_name t, tc.constraint_name cn, tc.constraint_type ty, kcu.column_name c
                           FROM information_schema.table_constraints tc
                           JOIN information_schema.key_column_usage kcu
                             ON kcu.constraint_name=tc.constraint_name AND kcu.table_schema=tc.table_schema
                            AND kcu.table_name=tc.table_name
                           WHERE tc.table_schema=%s AND tc.constraint_type IN ('PRIMARY KEY','UNIQUE')
                           ORDER BY tc.table_name, tc.constraint_name, kcu.ordinal_position""", (sch,))
            uniques: dict[tuple[str, str], list[str]] = {}
            for r in cur.fetchall():
                if r["t"] not in info.tables:
                    continue
                if r["ty"] == "PRIMARY KEY":
                    info.tables[r["t"]].primary_key.append(r["c"])
                else:
                    uniques.setdefault((r["t"], r["cn"]), []).append(r["c"])
            for (t, _), cols in uniques.items():
                info.tables[t].unique.append(cols)

            for fk_row in self._foreign_keys(cur, sch):
                t = info.tables.get(fk_row["t"])
                if not t:
                    continue
                fk = next((f for f in t.foreign_keys if f.name == fk_row["cn"]), None)
                if fk is None:
                    fk = ForeignKey(name=fk_row["cn"], columns=[], ref_table=fk_row["rt"], ref_columns=[])
                    t.foreign_keys.append(fk)
                fk.columns.append(fk_row["c"])
                fk.ref_columns.append(fk_row["rc"])

            for t in info.tables.values():  # FK en el orden de las columnas de la tabla
                seen, unique_fks = set(), []
                for fk in t.foreign_keys:   # FK duplicadas (mismas columnas y destino) = una sola relación
                    key = (tuple(fk.columns), fk.ref_table, tuple(fk.ref_columns))
                    if key not in seen:
                        seen.add(key)
                        unique_fks.append(fk)
                t.foreign_keys = unique_fks
                pos = {c.name: i for i, c in enumerate(t.columns)}
                t.foreign_keys.sort(key=lambda f: pos.get(f.columns[0], 0))

            for r in self._checks(cur, sch):
                if r["t"] in info.tables:
                    info.tables[r["t"]].checks.append(r["cc"])
                    info.tables[r["t"]].check_names[r["cn"]] = r["cc"]
        return info

    def _build_column(self, r: dict, cur, enum_cache: dict) -> Column:
        default = r["d"]
        enum_values: list[str] = []
        if self.dialect == "mysql":
            full = r["ct"]
            is_auto = "auto_increment" in (r["ex"] or "").lower()
            unsigned = "unsigned" in full.lower()
            if r["dt"].lower() in ("enum", "set"):
                enum_values = re.findall(r"'((?:[^']|'')*)'", full)
            dtype = r["dt"].lower()
        else:
            dtype = r["dt"].lower()
            full = r["ct"]
            unsigned = False
            is_auto = (r["ex"] == "YES") or (isinstance(default, str) and default.startswith("nextval("))
            if dtype == "user-defined":
                udt = r["ct"]
                if udt not in enum_cache:
                    cur.execute("""SELECT e.enumlabel l FROM pg_type t JOIN pg_enum e ON e.enumtypid=t.oid
                                   WHERE t.typname=%s ORDER BY e.enumsortorder""", (udt,))
                    enum_cache[udt] = [x["l"] for x in cur.fetchall()]
                enum_values = enum_cache[udt]
                dtype = "enum" if enum_values else "text"
            if r["ml"]:
                full = f"{r['ct']}({r['ml']})"
            elif dtype == "numeric" and r["np"]:
                full = f"numeric({r['np']},{r['ns'] or 0})"
        return Column(name=r["c"], data_type=dtype, full_type=full, nullable=r["n"] == "YES",
                      default=default, max_length=r["ml"], num_precision=r["np"], num_scale=r["ns"],
                      is_auto=is_auto, enum_values=enum_values, unsigned=unsigned)

    def _foreign_keys(self, cur, sch: str) -> list[dict]:
        if self.dialect == "mysql":
            cur.execute("""SELECT table_name t, constraint_name cn, column_name c,
                                  referenced_table_name rt, referenced_column_name rc
                           FROM information_schema.key_column_usage
                           WHERE table_schema=%s AND referenced_table_name IS NOT NULL
                           ORDER BY table_name, constraint_name, ordinal_position""", (sch,))
        else:
            cur.execute("""SELECT kcu.table_name t, rc.constraint_name cn, kcu.column_name c,
                                  kcu2.table_name rt, kcu2.column_name rc
                           FROM information_schema.referential_constraints rc
                           JOIN information_schema.key_column_usage kcu
                             ON kcu.constraint_name=rc.constraint_name AND kcu.constraint_schema=rc.constraint_schema
                           JOIN information_schema.key_column_usage kcu2
                             ON kcu2.constraint_name=rc.unique_constraint_name
                            AND kcu2.constraint_schema=rc.unique_constraint_schema
                            AND kcu2.ordinal_position=kcu.position_in_unique_constraint
                           WHERE rc.constraint_schema=%s
                           ORDER BY kcu.table_name, rc.constraint_name, kcu.ordinal_position""", (sch,))
        return cur.fetchall()

    def _checks(self, cur, sch: str) -> list[dict]:
        try:
            cur.execute("""SELECT tc.table_name t, tc.constraint_name cn, cc.check_clause cc
                           FROM information_schema.table_constraints tc
                           JOIN information_schema.check_constraints cc
                             ON cc.constraint_name=tc.constraint_name AND cc.constraint_schema=tc.constraint_schema
                           WHERE tc.table_schema=%s AND tc.constraint_type='CHECK'""", (sch,))
            return [r for r in cur.fetchall() if not str(r["cc"]).upper().rstrip(") ").endswith("IS NOT NULL")]
        except Exception:  # noqa: BLE001  (MySQL < 8.0.16 no expone CHECK)
            return []

    # ------------------------------------------------------------------ datos
    def insert_row(self, conn, table: str, row: dict[str, Any]) -> None:
        cols = list(row)
        if cols:
            sql = (f"INSERT INTO {self.q(table)} ({', '.join(self.q(c) for c in cols)}) "
                   f"VALUES ({', '.join(['%s'] * len(cols))})")
        else:
            sql = (f"INSERT INTO {self.q(table)} () VALUES ()" if self.dialect == "mysql"
                   else f"INSERT INTO {self.q(table)} DEFAULT VALUES")
        try:
            with conn.cursor() as cur:
                cur.execute(sql, [row[c] for c in cols])
        except Exception as exc:  # noqa: BLE001
            raise self._classify(exc) from exc

    def update_row(self, conn, table: str, set_vals: dict, where: dict) -> None:
        sets = ", ".join(f"{self.q(c)}=%s" for c in set_vals)
        cond = " AND ".join(f"{self.q(c)}=%s" for c in where)
        try:
            with conn.cursor() as cur:
                cur.execute(f"UPDATE {self.q(table)} SET {sets} WHERE {cond}",
                            list(set_vals.values()) + list(where.values()))
        except Exception as exc:  # noqa: BLE001
            raise self._classify(exc) from exc

    def fetch_all(self, table: str, conn=None) -> list[dict]:
        own = conn is None
        conn = conn or self.sandbox_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(f"SELECT * FROM {self.q(table)}")
                return [dict(r) for r in cur.fetchall()]
        finally:
            if own:
                conn.close()

    def fetch_columns(self, conn, table: str, cols: list[str]) -> list[tuple]:
        with conn.cursor() as cur:
            cur.execute(f"SELECT {', '.join(self.q(c) for c in cols)} FROM {self.q(table)}")
            return [tuple(r[c] for c in cols) for r in cur.fetchall()]

    def count(self, conn, table: str) -> int:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) AS n FROM {self.q(table)}")
            return int(cur.fetchone()["n"])

    def _classify(self, exc: Exception) -> ConstraintViolation:
        msg = str(exc).strip()
        if self.dialect == "mysql":
            code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else None
            text = exc.args[1] if len(exc.args) > 1 else msg
            kind = _MYSQL_CODES.get(code, "other")
            names = re.findall(r"'([^']+)'", text)
            column = constraint = None
            if kind in ("not_null", "too_long", "out_of_range", "invalid") and names:
                column = names[-1]
            elif kind in ("unique",) and names:
                constraint = names[-1].split(".")[-1]
            elif kind == "check" and names:
                constraint = names[0]
            return ConstraintViolation(kind, text, column, constraint)
        state = getattr(exc, "sqlstate", None)
        diag = getattr(exc, "diag", None)
        column = getattr(diag, "column_name", None) if diag else None
        constraint = getattr(diag, "constraint_name", None) if diag else None
        return ConstraintViolation(_PG_STATES.get(state, "other"), msg.splitlines()[0], column, constraint)
