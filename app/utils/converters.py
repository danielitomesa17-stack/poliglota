"""Conversión de valores devueltos por los drivers SQL a cada motor destino."""
from __future__ import annotations

import datetime as dt
import json
import uuid
from decimal import Decimal
from typing import Any


def _timedelta_to_str(v: dt.timedelta) -> str:
    total = int(v.total_seconds())
    return f"{total // 3600:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}"


def to_mongo(v: Any) -> Any:
    from bson.decimal128 import Decimal128
    if isinstance(v, Decimal):
        return Decimal128(v)
    if isinstance(v, dt.datetime):
        return v
    if isinstance(v, dt.date):
        return dt.datetime(v.year, v.month, v.day)
    if isinstance(v, dt.time):
        return v.isoformat()
    if isinstance(v, dt.timedelta):
        return _timedelta_to_str(v)
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v)
    if isinstance(v, str) and v[:1] in "{[":
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def to_neo4j(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (dt.datetime, dt.date)):
        return v
    if isinstance(v, dt.time):
        return v.isoformat()
    if isinstance(v, dt.timedelta):
        return _timedelta_to_str(v)
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v).hex()
    if isinstance(v, (dict, list)):
        return json.dumps(v, default=str, ensure_ascii=False)
    return v


def json_default(v: Any) -> Any:
    if isinstance(v, (dt.date, dt.datetime, dt.time)):
        return v.isoformat()
    if isinstance(v, dt.timedelta):
        return _timedelta_to_str(v)
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).hex()
    return str(v)


def sql_to_cql_type(data_type: str) -> str:
    t = data_type.lower()
    if t in ("bigint", "bigserial", "int8"):
        return "bigint"
    if t in ("int", "integer", "mediumint", "smallint", "tinyint", "serial", "smallserial",
             "int2", "int4", "year"):
        return "int"
    if t in ("decimal", "numeric"):
        return "decimal"
    if t in ("float", "real", "float4"):
        return "float"
    if t in ("double", "double precision", "float8"):
        return "double"
    if t in ("bool", "boolean", "bit"):
        return "boolean"
    if t == "date":
        return "date"
    if t.startswith("timestamp") or t == "datetime":
        return "timestamp"
    if t == "uuid":
        return "uuid"
    if t in ("blob", "bytea", "binary", "varbinary", "longblob", "mediumblob", "tinyblob"):
        return "blob"
    return "text"


def to_cql_literal(v: Any, cql_type: str) -> str:
    if v is None:
        return "null"
    if cql_type == "boolean":
        if isinstance(v, (bytes, bytearray)):
            v = int.from_bytes(v, "big")
        return "true" if bool(v) else "false"
    if cql_type in ("int", "bigint"):
        if isinstance(v, (bytes, bytearray)):
            v = int.from_bytes(v, "big")
        return str(int(v))
    if cql_type in ("decimal", "float", "double"):
        return str(v)
    if cql_type == "uuid":
        return str(v)
    if cql_type == "blob":
        return "0x" + bytes(v).hex()
    if cql_type == "date":
        if isinstance(v, dt.datetime):
            v = v.date()
        return f"'{v.isoformat()}'"
    if cql_type == "timestamp":
        if isinstance(v, dt.date) and not isinstance(v, dt.datetime):
            v = dt.datetime(v.year, v.month, v.day)
        if isinstance(v, dt.datetime):
            return f"'{v.strftime('%Y-%m-%d %H:%M:%S')}+0000'"
    if isinstance(v, dt.timedelta):
        v = _timedelta_to_str(v)
    if isinstance(v, (dict, list)):
        v = json.dumps(v, default=str, ensure_ascii=False)
    if isinstance(v, (dt.date, dt.time)):
        v = v.isoformat()
    return "'" + str(v).replace("'", "''") + "'"
