from pathlib import Path

from app.agents.corrector_agent import static_validate
from app.agents.dialect_agent import detect_dialect
from app.utils.sql_utils import classify, split_statements, strip_comments_and_literals

EJ = Path(__file__).resolve().parent.parent / "ejemplos_sql"


def test_detecta_mysql_en_ejemplo():
    r = detect_dialect((EJ / "mysql_tienda_con_errores.sql").read_text(encoding="utf-8"))
    assert r.dialect == "mysql" and r.scores["mysql"] > r.scores["postgres"]


def test_detecta_postgres_en_ejemplo():
    r = detect_dialect((EJ / "postgres_universidad_con_errores.sql").read_text(encoding="utf-8"))
    assert r.dialect == "postgres" and r.scores["postgres"] > r.scores["mysql"]


def test_literales_y_comentarios_no_engañan():
    sql = "-- usa SERIAL y JSONB\nCREATE TABLE t (id INT AUTO_INCREMENT PRIMARY KEY, d VARCHAR(20) DEFAULT 'SERIAL::text $$');"
    clean = strip_comments_and_literals(sql)
    assert "SERIAL" not in clean
    assert detect_dialect(sql).dialect == "mysql"


def test_split_respeta_delimiter_y_dollar():
    mysql = "CREATE TABLE a(id INT);\nDELIMITER //\nCREATE TRIGGER t BEFORE INSERT ON a FOR EACH ROW BEGIN SET NEW.id=1; END//\nDELIMITER ;\nSELECT 1;"
    assert len(split_statements(mysql)) == 3
    pg = "CREATE FUNCTION f() RETURNS int AS $$ BEGIN RETURN 1; END; $$ LANGUAGE plpgsql; SELECT 'a;b';"
    assert len(split_statements(pg)) == 2


def test_clasificacion():
    assert classify("USE tienda") == "db"
    assert classify("CREATE DATABASE x") == "db"
    assert classify("INSERT INTO a VALUES (1)") == "dml"
    assert classify("CREATE TABLE a (id int)") == "ddl"


def test_validacion_estatica_encuentra_errores():
    errs = static_validate((EJ / "postgres_universidad_con_errores.sql").read_text(encoding="utf-8"), "postgres")
    assert errs, "Debe detectar errores sintácticos"
    assert not static_validate("CREATE TABLE a (id SERIAL PRIMARY KEY, n VARCHAR(10) NOT NULL);", "postgres")
