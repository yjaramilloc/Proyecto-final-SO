-- =====================================================================
-- Usuario de aplicación para el entorno LOCAL.
-- En AWS NO use esta contraseña: genere una propia y limite el host
-- (por ejemplo 'bankapp'@'10.0.1.%').
-- =====================================================================

CREATE USER IF NOT EXISTS 'bankapp'@'%' IDENTIFIED BY 'bankapp_pwd';
GRANT SELECT, INSERT, UPDATE, DELETE ON bank_db.* TO 'bankapp'@'%';
FLUSH PRIVILEGES;
