# Poliglota — Persistencia políglota con agentes de IA

Aplicación de escritorio (**PyQt6**) que recibe un script SQL de **MySQL o PostgreSQL**, detecta su dialecto, lo valida y lo corrige con **Google Gemini**, lo materializa en Docker, lo puebla con la cantidad exacta de registros que indique el usuario y lo migra automáticamente a **MongoDB** (documental), **Apache Cassandra** (columnar) y **Neo4j** (grafos).

> Proyecto final · Bases de Datos II · 2026-2

---

## 1. Arquitectura

```mermaid
flowchart LR
    UI[Vista PyQt6<br/>main_window.py] -->|señales Qt| C[Controlador<br/>QThread worker]
    C --> O[Orquestador]
    O --> A1[1 · Detector + Corrector<br/>sqlglot + Gemini]
    O --> A2[2 · Inspector<br/>information_schema]
    O --> A3[3 · Poblador<br/>orden topológico]
    O --> A4[4 · Agente MongoDB]
    O --> A5[5 · Agente Cassandra]
    O --> A6[6 · Agente Neo4j]
    A1 & A2 & A3 --> SQL[(MySQL / PostgreSQL)]
    A4 --> M[(MongoDB)]
    A5 --> K[(Cassandra)]
    A6 --> N[(Neo4j)]
```

Arquitectura por capas (MVC):

```
poliglota/
├── main.py                      # punto de entrada
├── docker-compose.yml           # los 5 motores, con healthchecks y volúmenes
├── requirements.txt · .env.example · .gitignore
├── config/settings.py           # configuración leída SOLO de variables de entorno
├── app/
│   ├── views/                   # VISTA: ventana PyQt6, resaltado SQL, estilos
│   ├── controllers/             # CONTROLADOR: QThread que ejecuta los agentes sin congelar la UI
│   ├── agents/                  # LÓGICA: orquestador + 7 agentes + cliente Gemini
│   ├── db/                      # ACCESO A DATOS: conectores SQL y NoSQL
│   ├── models/schema.py         # modelo del esquema descubierto (tablas, PK, FK, CHECK)
│   └── utils/                   # separación de sentencias, conversión de tipos
├── ejemplos_sql/                # scripts de prueba con errores intencionales
├── docs/INFORME_TECNICO.md      # plantilla del informe de evidencias
├── tests/                       # pruebas unitarias (pytest)
└── salidas/                     # artefactos de cada ejecución (ignorado en git)
```

## 2. Requisitos previos

- Python 3.10 o superior
- Docker Desktop (o Docker Engine + Compose v2), con al menos **4 GB de RAM** asignados (Cassandra y Neo4j son exigentes)
- Una API Key de Gemini: <https://aistudio.google.com/apikey>

## 3. Instalación paso a paso

```bash
# 1. Clonar el repositorio
git clone https://github.com/<usuario>/poliglota.git
cd poliglota

# 2. Entorno virtual
python -m venv venv
# Windows:      venv\Scripts\activate
# Linux/macOS:  source venv/bin/activate

# 3. Dependencias
pip install -r requirements.txt

# 4. Variables de entorno
cp .env.example .env          # en Windows: copy .env.example .env
#    edite .env: GEMINI_API_KEY y las contraseñas de cada motor
```

### Configuración de la API Key
La clave **nunca** se escribe en el código. Se define únicamente en `.env`:
```
GEMINI_API_KEY=su_clave_real
GEMINI_MODEL=gemini-3.5-flash-lite
```
`.env` está en `.gitignore`; al repositorio solo se sube `.env.example` sin claves reales.

## 4. Levantar los contenedores

```bash
docker compose up -d
docker compose ps        # espere a que los 5 servicios aparezcan como "healthy"
```

| Servicio   | Contenedor            | Puerto(s)   | Herramienta de verificación |
|------------|-----------------------|-------------|-----------------------------|
| PostgreSQL | poliglota-postgres    | 5432        | DBeaver                     |
| MySQL      | poliglota-mysql       | 3306        | DBeaver                     |
| MongoDB    | poliglota-mongodb     | 27017       | MongoDB Compass / mongosh   |
| Cassandra  | poliglota-cassandra   | 9042        | `docker exec -it poliglota-cassandra cqlsh` |
| Neo4j      | poliglota-neo4j       | 7474 / 7687 | Neo4j Browser → <http://localhost:7474> |

> Cassandra tarda entre 1 y 2 minutos en aceptar conexiones la primera vez.

## 5. Ejecutar la interfaz

```bash
python main.py
```

1. Pulse **Verificar servicios**: los seis indicadores deben quedar en verde.
2. **Cargar archivo .sql…** y elija, por ejemplo, `ejemplos_sql/mysql_tienda_con_errores.sql`.
3. Indique los **registros por tabla** (1 a 50).
4. Pulse **▶ Ejecutar flujo completo** (o una fase concreta con los botones 1 a 6).
5. Revise las pestañas: *Consola*, *Dialecto*, *SQL corregido*, *Esquema y datos*, *MongoDB*, *Cassandra* y *Neo4j*.

Cada ejecución guarda sus artefactos en `salidas/<fecha_hora>/`: script corregido, esquema inspeccionado (JSON), documentos de MongoDB, script `.cql` y sentencias Cypher.

## 6. Cómo funciona cada fase

| Fase | Agente | Qué hace |
|------|--------|----------|
| 1 | Detector | Quita comentarios y literales de texto y suma patrones ponderados exclusivos de cada motor (p. ej. `AUTO_INCREMENT`, `ENGINE=`, backticks frente a `SERIAL`, `::`, `CREATE TYPE … AS ENUM`). Si hay empate, decide sqlglot. |
| 1 | Corrector | Valida con **sqlglot** y ejecuta el script real en Docker dentro de una transacción con **ROLLBACK**. Envía todos los errores a Gemini y repite el ciclo hasta obtener cero errores (máximo `MAX_CORRECTION_RETRIES`). En PostgreSQL el DDL es transaccional y se usa un esquema temporal; en MySQL, donde el DDL hace *commit* implícito, se usa además una base efímera que se elimina al terminar. |
| 2 | Inspector | Recrea la base *sandbox*, aplica solo el DDL y lee `information_schema` (tables, columns, table_constraints, key_column_usage, referential_constraints, check_constraints) para obtener tipos, PK, UNIQUE, FK y CHECK. |
| 3 | Poblador | Ordena las tablas topológicamente (padres antes que hijos), genera valores según tipo, longitud, ENUM y CHECK, e inserta fila por fila. Ante una violación (NOT NULL, UNIQUE, FK, CHECK, longitud o rango) diagnostica la causa y repara la fila; para CHECK complejos pide ayuda a Gemini. Las auto-referencias y los ciclos se completan con UPDATE al final. Verifica `COUNT(*) = N` en cada tabla. |
| 4 | MongoDB | **Embebe** las tablas hoja con FK NOT NULL (1:N fuerte), **referencia** las N:M (arreglo de ids con atributos de la relación) y mantiene colecciones propias para las entidades independientes. |
| 5 | Cassandra | Modelo *query-driven*: una tabla por entidad (partición = PK) y una tabla `<hijo>_by_<padre>` por cada FK (partición = FK, clustering = PK del hijo) con columnas del padre desnormalizadas. Sin JOIN ni FK. |
| 6 | Neo4j | Entidades → nodos con etiqueta singular en PascalCase; FK → relaciones dirigidas hijo→padre; tablas puente → aristas directas con propiedades. |

## 7. Verificación en cada motor

```sql
-- DBeaver (MySQL: base poliglota_sandbox | PostgreSQL: esquema sandbox)
SELECT COUNT(*) FROM clientes;
```
```javascript
// mongosh "mongodb://poliglota:<clave>@localhost:27017/?authSource=admin"
use poliglota_mongo
db.productos.findOne({ resenas: { $exists: true } })
```
```sql
-- docker exec -it poliglota-cassandra cqlsh
USE poliglota_ks;
DESCRIBE TABLES;
SELECT * FROM pedidos_by_clientes WHERE id_cliente = 1;
```
```cypher
// Neo4j Browser (http://localhost:7474)
MATCH p=()-[]->() RETURN p LIMIT 150;
```

## 8. Pruebas

Prueba integral con Docker (flujo completo + verificación de datos en los 5 motores):
```bash
python verificar_todo.py 10
```
Genera `salidas/reporte_pruebas.txt`.

Pruebas unitarias:

```bash
pytest -q
```
Cubren la detección de dialecto, la separación de sentencias (incluye `DELIMITER` y `$$`), la validación estática, el orden topológico, la interpretación de CHECK y los planes de modelado NoSQL.

## 9. Solución de problemas

| Síntoma | Solución |
|---------|----------|
| Indicador de Cassandra en rojo | Espere 1–2 minutos tras `docker compose up`. Si el driver falla en su sistema operativo, el agente usa automáticamente `docker exec … cqlsh`. |
| `Authentication failed` en MySQL | Verifique `MYSQL_ROOT_PASSWORD` en `.env`. Si cambió la clave después del primer arranque: `docker compose down -v`. |
| Neo4j no inicia | `NEO4J_PASSWORD` debe tener 8 caracteres o más. |
| `429` / cuota de Gemini | El cliente reintenta con espera exponencial; también puede cambiar `GEMINI_MODEL`. |
| Puerto ocupado | Cambie `PG_PORT`, `MYSQL_PORT`, etc. en `.env`. |
