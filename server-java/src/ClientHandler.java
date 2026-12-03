import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.sql.SQLException;
import java.util.Locale;
import java.util.Map;

/** Atiende una conexión TCP individual. Soporta varias líneas JSON por conexión. */
public final class ClientHandler implements Runnable {

    private final Socket socket;
    private final Config config;
    private final DbPool db;

    public ClientHandler(Socket socket, Config config, DbPool db) {
        this.socket = socket;
        this.config = config;
        this.db = db;
    }

    @Override
    public void run() {
        String remote = String.valueOf(socket.getRemoteSocketAddress());
        try (Socket client = socket) {
            client.setSoTimeout(30000);
            BufferedReader reader = new BufferedReader(
                    new InputStreamReader(client.getInputStream(), StandardCharsets.UTF_8));
            BufferedWriter writer = new BufferedWriter(
                    new OutputStreamWriter(client.getOutputStream(), StandardCharsets.UTF_8));

            String line;
            while ((line = reader.readLine()) != null) {
                if (line.length() > Protocol.MAX_MESSAGE) {
                    Map<String, Object> tooLarge = Protocol.errorFor(
                            "", "", "INVALID_REQUEST", "Mensaje demasiado grande");
                    tooLarge.put("server_id", config.serverId);
                    write(writer, tooLarge);
                    break;
                }
                if (line.trim().isEmpty()) {
                    continue;
                }

                long start = System.nanoTime();
                String requestId = "";
                String op = "";
                Map<String, Object> response;

                try {
                    Map<String, Object> request = Json.parseObject(line);
                    requestId = Json.str(request, "request_id", "");
                    op = Json.str(request, "op", "");

                    if (config.artificialDelayMs > 0
                            && !Protocol.OP_HEALTH.equalsIgnoreCase(op)) {
                        Thread.sleep(config.artificialDelayMs);
                    }

                    response = Processor.handle(request, config, db);
                } catch (IllegalArgumentException badJson) {
                    response = Protocol.errorFor(
                            requestId, op, "INVALID_REQUEST",
                            "JSON inválido: " + badJson.getMessage());
                } catch (SQLException sqlError) {
                    String sqlState = sqlError.getSQLState();
                    String code = sqlState != null && sqlState.startsWith("08")
                            ? "DB_UNAVAILABLE"
                            : "INTERNAL_ERROR";
                    Log.error("Error de base de datos rid=" + shortId(requestId)
                            + " op=" + op + ": " + sqlError.getMessage());
                    response = Protocol.errorFor(
                            requestId, op, code,
                            "No se pudo completar la operación en la base de datos");
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                    response = Protocol.errorFor(
                            requestId, op, "INTERNAL_ERROR", "Petición interrumpida");
                } catch (RuntimeException unexpected) {
                    Log.error("Error inesperado rid=" + shortId(requestId)
                            + " op=" + op + ": " + unexpected);
                    response = Protocol.errorFor(
                            requestId, op, "INTERNAL_ERROR", "Error interno del servidor");
                }

                if (!response.containsKey("server_id")) {
                    response.put("server_id", config.serverId);
                }

                double elapsedMs = (System.nanoTime() - start) / 1_000_000.0;
                response.put("processing_ms", round3(elapsedMs));

                Log.info("rid=" + shortId(requestId)
                        + " op=" + op
                        + " status=" + Json.str(response, "status", "")
                        + " code=" + Json.str(response, "code", "")
                        + " " + String.format(Locale.ROOT, "%.3f", elapsedMs) + "ms");

                write(writer, response);
            }
        } catch (SocketTimeoutException timeout) {
            Log.warn("Timeout de socket con " + remote);
        } catch (IOException ioError) {
            Log.warn("Conexión cerrada con " + remote + ": " + ioError.getMessage());
        }
    }

    private static void write(BufferedWriter writer, Map<String, Object> response)
            throws IOException {
        writer.write(Json.stringify(response));
        writer.write("\n");
        writer.flush();
    }

    private static String shortId(String value) {
        if (value == null || value.isEmpty()) {
            return "-";
        }
        return value.length() <= 8 ? value : value.substring(0, 8);
    }

    private static double round3(double value) {
        return Math.round(value * 1000.0) / 1000.0;
    }
}
