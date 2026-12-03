-- =====================================================================
-- Reinicia el estado de demostración sin borrar cuentas ni contraseñas.
-- Útil antes de una prueba de concurrencia o de la sustentación.
-- =====================================================================

USE bank_db;

DELETE FROM sessions;
DELETE FROM movements;

UPDATE accounts
SET balance = CASE account_number
                  WHEN '1001' THEN 1000.00
                  WHEN '1002' THEN  500.00
                  WHEN '1003' THEN 2500.00
                  WHEN '1004' THEN    0.00
                  ELSE balance
              END
WHERE account_number IN ('1001', '1002', '1003', '1004');

SELECT account_number, holder_name, balance
FROM accounts
ORDER BY account_number;
