import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

/**
 * Pool de conexiones JDBC acotado.
 *
 * Evita abrir/cerrar una conexión TCP+autenticación MySQL por cada
 * petición. El tamaño máximo está limitado por configuración, lo que
 * también protege al motor de base de datos.
 */
public final class DbPool implements AutoCloseable {

    private final Config config;
    private final int size;
    private final BlockingQueue<Connection> available;
    private volatile boolean closed;

    public DbPool(Config config) throws SQLException {
        this.config = config;
        this.size = Math.max(1, config.poolSize);
        this.available = new LinkedBlockingQueue<>(size);
        try {
            for (int i = 0; i < size; i++) {
                available.offer(create());
            }
            Log.info("Pool de base de datos listo (" + size + " conexiones)");
        } catch (SQLException ex) {
            close();
            throw ex;
        }
    }

    private Connection create() throws SQLException {
        DriverManager.setLoginTimeout(Math.max(1, config.connectTimeoutMs / 1000));
        return DriverManager.getConnection(config.dbUrl, config.dbUser, config.dbPassword);
    }

    public Connection borrow() throws SQLException {
        if (closed) {
            throw new SQLException("El pool está cerrado");
        }
        Connection connection;
        try {
            connection = available.poll(config.connectTimeoutMs, TimeUnit.MILLISECONDS);
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new SQLException("Interrumpido mientras se esperaba una conexión");
        }
        if (connection == null) {
            throw new SQLException("Pool de conexiones agotado");
        }
        try {
            if (!connection.isValid(2)) {
                connection.close();
                connection = create();
            }
        } catch (SQLException ex) {
            try {
                connection.close();
            } catch (SQLException ignored) {
                // Nada que hacer.
            }
            connection = create();
        }
        return connection;
    }

    public void release(Connection connection) {
        if (connection == null) {
            return;
        }
        try {
            if (!connection.getAutoCommit()) {
                connection.rollback();
                connection.setAutoCommit(true);
            }
            if (!connection.isValid(1)) {
                connection.close();
                connection = create();
            }
            if (!available.offer(connection)) {
                connection.close();
            }
        } catch (SQLException ex) {
            try {
                connection.close();
            } catch (SQLException ignored) {
                // Nada que hacer.
            }
            try {
                Connection replacement = create();
                if (!available.offer(replacement)) {
                    replacement.close();
                }
            } catch (SQLException fatal) {
                Log.error("No se pudo reponer una conexión del pool: " + fatal.getMessage());
            }
        }
    }

    @Override
    public void close() {
        closed = true;
        Connection connection;
        while ((connection = available.poll()) != null) {
            try {
                connection.close();
            } catch (SQLException ignored) {
                // Nada que hacer.
            }
        }
    }
}
