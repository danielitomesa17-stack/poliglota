# Informe técnico de evidencias
**Proyecto:** Persistencia políglota con agentes de IA · Bases de Datos II · 2026-2
**Docente:** Manolo Pájaro Borrás
**Integrantes:** _(nombres y códigos)_
**Repositorio:** _(enlace)_  ·  **Video:** _(enlace)_

> Reemplace cada marcador `📸` por la captura correspondiente (guárdelas en `docs/img/`).

---

## 1. Objetivo
Construir una aplicación con interfaz gráfica que, mediante un flujo de agentes de IA sobre contenedores Docker, convierta un script relacional (MySQL o PostgreSQL) en tres modelos NoSQL: documental, columnar y de grafos.

## 2. Arquitectura
- **Vista (PyQt6):** carga y previsualización del script, control del número de registros, consola en tiempo real y visores de resultados.
- **Controlador:** `QThread` que ejecuta el orquestador; la comunicación se hace con señales Qt, por lo que la interfaz no se congela.
- **Agentes:** Detector, Corrector (Gemini), Inspector, Poblador, MongoDB, Cassandra y Neo4j.
- **Datos:** conectores aislados por motor; las credenciales provienen solo de `.env`.

📸 *Diagrama de arquitectura (el diagrama Mermaid del README).*

## 3. Infraestructura
📸 `docker compose ps` con los 5 servicios en estado *healthy*.
📸 Interfaz con los 6 indicadores de servicios en verde.

## 4. Evidencias por fase (script MySQL: `mysql_tienda_con_errores.sql`)

### 4.1 Detección del dialecto
📸 Pestaña **Dialecto**: motor detectado, puntaje y tabla de patrones.
*Explicación:* los comentarios y literales se eliminan antes de evaluar, así que palabras como "SERIAL" dentro de un texto no afectan el resultado.

### 4.2 Validación y autocorrección
📸 Consola mostrando los errores del intento 1 (estáticos y de ejecución).
📸 Pestaña **SQL corregido**: original frente a corregido y diff.

| Error sembrado | Detectado por | Corrección aplicada |
|---|---|---|
| E1 `VARCHR` | sqlglot + MySQL | `VARCHAR` |
| E2 coma faltante | sqlglot + MySQL | _completar_ |
| E3 `DECIMAL(10,2` | sqlglot + MySQL | _completar_ |
| E4 `NOT NUL` | sqlglot + MySQL | _completar_ |
| E5 FK a `cliente` | ejecución (1824) | _completar_ |
| E6 orden de creación | ejecución | _completar_ |
| E7 FK a columna inexistente | ejecución | _completar_ |

### 4.3 Materialización e inspección
📸 Pestaña **Esquema y datos** (árbol de tablas, PK, FK y CHECK).
📸 DBeaver: diagrama ER de `poliglota_sandbox`.

### 4.4 Poblado sintético
📸 Tabla de resultado del poblado (solicitadas = insertadas).
📸 DBeaver: `SELECT COUNT(*)` por tabla.

### 4.5 MongoDB
📸 Pestaña **MongoDB** (justificación).
📸 Compass: documento de `productos` con `resenas` embebidas y `pedidos` con `productos_refs`.

### 4.6 Cassandra
📸 Pestaña **Cassandra** (DDL CQL).
📸 `cqlsh`: `DESCRIBE TABLES;` y `SELECT * FROM pedidos_by_clientes WHERE id_cliente = 1;`

### 4.7 Neo4j
📸 Pestaña **Neo4j**.
📸 Neo4j Browser: `MATCH p=()-[]->() RETURN p LIMIT 150;`

## 5. Evidencias con el script PostgreSQL (`postgres_universidad_con_errores.sql`)
Repita las capturas clave. Destaque el ENUM usado antes de crearse, la FK auto-referenciada `id_jefe` (se completa con UPDATE) y la tabla puente `inscripciones`.

## 6. Decisiones de modelado (para la sustentación)
**MongoDB.** Se embebe cuando la relación es 1:N, la FK es NOT NULL y la tabla hija no es referenciada por otra (composición: siempre se consulta junto al padre y su tamaño está acotado). Se referencia cuando la entidad es independiente o la relación es N:M, para evitar duplicación y documentos que crezcan sin límite (límite de 16 MB).

**Cassandra.** Se diseña a partir de las consultas. La clave de partición agrupa los datos que se leen juntos (todos los pedidos de un cliente) y la de clustering los ordena y los hace únicos. La desnormalización reemplaza al JOIN; el costo es una escritura duplicada.

**Neo4j.** Las relaciones son ciudadanos de primera clase. Las FK se convierten en aristas dirigidas y las tablas puente desaparecen como nodos para volverse aristas con propiedades, lo que permite recorridos de varios saltos sin JOIN.

## 7. Preguntas frecuentes en la defensa
1. **¿Por qué ROLLBACK si MySQL hace commit implícito con DDL?** Por eso la validación en MySQL se hace además en una base efímera que se elimina; en PostgreSQL el DDL sí es transaccional.
2. **¿Cómo se garantiza la cantidad exacta?** Se omiten los INSERT del script original, se inserta fila por fila con reparación y se verifica con `COUNT(*)`.
3. **¿Qué pasa con una FK auto-referenciada?** Se inserta con NULL y luego se completa con UPDATE para formar una jerarquía.
4. **¿Por qué no hay FK en Cassandra?** Porque es un almacén distribuido sin JOIN; la integridad se resuelve al escribir.
5. **¿Dónde está la API Key?** Solo en `.env`, que no se versiona.

## 8. Conclusiones
_(Redacte 3 a 5 conclusiones propias.)_
