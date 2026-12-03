import java.io.BufferedReader;
import java.io.Console;
import java.io.IOException;
import java.io.InputStreamReader;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/**
 * Generador de carga en Java.
 *
 * Lanza N peticiones simultáneas contra el orquestador y muestra cómo se
 * reparten entre app-java y app-python. Sirve para la demostración de
 * balanceo de carga y de concurrencia.
 *
 * Uso:
 *   java LoadTest <host> <puerto> <n> [BALANCE|DEPOSIT|WITHDRAW] [monto]
 */
public final class LoadTest {

    private static final int MAX_CONCURRENCY = 300;
    private static final int CONNECT_TIMEOUT_MS = 8000;
    private static final int READ_TIMEOUT_MS = 30000;

    public static void main(String[] args) throws Exception {
        String host = args.length > 0 ? args[0] : env("ORCH_HOST", "127.0.0.1");
        int port = args.length > 1 ? Integer.parseInt(args[1]) : intEnv("ORCH_PORT", 9000);
        int count = args.length > 2 ? Integer.parseInt(args[2]) : 50;
        String operation = args.length > 3
                ? args[3].trim().toUpperCase(Locale.ROOT)
                : "BALANCE";

        if (count < 1 || count > MAX_CONCURRENCY) {
            System.out.println("El número de peticiones debe estar entre 1 y "
                    + MAX_CONCURRENCY);
            return;
        }
        if (!operation.equals("BALANCE")
                && !operation.equals("DEPOSIT")
                && !operation.equals("WITHDRAW")) {
            System.out.println("Operación inválida. Use BALANCE, DEPOSIT o WITHDRAW.");
            return;
        }

        BigDecimal amount = null;
        if (operation.equals("DEPOSIT") || operation.equals("WITHDRAW")) {
            String raw = args.length > 4 ? args[4] : "1.00";
            try {
                amount = Protocol.normalizeAmount(new BigDecimal(raw.replace(',', '.')));
            } catch (NumberFormatException ex) {
                amount = null;
            }
            if (amount == null) {
                System.out.println("Monto inválido. Use un valor positivo con máximo 2 decimales.");
                return;
            }
        }

        BufferedReader input = new BufferedReader(
                new InputStreamReader(System.in, StandardCharsets.UTF_8));
        Console console = System.console();

        System.out.println();
        System.out.println("==============================================================");
        System.out.println("   PRUEBA DE CARGA - SISTEMA BANCARIO DISTRIBUIDO");
        System.out.println("==============================================================");
        System.out.printf(" Orquestador: %s:%d%n", host, port);
        System.out.printf(" Peticiones simultáneas: %d | Operación: %s%n", count, operation);
        if (amount != null) {
            System.out.printf(" Monto por operación: %s%n", amount.toPlainString());
        }
        System.out.println("==============================================================");

        String account = readLine(input, "Cuenta: ");
        if (account == null) {
            return;
        }
        String password = readPassword(console, input, "Contraseña: ");
        if (password == null) {
            return;
        }

        Map<String, Object> loginRequest = new LinkedHashMap<>();
        loginRequest.put("version", "1.0");
        loginRequest.put("request_id", UUID.randomUUID().toString());
        loginRequest.put("op", "LOGIN");
        loginRequest.put("account", account.trim());
        loginRequest.put("password", password);

        Map<String, Object> loginResponse;
        try {
            loginResponse = BankConnection.send(
                    host, port, loginRequest, CONNECT_TIMEOUT_MS, READ_TIMEOUT_MS);
        } catch (IOException ex) {
            System.out.println("No se pudo iniciar sesión: " + ex.getMessage());
            return;
        }
        if (!"OK".equals(Json.str(loginResponse, "status", ""))) {
            System.out.println("Login fallido: " + Json.str(loginResponse, "message", ""));
            return;
        }

        final String token = Json.str(loginResponse, "token", null);
        final String sessionAccount = Json.str(loginResponse, "account", account.trim());
        final String holder = Json.str(loginResponse, "holder_name", "");
        final String op = operation;
        final BigDecimal finalAmount = amount;

        System.out.println();
        System.out.println("Sesión iniciada: " + sessionAccount + " - " + holder);
        System.out.println("Lanzando " + count + " peticiones concurrentes...");

        ExecutorService pool = Executors.newFixedThreadPool(count);
        CountDownLatch ready = new CountDownLatch(count);
        CountDownLatch start = new CountDownLatch(1);
        List<Future<Result>> futures = new ArrayList<>();

        for (int i = 0; i < count; i++) {
            futures.add(pool.submit(() -> {
                ready.countDown();
                start.await();
                return execute(host, port, token, sessionAccount, op, finalAmount);
            }));
        }

        ready.await();
        long begin = System.nanoTime();
        start.countDown();

        List<Result> results = new ArrayList<>();
        for (Future<Result> future : futures) {
            results.add(future.get());
        }
        long elapsedNanos = System.nanoTime() - begin;
        pool.shutdown();

        printSummary(results, elapsedNanos);

        Map<String, Object> balanceRequest = new LinkedHashMap<>();
        balanceRequest.put("version", "1.0");
        balanceRequest.put("request_id", UUID.randomUUID().toString());
        balanceRequest.put("op", "BALANCE");
        balanceRequest.put("token", token);
        balanceRequest.put("account", sessionAccount);
        try {
            Map<String, Object> balanceResponse = BankConnection.send(
                    host, port, balanceRequest, CONNECT_TIMEOUT_MS, READ_TIMEOUT_MS);
            BigDecimal balance = Json.decimal(balanceResponse, "balance");
            if (balance != null) {
                System.out.println("Saldo final de la cuenta " + sessionAccount + ": "
                        + balance.setScale(2, java.math.RoundingMode.HALF_UP).toPlainString());
            }
        } catch (IOException ex) {
            System.out.println("No se pudo consultar el saldo final: " + ex.getMessage());
        }
    }

    private static Result execute(
            String host,
            int port,
            String token,
            String account,
            String operation,
            BigDecimal amount) {
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("version", "1.0");
        request.put("request_id", UUID.randomUUID().toString());
        request.put("op", operation);
        request.put("token", token);
        request.put("account", account);
        if (amount != null) {
            request.put("amount", amount);
        }

        long start = System.nanoTime();
        try {
            Map<String, Object> response = BankConnection.send(
                    host, port, request, CONNECT_TIMEOUT_MS, READ_TIMEOUT_MS);
            double latencyMs = (System.nanoTime() - start) / 1_000_000.0;
            return new Result(
                    Json.str(response, "status", "ERROR"),
                    Json.str(response, "code", ""),
                    Json.str(response, "server_id", Json.str(response, "routed_to", "?")),
                    latencyMs,
                    null);
        } catch (IOException ex) {
            double latencyMs = (System.nanoTime() - start) / 1_000_000.0;
            return new Result("ERROR", "NETWORK_ERROR", "RED", latencyMs, ex.getMessage());
        }
    }

    private static void printSummary(List<Result> results, long elapsedNanos) {
        int ok = 0;
        int errors = 0;
        Map<String, Integer> perServer = new LinkedHashMap<>();
        List<Double> latencies = new ArrayList<>();
        Map<String, Integer> errorCodes = new LinkedHashMap<>();

        for (Result result : results) {
            latencies.add(result.latencyMs);
            if (result.ok()) {
                ok++;
                perServer.merge(result.server, 1, Integer::sum);
            } else {
                errors++;
                if (result.error != null) {
                    errorCodes.merge(result.error, 1, Integer::sum);
                } else {
                    errorCodes.merge(result.code, 1, Integer::sum);
                }
            }
        }
        Collections.sort(latencies);

        double elapsedMs = elapsedNanos / 1_000_000.0;
        double throughput = elapsedMs > 0 ? (results.size() * 1000.0 / elapsedMs) : 0.0;
        double sum = 0;
        for (double latency : latencies) {
            sum += latency;
        }

        System.out.println();
        System.out.println("================= RESULTADOS =================");
        System.out.printf(" Peticiones: %d | OK: %d | Errores: %d%n",
                results.size(), ok, errors);
        System.out.printf(" Tiempo total: %.1f ms | Throughput: %.1f req/s%n",
                elapsedMs, throughput);
        System.out.printf(" Latencia: min %.2f | avg %.2f | p50 %.2f | p95 %.2f | max %.2f ms%n",
                latencies.get(0),
                sum / latencies.size(),
                percentile(latencies, 50),
                percentile(latencies, 95),
                latencies.get(latencies.size() - 1));

        System.out.println();
        System.out.println(" Distribución por servidor de aplicación:");
        if (perServer.isEmpty()) {
            System.out.println("   (sin respuestas exitosas)");
        } else {
            for (Map.Entry<String, Integer> entry : perServer.entrySet()) {
                double percent = entry.getValue() * 100.0 / ok;
                System.out.printf("   %-16s %4d  (%.1f%%)%n",
                        entry.getKey(), entry.getValue(), percent);
            }
        }

        if (!errorCodes.isEmpty()) {
            System.out.println();
            System.out.println(" Errores por código:");
            for (Map.Entry<String, Integer> entry : errorCodes.entrySet()) {
                System.out.printf("   %-20s %4d%n", entry.getKey(), entry.getValue());
            }
        }
        System.out.println("==============================================");
    }

    private static double percentile(List<Double> sorted, double percentile) {
        if (sorted.isEmpty()) {
            return 0;
        }
        int index = (int) Math.ceil(percentile / 100.0 * sorted.size()) - 1;
        index = Math.max(0, Math.min(sorted.size() - 1, index));
        return sorted.get(index);
    }

    private static String readLine(BufferedReader input, String prompt) {
        System.out.print(prompt);
        System.out.flush();
        try {
            return input.readLine();
        } catch (IOException ex) {
            return null;
        }
    }

    private static String readPassword(
            Console console, BufferedReader input, String prompt) {
        String preset = System.getenv("BANK_PASSWORD");
        if (preset != null && !preset.isEmpty()) {
            return preset;
        }
        if (console != null) {
            char[] password = console.readPassword(prompt);
            return password == null ? null : new String(password);
        }
        return readLine(input, prompt);
    }

    private static String env(String name, String defaultValue) {
        String value = System.getenv(name);
        return value == null || value.trim().isEmpty() ? defaultValue : value.trim();
    }

    private static int intEnv(String name, int defaultValue) {
        try {
            return Integer.parseInt(env(name, String.valueOf(defaultValue)));
        } catch (NumberFormatException ex) {
            return defaultValue;
        }
    }

    private static final class Result {
        private final String status;
        private final String code;
        private final String server;
        private final double latencyMs;
        private final String error;

        private Result(
                String status, String code, String server, double latencyMs, String error) {
            this.status = status;
            this.code = code;
            this.server = server;
            this.latencyMs = latencyMs;
            this.error = error;
        }

        private boolean ok() {
            return "OK".equals(status);
        }
    }
}
