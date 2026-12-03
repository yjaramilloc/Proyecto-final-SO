-- =====================================================================
-- Sistema Bancario Distribuido - Esquema de base de datos
-- Motor: MySQL 8.x / MariaDB 10.6+
-- =====================================================================
-- Este esquema está diseñado para garantizar propiedades ACID en las
-- operaciones de dinero. El motor InnoDB permite bloquear la fila de la
-- cuenta con SELECT ... FOR UPDATE, de modo que dos servidores de
-- aplicación que intenten modificar la misma cuenta se serializan.
-- =====================================================================

CREATE DATABASE IF NOT EXISTS bank_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE bank_db;

-- ---------------------------------------------------------------------
-- Cuentas bancarias
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS accounts (
    account_number  VARCHAR(20)    NOT NULL,
    holder_name     VARCHAR(100)   NOT NULL,
    password_salt   CHAR(32)       NOT NULL,
    password_hash   CHAR(64)       NOT NULL,
    balance         DECIMAL(15,2)  NOT NULL DEFAULT 0.00,
    created_at      TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP
                                   ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (account_number),
    CONSTRAINT chk_accounts_balance CHECK (balance >= 0)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- Sesiones de autenticación
-- ---------------------------------------------------------------------
-- El token se genera en el servidor de aplicación que atiende el LOGIN.
-- Como la tabla vive en la base de datos compartida, cualquier otro
-- servidor de aplicación puede validar el mismo token. Esto permite que
-- el cliente cambie de nodo en cada petición sin volver a autenticarse.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sessions (
    token           CHAR(36)       NOT NULL,
    account_number  VARCHAR(20)    NOT NULL,
    created_at      TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at      DATETIME       NOT NULL,
    PRIMARY KEY (token),
    KEY idx_sessions_account (account_number),
    KEY idx_sessions_expires (expires_at),
    CONSTRAINT fk_sessions_account FOREIGN KEY (account_number)
        REFERENCES accounts (account_number) ON DELETE CASCADE
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- Movimientos monetarios (auditoría e idempotencia)
-- ---------------------------------------------------------------------
-- request_id es UNIQUE. Si el orquestador reintenta una petición porque
-- un nodo no respondió, el segundo servidor detecta el request_id ya
-- registrado y devuelve el resultado anterior en lugar de aplicar dos
-- veces la operación. Es la salvaguarda de idempotencia del sistema.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS movements (
    id              BIGINT         NOT NULL AUTO_INCREMENT,
    request_id      VARCHAR(64)    NOT NULL,
    account_number  VARCHAR(20)    NOT NULL,
    type            ENUM('DEPOSIT','WITHDRAW') NOT NULL,
    amount          DECIMAL(15,2)  NOT NULL,
    balance_before  DECIMAL(15,2)  NOT NULL,
    balance_after   DECIMAL(15,2)  NOT NULL,
    server_id       VARCHAR(40)    NOT NULL,
    created_at      TIMESTAMP(3)   NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_movements_request (request_id),
    KEY idx_movements_account (account_number),
    KEY idx_movements_created (created_at),
    CONSTRAINT fk_movements_account FOREIGN KEY (account_number)
        REFERENCES accounts (account_number)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci;
