import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.SQLIntegrityConstraintViolationException;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;

/**
 * Lógica de negocio del servidor Java.
 *
 * Puntos clave de concurrencia:
 *   - Cada operación monetaria se ejecuta dentro de una transacción.
 *   - SELECT ... FOR UPDATE bloquea la fila de la cuenta hasta el COMMIT.
 *   - movements.request_id es UNIQUE, lo que da idempotencia ante reintentos.
 *   - Los deadlocks/lock timeouts se reintentan hasta 3 veces.
 */
public final class Processor {

    private Processor() {
    }

    public static Map<String, Object> handle(
            Map<String, Object> request, Config config, DbPool db) throws SQLException {
        String op = Json.str(request, "op", "").trim().toUpperCase(Locale.ROOT);
        switch (op) {
            case Protocol.OP_HEALTH:
                return health(request, config, db);
            case Protocol.OP_LOGIN:
                return login(request, config, db);
            case Protocol.OP_LOGOUT:
                return logout(request, db);
            case Protocol.OP_BALANCE:
                return balance(request, db);
            case Protocol.OP_DEPOSIT:
                return movement(request, config, db, true);
            case Protocol.OP_WITHDRAW:
                return movement(request, config, db, false);
            default:
                return Protocol.error(
                        request, "INVALID_REQUEST", "Operación desconocida: " + op);
        }
    }

    // ------------------------------------------------------------------
    // Operaciones
    // ------------------------------------------------------------------

    private static Map<String, Object> health(
            Map<String, Object> request, Config config, DbPool db) {
        Connection connection;
        try {
            connection = db.borrow();
        } catch (SQLException ex) {
            Map<String, Object> response =
                    Protocol.error(request, "DB_UNAVAILABLE", "Base de datos no disponible");
            response.put("db", "ERROR");
            response.put("server_id", config.serverId);
            response.put("engine", "java");
            return response;
        }
        try (PreparedStatement statement = connection.prepareStatement("SELECT 1");
             ResultSet resultSet = statement.executeQuery()) {
            resultSet.next();
            Map<String, Object> response =
                    Protocol.ok(request, "HEALTH_OK", "Servidor Java disponible");
            response.put("db", "OK");
            response.put("server_id", config.serverId);
            response.put("engine", "java");
            return response;
        } catch (SQLException ex) {
            Map<String, Object> response =
                    Protocol.error(request, "DB_UNAVAILABLE", "Base de datos no disponible");
            response.put("db", "ERROR");
            response.put("server_id", config.serverId);
            response.put("engine", "java");
            return response;
        } finally {
            db.release(connection);
        }
    }

    private static Map<String, Object> login(
            Map<String, Object> request, Config config, DbPool db) throws SQLException {
        String account = trimToNull(Json.str(request, "account", null));
        String password = Json.str(request, "password", null);
        if (account == null || password == null || password.isEmpty()) {
            return Protocol.error(
                    request, "INVALID_REQUEST", "Cuenta y contraseña son obligatorias");
        }

        Connection connection = db.borrow();
        try {
            String salt = null;
            String storedHash = null;
            BigDecimal balance = null;
            String holder = null;

            try (PreparedStatement statement = connection.prepareStatement(
                    "SELECT holder_name, password_salt, password_hash, balance "
                    + "FROM accounts WHERE account_number = ?")) {
                statement.setString(1, account);
                try (ResultSet resultSet = statement.executeQuery()) {
                    if (resultSet.next()) {
                        holder = resultSet.getString("holder_name");
                        salt = resultSet.getString("password_salt");
                        storedHash = resultSet.getString("password_hash");
                        balance = resultSet.getBigDecimal("balance");
                    }
                }
            }

            if (salt == null || storedHash == null
                    || !secureEquals(sha256Hex(salt + password), storedHash)) {
                return Protocol.error(
                        request, "AUTH_FAILED", "Cuenta o contraseña incorrectos");
            }

            String token = UUID.randomUUID().toString();
            try (PreparedStatement cleanup = connection.prepareStatement(
                    "DELETE FROM sessions WHERE account_number = ? AND expires_at <= NOW()")) {
                cleanup.setString(1, account);
                cleanup.executeUpdate();
            }
            try (PreparedStatement insert = connection.prepareStatement(
                    "INSERT INTO sessions (token, account_number, expires_at) "
                    + "VALUES (?, ?, DATE_ADD(NOW(), INTERVAL ? MINUTE))")) {
                insert.setString(1, token);
                insert.setString(2, account);
                insert.setInt(3, config.sessionMinutes);
                insert.executeUpdate();
            }

            Map<String, Object> response =
                    Protocol.ok(request, "LOGIN_OK", "Sesión iniciada correctamente");
            response.put("account", account);
            response.put("holder_name", holder);
            response.put("balance", balance);
            response.put("token", token);
            response.put("session_expires_in", config.sessionMinutes * 60);
            return response;
        } finally {
            db.release(connection);
        }
    }

    private static Map<String, Object> logout(
            Map<String, Object> request, DbPool db) throws SQLException {
        String token = trimToNull(Json.str(request, "token", null));
        if (token != null) {
            Connection connection = db.borrow();
            try (PreparedStatement statement = connection.prepareStatement(
                    "DELETE FROM sessions WHERE token = ?")) {
                statement.setString(1, token);
                statement.executeUpdate();
            } finally {
                db.release(connection);
            }
        }
        return Protocol.ok(request, "LOGOUT_OK", "Sesión cerrada");
    }

    private static Map<String, Object> balance(
            Map<String, Object> request, DbPool db) throws SQLException {
        String token = trimToNull(Json.str(request, "token", null));
        String requestedAccount = trimToNull(Json.str(request, "account", null));

        Connection connection = db.borrow();
        try {
            String sessionAccount = sessionAccount(connection, token);
            if (sessionAccount == null) {
                return Protocol.error(
                        request, "AUTH_REQUIRED",
                        "Sesión inválida o expirada. Inicie sesión de nuevo.");
            }
            if (requestedAccount != null && !requestedAccount.equals(sessionAccount)) {
                return Protocol.error(
                        request, "AUTH_MISMATCH", "La cuenta no corresponde a la sesión");
            }
            try (PreparedStatement statement = connection.prepareStatement(
                    "SELECT holder_name, balance FROM accounts WHERE account_number = ?")) {
                statement.setString(1, sessionAccount);
                try (ResultSet resultSet = statement.executeQuery()) {
                    if (!resultSet.next()) {
                        return Protocol.error(
                                request, "ACCOUNT_NOT_FOUND", "La cuenta no existe");
                    }
                    Map<String, Object> response =
                            Protocol.ok(request, "BALANCE_OK", "Saldo consultado");
                    response.put("account", sessionAccount);
                    response.put("holder_name", resultSet.getString("holder_name"));
                    response.put("balance", resultSet.getBigDecimal("balance"));
                    return response;
                }
            }
        } finally {
            db.release(connection);
        }
    }

    private static Map<String, Object> movement(
            Map<String, Object> request, Config config, DbPool db, boolean deposit)
            throws SQLException {
        String requestId = trimToNull(Json.str(request, "request_id", null));
        if (requestId == null || requestId.length() > 64) {
            return Protocol.error(
                    request, "INVALID_REQUEST",
                    "request_id obligatorio (máximo 64 caracteres)");
        }
        BigDecimal amount = Protocol.normalizeAmount(Json.decimal(request, "amount"));
        if (amount == null) {
            return Protocol.error(
                    request, "INVALID_AMOUNT",
                    "El monto debe ser positivo y tener máximo 2 decimales");
        }
        String token = trimToNull(Json.str(request, "token", null));
        String requestedAccount = trimToNull(Json.str(request, "account", null));
        String expectedType = deposit ? "DEPOSIT" : "WITHDRAW";

        Connection connection = db.borrow();
        try {
            String sessionAccount = sessionAccount(connection, token);
            if (sessionAccount == null) {
                return Protocol.error(
                        request, "AUTH_REQUIRED",
                        "Sesión inválida o expirada. Inicie sesión de nuevo.");
            }
            if (requestedAccount != null && !requestedAccount.equals(sessionAccount)) {
                return Protocol.error(
                        request, "AUTH_MISMATCH", "La cuenta no corresponde a la sesión");
            }
            String account = sessionAccount;

            SQLException lastError = null;
            for (int attempt = 1; attempt <= 3; attempt++) {
                try {
                    connection.setAutoCommit(false);

                    // Idempotencia: si el orquestador reintentó esta petición,
                    // ya existe un movimiento con el mismo request_id.
                    Map<String, Object> duplicate = readMovement(
                            connection, request, requestId, account, amount, expectedType);
                    if (duplicate != null) {
                        connection.commit();
                        return duplicate;
                    }

                    BigDecimal before;
                    try (PreparedStatement lock = connection.prepareStatement(
                            "SELECT balance FROM accounts WHERE account_number = ? FOR UPDATE")) {
                        lock.setString(1, account);
                        try (ResultSet resultSet = lock.executeQuery()) {
                            if (!resultSet.next()) {
                                connection.rollback();
                                return Protocol.error(
                                        request, "ACCOUNT_NOT_FOUND", "La cuenta no existe");
                            }
                            before = resultSet.getBigDecimal("balance");
                        }
                    }

                    BigDecimal after = deposit
                            ? before.add(amount)
                            : before.subtract(amount);

                    if (after.signum() < 0) {
                        connection.rollback();
                        Map<String, Object> response = Protocol.error(
                                request, "INSUFFICIENT_FUNDS", "Fondos insuficientes");
                        response.put("account", account);
                        response.put("balance", before);
                        return response;
                    }

                    try (PreparedStatement update = connection.prepareStatement(
                            "UPDATE accounts SET balance = ? WHERE account_number = ?")) {
                        update.setBigDecimal(1, after);
                        update.setString(2, account);
                        update.executeUpdate();
                    }

                    try (PreparedStatement insert = connection.prepareStatement(
                            "INSERT INTO movements "
                            + "(request_id, account_number, type, amount, "
                            + " balance_before, balance_after, server_id) "
                            + "VALUES (?, ?, ?, ?, ?, ?, ?)")) {
                        insert.setString(1, requestId);
                        insert.setString(2, account);
                        insert.setString(3, expectedType);
                        insert.setBigDecimal(4, amount);
                        insert.setBigDecimal(5, before);
                        insert.setBigDecimal(6, after);
                        insert.setString(7, config.serverId);
                        insert.executeUpdate();
                    }

                    connection.commit();

                    Map<String, Object> response = Protocol.ok(
                            request,
                            deposit ? "DEPOSIT_OK" : "WITHDRAW_OK",
                            deposit ? "Consignación exitosa" : "Retiro exitoso");
                    response.put("account", account);
                    response.put("amount", amount);
                    response.put("balance", after);
                    return response;

                } catch (SQLIntegrityConstraintViolationException duplicateKey) {
                    safeRollback(connection);
                    // Otro nodo ganó la carrera con el mismo request_id.
                    Map<String, Object> duplicate = readMovement(
                            connection, request, requestId, account, amount, expectedType);
                    if (duplicate != null) {
                        safeCommit(connection);
                        return duplicate;
                    }
                    lastError = duplicateKey;
                    break;
                } catch (SQLException ex) {
                    safeRollback(connection);
                    if (isRetryable(ex) && attempt < 3) {
                        lastError = ex;
                        sleepBackoff(attempt);
                        continue;
                    }
                    throw ex;
                } finally {
                    try {
                        connection.setAutoCommit(true);
                    } catch (SQLException ignored) {
                        // El pool repondrá la conexión si quedó inutilizable.
                    }
                }
            }
            if (lastError != null) {
                throw lastError;
            }
            throw new SQLException("No se pudo completar la operación");
        } finally {
            db.release(connection);
        }
    }

    // ------------------------------------------------------------------
    // Auxiliares
    // ------------------------------------------------------------------

    private static String sessionAccount(Connection connection, String token)
            throws SQLException {
        if (token == null) {
            return null;
        }
        try (PreparedStatement statement = connection.prepareStatement(
                "SELECT account_number FROM sessions "
                + "WHERE token = ? AND expires_at > NOW()")) {
            statement.setString(1, token);
            try (ResultSet resultSet = statement.executeQuery()) {
                return resultSet.next() ? resultSet.getString("account_number") : null;
            }
        }
    }

    private static Map<String, Object> readMovement(
            Connection connection,
            Map<String, Object> request,
            String requestId,
            String account,
            BigDecimal amount,
            String expectedType) throws SQLException {
        try (PreparedStatement statement = connection.prepareStatement(
                "SELECT account_number, type, amount, balance_after "
                + "FROM movements WHERE request_id = ?")) {
            statement.setString(1, requestId);
            try (ResultSet resultSet = statement.executeQuery()) {
                if (!resultSet.next()) {
                    return null;
                }
                String storedAccount = resultSet.getString("account_number");
                String storedType = resultSet.getString("type");
                BigDecimal storedAmount = resultSet.getBigDecimal("amount");
                BigDecimal storedAfter = resultSet.getBigDecimal("balance_after");

                if (!account.equals(storedAccount)
                        || !expectedType.equals(storedType)
                        || amount.compareTo(storedAmount) != 0) {
                    return Protocol.error(
                            request, "REQUEST_ID_CONFLICT",
                            "request_id reutilizado con datos distintos");
                }

                Map<String, Object> response = Protocol.ok(
                        request,
                        expectedType.equals("DEPOSIT") ? "DEPOSIT_OK" : "WITHDRAW_OK",
                        "Operación ya registrada previamente (idempotencia)");
                response.put("account", storedAccount);
                response.put("amount", storedAmount);
                response.put("balance", storedAfter);
                response.put("duplicate", true);
                return response;
            }
        }
    }

    private static boolean isRetryable(SQLException ex) {
        int code = ex.getErrorCode();
        String state = ex.getSQLState();
        return code == 1213 || code == 1205 || "40001".equals(state);
    }

    private static void sleepBackoff(int attempt) {
        try {
            Thread.sleep(30L * attempt);
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
        }
    }

    private static void safeRollback(Connection connection) {
        try {
            connection.rollback();
        } catch (SQLException ignored) {
            // Nada que hacer.
        }
    }

    private static void safeCommit(Connection connection) {
        try {
            connection.commit();
        } catch (SQLException ignored) {
            // Nada que hacer.
        }
    }

    private static boolean secureEquals(String a, String b) {
        if (a == null || b == null) {
            return false;
        }
        byte[] left = a.getBytes(StandardCharsets.US_ASCII);
        byte[] right = b.trim().toLowerCase(Locale.ROOT).getBytes(StandardCharsets.US_ASCII);
        return MessageDigest.isEqual(left, right);
    }

    private static String sha256Hex(String text) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(text.getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder(hash.length * 2);
            for (byte value : hash) {
                sb.append(Character.forDigit((value >> 4) & 0x0F, 16));
                sb.append(Character.forDigit(value & 0x0F, 16));
            }
            return sb.toString();
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 no disponible", ex);
        }
    }

    private static String trimToNull(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }
}
