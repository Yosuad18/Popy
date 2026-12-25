-- Aprovisionamiento manual opcional de MySQL para Popy.
-- La aplicación también crea la BD y las tablas automáticamente al arrancar
-- si MYSQL_USER tiene permisos de CREATE.

CREATE DATABASE IF NOT EXISTS popy_auth
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

-- Usuario de la aplicación con privilegios mínimos (cambia la contraseña)
CREATE USER IF NOT EXISTS 'popy_app'@'localhost' IDENTIFIED BY 'change_me';
-- CREATE permite el auto-aprovisionamiento de tablas dentro de esta única BD
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE ON popy_auth.* TO 'popy_app'@'localhost';
FLUSH PRIVILEGES;
