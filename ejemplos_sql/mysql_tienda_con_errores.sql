-- =============================================================
--  Tienda en línea (MySQL 8) — script CON ERRORES INTENCIONALES
--  Errores sembrados para demostrar la autocorrección:
--   E1  tipo mal escrito            (VARCHR)
--   E2  coma faltante entre columnas
--   E3  paréntesis sin cerrar        (DECIMAL(10,2)
--   E4  palabra clave mal escrita    (NOT NUL)
--   E5  FK a tabla inexistente       (cliente  vs  clientes)
--   E6  FK creada antes que su tabla padre (orden incorrecto)
--   E7  FK hacia columna inexistente (productos.id_producto)
-- =============================================================
CREATE DATABASE IF NOT EXISTS tienda;
USE tienda;

CREATE TABLE categorias (
  id_categoria INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  nombre VARCHR(60) NOT NULL UNIQUE,                         -- E1
  descripcion TEXT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE clientes (
  id_cliente INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  nombre VARCHAR(80) NOT NULL,
  apellido VARCHAR(80) NOT NULL
  email VARCHAR(120) NOT NULL UNIQUE,                        -- E2
  telefono VARCHAR(20),
  ciudad VARCHAR(60) DEFAULT 'Medellín',
  fecha_registro DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- E6: pedidos depende de empleados, que se crea después
CREATE TABLE pedidos (
  id_pedido INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  id_cliente INT UNSIGNED NOT NULL,
  id_empleado INT UNSIGNED,
  fecha_pedido DATE NOT NULL,
  fecha_entrega DATE,
  estado ENUM('pendiente','pagado','enviado','entregado','cancelado') NOT NULL DEFAULT 'pendiente',
  total DECIMAL(12,2) NOT NUL DEFAULT 0,                     -- E4
  CONSTRAINT fk_pedido_cliente FOREIGN KEY (id_cliente) REFERENCES cliente(id_cliente),   -- E5
  CONSTRAINT fk_pedido_empleado FOREIGN KEY (id_empleado) REFERENCES empleados(id_empleado),
  CONSTRAINT chk_total CHECK (total >= 0),
  CONSTRAINT chk_fechas CHECK (fecha_entrega IS NULL OR fecha_entrega >= fecha_pedido)
) ENGINE=InnoDB;

CREATE TABLE empleados (
  id_empleado INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  nombre VARCHAR(80) NOT NULL,
  cargo VARCHAR(50) NOT NULL,
  salario DECIMAL(10,2) NOT NULL,
  CONSTRAINT chk_salario CHECK (salario BETWEEN 1300000 AND 20000000)
) ENGINE=InnoDB;

CREATE TABLE productos (
  id_producto INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  id_categoria INT UNSIGNED NOT NULL,
  sku CHAR(8) NOT NULL UNIQUE,
  nombre VARCHAR(100) NOT NULL,
  precio DECIMAL(10,2 NOT NULL,                              -- E3
  stock SMALLINT UNSIGNED NOT NULL DEFAULT 0,
  CONSTRAINT chk_precio CHECK (precio > 0),
  CONSTRAINT fk_producto_categoria FOREIGN KEY (id_categoria) REFERENCES categorias(id_categoria)
) ENGINE=InnoDB;

-- Tabla puente N:M pedidos <-> productos
CREATE TABLE detalle_pedido (
  id_pedido INT UNSIGNED NOT NULL,
  id_producto INT UNSIGNED NOT NULL,
  cantidad TINYINT UNSIGNED NOT NULL,
  precio_unitario DECIMAL(10,2) NOT NULL,
  PRIMARY KEY (id_pedido, id_producto),
  CONSTRAINT chk_cantidad CHECK (cantidad BETWEEN 1 AND 20),
  CONSTRAINT fk_det_pedido FOREIGN KEY (id_pedido) REFERENCES pedidos(id_pedido) ON DELETE CASCADE,
  CONSTRAINT fk_det_producto FOREIGN KEY (id_producto) REFERENCES productos(id_producto)
) ENGINE=InnoDB;

-- Reseñas: 1:N fuerte producto -> reseñas (candidata a embebido en MongoDB)
CREATE TABLE resenas (
  id_resena INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  id_producto INT UNSIGNED NOT NULL,
  calificacion TINYINT NOT NULL,
  comentario VARCHAR(255),
  CONSTRAINT chk_calificacion CHECK (calificacion BETWEEN 1 AND 5),
  CONSTRAINT fk_resena_producto FOREIGN KEY (id_producto) REFERENCES productos(id_producto)  -- (ver E7 abajo)
) ENGINE=InnoDB;

-- E7: índice/FK adicional sobre columna inexistente
ALTER TABLE resenas ADD CONSTRAINT fk_resena_producto2 FOREIGN KEY (id_producto) REFERENCES productos(id_prod);
