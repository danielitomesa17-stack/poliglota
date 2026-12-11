from app.agents.cassandra_agent import plan_cassandra
from app.agents.data_generator import ValueFactory, parse_checks
from app.agents.mongo_agent import plan_mongo
from app.agents.neo4j_agent import plan_neo4j
from app.models.schema import Column, ForeignKey, SchemaInfo, Table


def col(name, t="int", nullable=False, **kw):
    return Column(name=name, data_type=t, full_type=t, nullable=nullable, **kw)


def schema_tienda() -> SchemaInfo:
    s = SchemaInfo("mysql", "sandbox")
    s.tables["clientes"] = Table("clientes", [col("id", is_auto=True), col("nombre", "varchar", max_length=50)], ["id"])
    s.tables["productos"] = Table("productos", [col("id", is_auto=True), col("nombre", "varchar", max_length=50),
                                                col("precio", "decimal", num_precision=10, num_scale=2)], ["id"],
                                  checks=["(`precio` > 0)"])
    s.tables["pedidos"] = Table("pedidos", [col("id", is_auto=True), col("cliente_id"), col("fecha", "date")], ["id"],
                                foreign_keys=[ForeignKey("fk1", ["cliente_id"], "clientes", ["id"])])
    s.tables["detalle"] = Table("detalle", [col("pedido_id"), col("producto_id"), col("cantidad")],
                                ["pedido_id", "producto_id"],
                                foreign_keys=[ForeignKey("fk2", ["pedido_id"], "pedidos", ["id"]),
                                              ForeignKey("fk3", ["producto_id"], "productos", ["id"])],
                                checks=["(`cantidad` between 1 and 20)"])
    s.tables["resenas"] = Table("resenas", [col("id", is_auto=True), col("producto_id"), col("texto", "varchar", max_length=100)],
                                ["id"], foreign_keys=[ForeignKey("fk4", ["producto_id"], "productos", ["id"])])
    return s


def test_orden_topologico():
    order, deferred = schema_tienda().topological_order()
    assert order.index("clientes") < order.index("pedidos") < order.index("detalle")
    assert order.index("productos") < order.index("resenas")
    assert not deferred


def test_autoreferencia_se_difiere():
    s = SchemaInfo("postgres", "x")
    s.tables["emp"] = Table("emp", [col("id"), col("jefe", nullable=True)], ["id"],
                            foreign_keys=[ForeignKey("f", ["jefe"], "emp", ["id"])])
    _, deferred = s.topological_order()
    assert deferred and deferred[0][0] == "emp"


def test_plan_mongo():
    s = schema_tienda()
    assert s.is_junction("detalle")
    p = plan_mongo(s)
    assert "resenas" in p.embedded and p.embedded["resenas"][0] == "productos"
    assert "detalle" in p.many_to_many
    assert "pedidos" in p.collections  # referenciada por detalle → colección propia


def test_plan_cassandra_claves_validas():
    p = plan_cassandra(schema_tienda())
    names = {t.name for t in p.tables}
    assert {"pedidos_by_clientes", "resenas_by_productos", "productos_by_pedidos"} <= names
    for t in p.tables:
        assert t.partition and "PRIMARY KEY" in t.ddl("ks")


def test_plan_neo4j():
    p = plan_neo4j(schema_tienda())
    assert "detalle" not in p.nodes
    assert any(r["kind"] == "junction" for r in p.rels)


def test_checks_parseados_y_respetados():
    s = schema_tienda()
    rules = parse_checks(s.tables["detalle"])
    assert rules["cantidad"].lo == 1 and rules["cantidad"].hi == 20
    pg = Table("t", [col("nota", "numeric", num_precision=3, num_scale=2), col("estado", "varchar", max_length=10)],
               checks=["((nota >= (0)::numeric) AND (nota <= (5)::numeric))",
                       "((estado)::text = ANY ((ARRAY['a'::character varying, 'b'::character varying])::text[]))"])
    r = parse_checks(pg)
    assert r["nota"].hi == 5 and r["estado"].choices == ["a", "b"]
    f = ValueFactory(seed=1)
    for _ in range(50):
        assert 0 <= f.value(pg, pg.columns[0], r["nota"]) <= 5
