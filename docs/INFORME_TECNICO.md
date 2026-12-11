# Informe técnico de evidencias
**Proyecto:** Persistencia políglota con agentes de IA · Bases de Datos II · 2026-2
**Docente:** Manolo Pájaro Borrás
**Integrantes:** _(Daniel Mesa Restrepo)_
**Repositorio:** _(https://github.com/danielitomesa17-stack/poliglota)_  ·  **Video:** _(https://youtu.be/sCqYzcILP0s)_

---

## 1. Objetivo
Construir una aplicación con interfaz gráfica que, mediante un flujo de agentes de IA sobre contenedores Docker, convierta un script relacional (MySQL o PostgreSQL) en tres modelos NoSQL: documental, columnar y de grafos.

## 2. Arquitectura
- **Vista (PyQt6):** carga y previsualización del script, control del número de registros, consola en tiempo real y visores de resultados.
- **Controlador:** `QThread` que ejecuta el orquestador; la comunicación se hace con señales Qt, por lo que la interfaz no se congela.
- **Agentes:** Detector, Corrector (Gemini), Inspector, Poblador, MongoDB, Cassandra y Neo4j.
- **Datos:** conectores aislados por motor; las credenciales provienen solo de `.env`.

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

## 3. Infraestructura
📸 `docker compose ps` con los 5 servicios en estado *healthy*.
![Diagrama ER de poliglota_sandbox](capturas/healthy.png)
📸 Interfaz con los 6 indicadores de servicios en verde.
![Diagrama ER de poliglota_sandbox](capturas/verde.png)
Se puede vizualizar en la app los 6 motores en verde y funcionales, al igual que en Powershell sus respectivos *healthy*.

## 4. Evidencias por fase (script MySQL: `mysql_tienda_con_errores.sql`)

### 4.1 Detección del dialecto
📸 Pestaña **Dialecto**: motor detectado, puntaje y tabla de patrones.
![Diagrama ER de poliglota_sandbox](capturas/dialecto.png)
*Explicación:* Se puede observar el porcentaje de confianza y el puntaje de MySQL bajo patrones y criterios.

### 4.2 Validación y autocorrección
📸 Consola mostrando los errores del intento 1 (estáticos y de ejecución).
![Diagrama ER de poliglota_sandbox](capturas/consola.png)
📸 Pestaña **SQL corregido**: original frente a corregido y diff.
![Diagrama ER de poliglota_sandbox](capturas/corregido.png)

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
![Diagrama ER de poliglota_sandbox](capturas/esquema.png)
📸 DBeaver: diagrama ER de `poliglota_sandbox`.

### 4.4 Poblado sintético
📸 Tabla de resultado del poblado (solicitadas = insertadas).
![Diagrama ER de poliglota_sandbox](capturas/poblador.png)
📸 DBeaver: `SELECT COUNT(*)` por tabla.
![Diagrama ER de poliglota_sandbox](capturas/dbeaver.png)

### 4.5 MongoDB
📸 Pestaña **MongoDB** (justificación).
![Diagrama ER de poliglota_sandbox](capturas/mongodb.png)
📸 Compass: documento de `productos` con `resenas` embebidas y `pedidos` con `productos_refs`.
![Diagrama ER de poliglota_sandbox](capturas/mongo_app.png)

### 4.6 Cassandra
📸 Pestaña **Cassandra** (DDL CQL).
![Diagrama ER de poliglota_sandbox](capturas/cassandra.png)
📸 `cqlsh`: `DESCRIBE TABLES;` y `SELECT * FROM pedidos_by_clientes WHERE id_cliente = 1;`
![Diagrama ER de poliglota_sandbox](capturas/cassandra_app.png)

### 4.7 Neo4j
📸 Pestaña **Neo4j**.
![Diagrama ER de poliglota_sandbox](capturas/neo4j.png)
📸 Neo4j Browser: `MATCH p=()-[]->() RETURN p LIMIT 150;`
![Diagrama ER de poliglota_sandbox](capturas/neo4j_app.png)

## 5. Conclusiones

- Detección y depuración asistida de SQL: limpiar comentarios y literales antes de combinar patrones ponderados, resolver ambigüedades con sqlglot y validar en un entorno aislado con reversión (ROLLBACK) y autocorrección mediante Gemini reduce fallos antes de tocar el esquema final.

-Integridad y poblado sintético confiable: inspeccionar information_schema y poblar en orden topológico —resolviendo dependencias, referencias cíclicas o auto-referenciadas y restricciones— garantiza que los datos generados respeten las reglas del modelo origen.

-Reproducibilidad y trazabilidad: contenerizar los motores mediante docker-compose, mantener la configuración sensible fuera del control de versiones (.env ignorado) y documentar evidencias junto con el repositorio en GitHub facilita verificar y sustentar el sistema en distintos entornos.

