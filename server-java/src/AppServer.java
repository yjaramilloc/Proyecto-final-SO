import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketException;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Servidor de aplicaciones Java.
 *
 * Modelo de concurrencia:
 *   - Un hilo aceptador recibe conexiones.
 *   - Un pool fijo de hilos (THREADS) atiende las peticiones.
 *   - El pool JDBC (POOL_SIZE) acota los recursos contra MySQL.
 */
public final class AppServer {

    public static void main(String[] args) {
        try {
            Config config = Config.fromEnv();
            DbPool db = new DbPool(config);
            verifyDatabase(db);

            ServerSocket serverSocket = new ServerSocket();
            serverSocket.setReuseAddress(true);
            serverSocket.bind(
                    new InetSocketAddress(config.listenHost, config.listenPort), 128);

            AtomicInteger threadCounter = new AtomicInteger(1);
            ExecutorService workers = Executors.newFixedThreadPool(
                    Math.max(1, config.threads),
                    runnable -> {
                        Thread thread = new Thread(
                                runnable, "worker-" + threadCounter.getAndIncrement());
                        thread.setDaemon(false);
                        return thread;
                    });

            Runtime.getRuntime().addShutdownHook(new Thread(() -> {
                Log.info("Deteniendo servidor " + config.serverId + "...");
                try {
                    serverSocket.close();
                } catch (Exception ignored) {
                    // Nada que hacer.
                }
                workers.shutdownNow();
                db.close();
                Log.info("Servidor detenido");
            }, "shutdown"));

            Log.info("Servidor " + config.serverId + " (Java) escuchando en "
                    + config.listenHost + ":" + config.listenPort
                    + " | hilos=" + config.threads
                    + " | poolDB=" + config.poolSize
                    + " | retardo=" + config.artificialDelayMs + "ms");

            while (true) {
                try {
                    Socket socket = serverSocket.accept();
                    workers.execute(new ClientHandler(socket, config, db));
                } catch (SocketException socketError) {
                    if (serverSocket.isClosed()) {
                        break;
                    }
                    throw socketError;
                }
            }
        } catch (Exception fatal) {
            Log.error("No se pudo iniciar el servidor Java: " + fatal.getMessage());
            fatal.printStackTrace(System.err);
            System.exit(1);
        }
    }

    private static void verifyDatabase(DbPool db) throws Exception {
        try (Connection connection = db.borrow();
             PreparedStatement statement = connection.prepareStatement("SELECT 1")) {
            statement.execute();
        }
    }
}
