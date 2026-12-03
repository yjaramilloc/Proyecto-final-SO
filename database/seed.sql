-- =====================================================================
-- Datos de demostración
-- Contraseñas:
--   1001 / 1234     1002 / 1234     1003 / 1234     1004 / 5678
-- =====================================================================

USE bank_db;

INSERT INTO accounts
    (account_number, holder_name, password_salt, password_hash, balance)
VALUES
    ('1001', 'Ana Torres',      '9f2c7a1b4e8d6035a1c2e9f7b3d84610', '', 1000.00),
    ('1002', 'Luis Gomez',      '1b7e4c9d2a6f8035c4d1e7a9b2f65031', '',  500.00),
    ('1003', 'Maria Rodriguez', '5d8a2f6c1e9b7043a7c2f8d1b6e94052', '', 2500.00),
    ('1004', 'Carlos Perez',    '3c6f9b2e7a1d8054b9e4c2f7a1d36073', '',    0.00)
ON DUPLICATE KEY UPDATE
    holder_name   = VALUES(holder_name),
    password_salt = VALUES(password_salt),
    password_hash = VALUES(password_hash);

-- Se calcula el hash SHA-256(salt + contraseña) en el propio motor para
-- que coincida exactamente con el que calculan los servidores Java/Python.
UPDATE accounts
SET password_hash = SHA2(
        CONCAT(
            password_salt,
            CASE account_number
                WHEN '1004' THEN '5678'
                ELSE '1234'
            END
        ),
        256
    )
WHERE account_number IN ('1001', '1002', '1003', '1004');

SELECT account_number, holder_name, balance, password_hash
FROM accounts
ORDER BY account_number;
