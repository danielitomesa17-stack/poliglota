"""Generador de valores sintéticos guiado por tipo, nombre de columna y CHECK."""
from __future__ import annotations

import datetime as dt
import json
import random
import re
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from faker import Faker

from app.models.schema import Column, Table

INT_RANGES = {"tinyint": (0, 127), "smallint": (0, 32767), "mediumint": (0, 8_388_607),
              "int": (0, 2_147_483_647), "integer": (0, 2_147_483_647), "bigint": (0, 9_000_000_000)}
NAME_RANGES = [(r"edad|age", (18, 80)), (r"cantidad|stock|qty|unidades|cupo", (1, 100)),
               (r"a[nñ]o|year|anio", (1995, 2025)), (r"nota|calificacion|grade", (0, 5)),
               (r"precio|price|costo|valor|monto|total|salario|sueldo", (1, 5000)),
               (r"porcentaje|descuento|percent", (0, 100)), (r"semestre", (1, 10)),
               (r"credito", (1, 6)), (r"rating|puntuacion|estrellas", (1, 5)), (r"duracion|minutos", (1, 300))]

_NUM = r"(-?\d+(?:\.\d+)?)"
_ID = r"([A-Za-z_]\w*)"


@dataclass
class ColumnRules:
    lo: float | None = None
    hi: float | None = None
    lo_strict: bool = False
    hi_strict: bool = False
    choices: list = field(default_factory=list)
    min_len: int | None = None
    patterns: list[str] = field(default_factory=list)
    greater_than: list[tuple[str, bool]] = field(default_factory=list)  # (otra_col, estricto)


def normalize_check(clause: str) -> str:
    c = re.sub(r"::(character varying|double precision|timestamp(?: with(?:out)? time zone)?|\w+)(\[\])?", "", clause, flags=re.I)
    c = c.replace("`", "").replace('"', "")
    c = re.sub(r"_utf8mb4\\?'", "'", c)
    for _ in range(3):
        c = re.sub(r"\(\s*(-?\d+(?:\.\d+)?|'[^']*'|[A-Za-z_]\w*)\s*\)", r"\1", c)
    return c


def parse_checks(table: Table) -> dict[str, ColumnRules]:
    rules: dict[str, ColumnRules] = {}
    names = {c.name.lower(): c.name for c in table.columns}

    def r(col: str) -> ColumnRules | None:
        real = names.get(col.lower())
        return rules.setdefault(real, ColumnRules()) if real else None

    for raw in table.checks:
        c = normalize_check(raw)
        for col, a, b in re.findall(rf"{_ID}\s+BETWEEN\s+{_NUM}\s+AND\s+{_NUM}", c, re.I):
            if (cr := r(col)):
                cr.lo, cr.hi = float(a), float(b)
        for col, body in re.findall(rf"{_ID}\s+IN\s*\(([^)]*)\)", c, re.I):
            if (cr := r(col)):
                cr.choices = _parse_list(body)
        for col, body in re.findall(rf"{_ID}\s*=\s*ANY\s*\(\s*\(?\s*ARRAY\s*\[(.*?)\]", c, re.I):
            if (cr := r(col)):
                cr.choices = _parse_list(body)
        for col, op, num in re.findall(rf"{_ID}\s*(>=|<=|>|<|<>|!=)\s*{_NUM}", c):
            if (cr := r(col)):
                _apply_bound(cr, op, float(num))
        for num, op, col in re.findall(rf"{_NUM}\s*(>=|<=|>|<)\s*{_ID}", c):
            if (cr := r(col)):
                inv = {">": "<", "<": ">", ">=": "<=", "<=": ">="}[op]
                _apply_bound(cr, inv, float(num))
        for col, op, num in re.findall(rf"(?:CHAR_LENGTH|LENGTH)\s*\(\s*{_ID}\s*\)\s*(>=|>)\s*{_NUM}", c, re.I):
            if (cr := r(col)):
                cr.min_len = int(float(num)) + (1 if op == ">" else 0)
        for col, pat in re.findall(rf"{_ID}\s*~\*?\s*'((?:[^']|'')*)'", c):
            if (cr := r(col)):
                cr.patterns.append(pat.replace("''", "'"))
        for col, pat in re.findall(rf"{_ID}\s+(?:NOT\s+)?(?:REGEXP|RLIKE)\s+'((?:[^']|'')*)'", c, re.I):
            if (cr := r(col)):
                cr.patterns.append(pat.replace("''", "'"))
        for col, pat in re.findall(rf"REGEXP_LIKE\s*\(\s*{_ID}\s*,\s*'((?:[^']|'')*)'", c, re.I):
            if (cr := r(col)):
                cr.patterns.append(pat.replace("''", "'"))
        for a, op, b in re.findall(rf"{_ID}\s*(>=|>|<=|<)\s*{_ID}", c):
            if a.lower() in names and b.lower() in names:
                if op in (">", ">="):
                    r(a).greater_than.append((names[b.lower()], op == ">"))
                else:
                    r(b).greater_than.append((names[a.lower()], op == "<"))
    return rules


def _apply_bound(cr: ColumnRules, op: str, v: float) -> None:
    if op in (">", ">="):
        if cr.lo is None or v >= cr.lo:
            cr.lo, cr.lo_strict = v, op == ">"
    elif op in ("<", "<="):
        if cr.hi is None or v <= cr.hi:
            cr.hi, cr.hi_strict = v, op == "<"


def _parse_list(body: str) -> list:
    items = re.findall(r"'((?:[^']|'')*)'|(-?\d+(?:\.\d+)?)", body)
    out = []
    for s, n in items:
        out.append(s.replace("''", "'") if s or not n else (float(n) if "." in n else int(n)))
    return out


class ValueFactory:
    def __init__(self, seed: int | None = None):
        self.fake = Faker("es_ES")
        self.rng = random.Random(seed)
        if seed is not None:
            Faker.seed(seed)
        self.used: dict[tuple[str, str], set] = {}
        self.counters: dict[tuple[str, str], int] = {}

    # ---------------------------------------------------------------- API
    def value(self, table: Table, col: Column, rules: ColumnRules | None, unique: bool = False,
              attempt: int = 0, shrink: int = 0):
        self._shrink = shrink
        for _ in range(30):
            v = self._raw(table, col, rules, attempt)
            if not unique:
                return v
            key = (table.name, col.name)
            seen = self.used.setdefault(key, set())
            if v not in seen:
                seen.add(v)
                return v
            if rules and rules.patterns:
                continue  # con patrón regex no se agrega sufijo: se regenera
            v = self._uniquify(table, col, v)
            if v not in seen:
                seen.add(v)
                return v
        raise ValueError(f"No se pudo generar un valor único para {table.name}.{col.name}")

    def next_int(self, table: str, col: str, start: int = 0) -> int:
        key = (table, col)
        self.counters[key] = max(self.counters.get(key, 0), start) + 1
        return self.counters[key]

    # ---------------------------------------------------------------- internos
    def _uniquify(self, table: Table, col: Column, v):
        if isinstance(v, str):
            suffix = f"_{self.next_int(table.name, col.name)}"
            limit = col.max_length or 255
            if "@" in v and limit > len(suffix) + 5:
                user, dom = v.split("@", 1)
                return f"{user[: max(1, limit - len(dom) - len(suffix) - 1)]}{suffix}@{dom}"
            return (v[: max(1, limit - len(suffix))] + suffix)[:limit]
        if isinstance(v, int) and not isinstance(v, bool):
            return v + self.rng.randint(1, 10_000)
        return v

    def _bounds(self, col: Column, rules: ColumnRules | None, attempt: int) -> tuple[float, float]:
        t = col.data_type
        lo, hi = INT_RANGES.get(t, (0, 2_147_483_647))
        if t in ("decimal", "numeric") and col.num_precision:
            scale = col.num_scale or 0
            hi = 10 ** (col.num_precision - scale) - 1
            lo = 0
        name_range = next((rg for pat, rg in NAME_RANGES if re.search(pat, col.name, re.I)), None)
        if name_range and attempt < 3:
            lo, hi = max(lo, name_range[0]), min(hi, name_range[1])
        elif attempt < 3:
            hi = min(hi, 1000)
        if rules:
            if rules.lo is not None:
                lo = max(lo, rules.lo + (1e-6 if rules.lo_strict else 0))
            if rules.hi is not None:
                hi = min(hi, rules.hi - (1e-6 if rules.hi_strict else 0))
        if col.unsigned:
            lo = max(lo, 0)
        if lo > hi:
            lo, hi = (rules.lo if rules and rules.lo is not None else 0), (rules.hi if rules and rules.hi is not None else lo + 100)
        shrink = getattr(self, "_shrink", 0)
        if shrink:  # reparación de CHECK compuestos: acercar valores al límite inferior
            hi = lo + (hi - lo) / (4 ** shrink)
        return lo, hi

    def _raw(self, table: Table, col: Column, rules: ColumnRules | None, attempt: int):
        f, rng, n, t = self.fake, self.rng, col.name.lower(), col.data_type
        if rules and rules.choices:
            return rng.choice(rules.choices)
        if col.enum_values:
            return rng.choice(col.enum_values)
        if t in ("bool", "boolean"):
            return rng.choice([True, False])
        if t == "bit":
            return rng.choice([0, 1])
        if t == "tinyint" and "tinyint(1)" in col.full_type.lower():
            return rng.choice([0, 1])
        if t in INT_RANGES or t in ("year",):
            lo, hi = self._bounds(col, rules, attempt) if t != "year" else (1995, 2025)
            import math
            lo_i, hi_i = math.ceil(lo), math.floor(hi)
            return rng.randint(lo_i, max(lo_i, hi_i))
        if t in ("decimal", "numeric", "float", "double", "real", "double precision"):
            lo, hi = self._bounds(col, rules, attempt)
            scale = col.num_scale if col.num_scale is not None else 2
            val = round(rng.uniform(lo, hi), scale)
            if rules and rules.lo is not None and rules.lo_strict and val <= rules.lo:
                val = round(rules.lo + 10 ** -scale if scale else rules.lo + 1, scale)
            return Decimal(str(val)) if t in ("decimal", "numeric") else val
        if t == "date":
            if re.search(r"nacimiento|birth", n):
                return f.date_of_birth(minimum_age=18, maximum_age=70)
            return f.date_between(start_date="-3y", end_date="today")
        if t.startswith("timestamp") or t == "datetime":
            return f.date_time_between(start_date="-3y", end_date="now").replace(microsecond=0)
        if t.startswith("time"):
            return f.time_object()
        if t == "uuid":
            return uuid.uuid4()
        if t in ("json", "jsonb"):
            return json.dumps({"origen": "sintetico", "etiqueta": f.word(), "valor": rng.randint(1, 100)})
        if t in ("blob", "bytea", "binary", "varbinary", "longblob", "mediumblob", "tinyblob"):
            return bytes(rng.getrandbits(8) for _ in range(min(col.max_length or 8, 8)))
        if t in ("inet", "cidr"):
            return f.ipv4()
        return self._text(table, col, rules)

    def _text(self, table: Table, col: Column, rules: ColumnRules | None) -> str:
        if rules and rules.patterns:
            return self._matching(col, rules.patterns)
        return self._plain_text(table, col, rules)

    def _matching(self, col: Column, patterns: list[str]) -> str:
        """Busca un candidato que cumpla todos los patrones regex del CHECK."""
        f, limit = self.fake, col.max_length or 30
        makers = [lambda: f.word().upper(), lambda: f.word(), lambda: f.word().capitalize(),
                  lambda: f.bothify("??##").upper(), lambda: f.bothify("###-???").upper(),
                  lambda: str(self.rng.randint(0, 10 ** min(limit, 9) - 1)), f.email,
                  lambda: f.lexify("?" * min(limit, 6)).upper(), lambda: f.lexify("?" * min(limit, 6))]
        for _ in range(400):
            cand = self.rng.choice(makers)()[:limit]
            try:
                if all(re.search(p, cand) for p in patterns):
                    return cand
            except re.error:
                return cand
        return f.word().upper()[:limit]

    def _plain_text(self, table: Table, col: Column, rules: ColumnRules | None) -> str:
        f, n = self.fake, col.name.lower()
        person = re.search(r"client|persona|contacto|estudiant|alumn|emplead|profesor|docente|usuario|autor|paciente|medic|vendedor", table.name, re.I)
        generators = [
            (r"e?mail|correo", f.email), (r"apellido|last_?name", f.last_name),
            (r"nombre_?completo|full_?name", f.name), (r"usuario|username|login", f.user_name),
            (r"nombre|name", lambda: f.first_name() if person else f"{f.word().capitalize()} {f.word().capitalize()}"),
            (r"tel[eé]fono|celular|phone|movil", lambda: f"3{self.rng.randint(0, 2)}{self.rng.randint(0, 9)}{self.rng.randint(1000000, 9999999)}"),
            (r"direcci[oó]n|address|domicilio", f.street_address), (r"ciudad|city|municipio", f.city),
            (r"pa[ií]s|country", f.country), (r"departamento|provincia|estado_?geo|region", f.state),
            (r"descripci[oó]n|detalle|observaci|comentario|resumen|bio", f.sentence),
            (r"t[ií]tulo|title|asunto", lambda: f.sentence(nb_words=4).rstrip(".")),
            (r"url|web|sitio", f.url), (r"password|clave|contrase", lambda: f.password(length=12)),
            (r"c[oó]digo|code|sku|ref", lambda: f.bothify("??-####").upper()),
            (r"documento|cedula|dni|nit|identificaci", lambda: str(self.rng.randint(10_000_000, 1_999_999_999))),
            (r"empresa|compan|proveedor|marca", f.company), (r"cargo|puesto|job", f.job),
            (r"color", f.color_name), (r"g[eé]nero|sexo", lambda: self.rng.choice(["F", "M"])),
        ]
        text = next((g() for pat, g in generators if re.search(pat, n)), None) or f.word().capitalize()
        limit = col.max_length or (1 if col.data_type == "char" else 255)
        min_len = rules.min_len if rules and rules.min_len else 0
        while len(text) < min_len:
            text += " " + f.word()
        if col.data_type in ("char", "character", "bpchar") and col.max_length:
            text = (text + "X" * col.max_length)[: col.max_length]
        return text[:limit]


def shift_after(value, other, strict: bool):
    """Devuelve un valor >= (o >) other, del mismo tipo que value."""
    if isinstance(other, dt.datetime):
        return other + dt.timedelta(days=random.randint(1, 30), hours=random.randint(0, 12))
    if isinstance(other, dt.date):
        return other + dt.timedelta(days=random.randint(1, 60))
    if isinstance(other, Decimal):
        return other + Decimal(random.randint(1, 50))
    if isinstance(other, (int, float)):
        return other + random.randint(1, 50)
    return value
