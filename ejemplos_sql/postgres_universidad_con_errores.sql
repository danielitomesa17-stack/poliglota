-- =============================================================
--  Universidad (PostgreSQL 16) — script CON ERRORES INTENCIONALES
--  Errores sembrados:
--   E1  palabra clave mal escrita     (PRIMERY KEY)
--   E2  tipo inexistente              (INTEGR)
--   E3  paréntesis faltante           (VARCHAR(80)
--   E4  FK hacia columna inexistente  (estudiantes(id_est))
--   E5  tipo ENUM usado antes de crearse
--   E6  CHECK con operador inválido   (=>)
--   E7  tipo incompatible en FK       (VARCHAR → INTEGER)
-- =============================================================

CREATE TABLE departamentos (
    id_departamento SERIAL PRIMERY KEY,                       -- E1
    nombre VARCHAR(80) NOT NULL UNIQUE,
    edificio VARCHAR(40)
);

CREATE TABLE profesores (
    id_profesor SERIAL PRIMARY KEY,
    id_departamento INTEGR NOT NULL REFERENCES departamentos(id_departamento),   -- E2
    nombre VARCHAR(80 NOT NULL,                                -- E3
    email VARCHAR(120) UNIQUE NOT NULL,
    id_jefe INTEGER REFERENCES profesores(id_profesor),       -- auto-referencia (jerarquía)
    fecha_ingreso DATE NOT NULL DEFAULT CURRENT_DATE
);

-- E5: se usa el tipo antes de declararlo
CREATE TABLE estudiantes (
    id_estudiante BIGSERIAL PRIMARY KEY,
    documento VARCHAR(15) NOT NULL UNIQUE,
    nombre VARCHAR(80) NOT NULL,
    apellido VARCHAR(80) NOT NULL,
    fecha_nacimiento DATE,
    jornada jornada_tipo NOT NULL DEFAULT 'diurna',
    semestre SMALLINT NOT NULL CHECK (semestre BETWEEN 1 AND 10),
    creado_en TIMESTAMPTZ DEFAULT now()
);

CREATE TYPE jornada_tipo AS ENUM ('diurna', 'nocturna', 'virtual');

CREATE TABLE cursos (
    id_curso SERIAL PRIMARY KEY,
    codigo VARCHAR(10) NOT NULL UNIQUE,
    nombre VARCHAR(100) NOT NULL,
    creditos SMALLINT NOT NULL CHECK (creditos => 1 AND creditos <= 6),   -- E6
    id_profesor VARCHAR(10) REFERENCES profesores(id_profesor)            -- E7
);

-- Tabla puente N:M estudiantes <-> cursos
CREATE TABLE inscripciones (
    id_estudiante BIGINT NOT NULL REFERENCES estudiantes(id_est),         -- E4
    id_curso INTEGER NOT NULL REFERENCES cursos(id_curso) ON DELETE CASCADE,
    periodo VARCHAR(6) NOT NULL,
    nota NUMERIC(3,2) CHECK (nota >= 0 AND nota <= 5),
    PRIMARY KEY (id_estudiante, id_curso)
);

-- 1:N fuerte estudiante -> contactos de emergencia
CREATE TABLE contactos_emergencia (
    id_contacto SERIAL PRIMARY KEY,
    id_estudiante BIGINT NOT NULL REFERENCES estudiantes(id_estudiante),
    nombre VARCHAR(80) NOT NULL,
    parentesco VARCHAR(30) NOT NULL CHECK (parentesco IN ('madre','padre','hermano','otro')),
    telefono VARCHAR(15) NOT NULL
);
