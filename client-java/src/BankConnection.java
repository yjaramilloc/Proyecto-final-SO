import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.Map;

/** Envía una petición JSON por TCP y devuelve la respuesta. */
public final class BankConnection {

    private BankConnection() {
    }

    public static Map<String, Object> send(
            String host,
            int port,
            Map<String, Object> request,
            int connectTimeoutMs,
            int readTimeoutMs) throws IOException {

        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress(host, port), connectTimeoutMs);
            socket.setSoTimeout(readTimeoutMs);

            BufferedWriter writer = new BufferedWriter(
                    new OutputStreamWriter(socket.getOutputStream(), StandardCharsets.UTF_8));
            BufferedReader reader = new BufferedReader(
                    new InputStreamReader(socket.getInputStream(), StandardCharsets.UTF_8));

            writer.write(Json.stringify(request));
            writer.write("\n");
            writer.flush();

            String line = reader.readLine();
            if (line == null) {
                throw new IOException("El servidor cerró la conexión sin responder");
            }
            try {
                return Json.parseObject(line);
            } catch (IllegalArgumentException ex) {
                throw new IOException("Respuesta JSON inválida: " + line, ex);
            }
        }
    }
}
