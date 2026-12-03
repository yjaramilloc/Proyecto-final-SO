import java.io.BufferedReader;
import java.io.Console;
import java.io.IOException;
import java.io.InputStreamReader;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.text.NumberFormat;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;

/** Cliente bancario de consola. Solo conoce la IP/puerto del orquestador. */
public final class BankClient {

    private static final Locale LOCALE = new Locale("es", "CO");
    private static final int CONNECT_TIMEOUT_MS =
            intEnv("ORCH_CONNECT_TIMEOUT_MS", 8000);
    private static final int READ_TIMEOUT_MS =
            intEnv("ORCH_READ_TIMEOUT_MS", 20000);

    private final String host;
    private final int port;
    private final BufferedReader input;
    private final Console console;

    private String token;
    private String account;
    private String holder;

    private BankClient(String host, int port) {
        this.host = host;
        this.port = port;
        this.input = new BufferedReader(
                new InputStreamReader(System.in, StandardCharsets.UTF_8));
        this.console = System.console();
    }

    public static void main(String[] args) {
        String host = args.length > 0 ? args[0] : env("ORCH_HOST", "127.0.0.1");
        int port = args.length > 1 ? Integer.parseInt(args[1]) : intEnv("ORCH_PORT", 9000);

        BankClient client = new BankClient(host, port);
        client.run();
    }

    private void run() {
        System.out.println();
        System.out.println("==============================================================");
        System.out.println("        SISTEMA BANCARIO DISTRIBUIDO - CLIENTE JAVA");
        System.out.println("==============================================================");
        System.out.println(" Orquestador: " + host + ":" + port);
        System.out.println(" El cliente nunca conoce los servidores ni la base de datos.");
        System.out.println("==============================================================");

        while (true) {
            printMenu();
            String option = readLine("Opción: ");
            if (option == null) {
                return;
            }
            switch (option.trim()) {
                case "1":
                    login();
                    break;
                case "2":
                    balance();
                    break;
                case "3":
                    movement(true);
                    break;
                case "4":
                    movement(false);
                    break;
                case "5":
                    logout();
                    break;
                case "6":
                    System.out.println("Hasta pronto.");
                    return;
                default:
                    System.out.println("Opción inválida. Intente de nuevo.");
            }
        }
    }

    private void printMenu() {
        System.out.println();
        if (token == null) {
            System.out.println(" Sesión: (sin iniciar)");
        } else {
            System.out.println(" Sesión: " + account + " - " + holder);
        }
        System.out.println("--------------------------------------------------------------");
        System.out.println(" 1) Iniciar sesión");
        System.out.println(" 2) Consultar saldo");
        System.out.println(" 3) Consignar");
        System.out.println(" 4) Retirar");
        System.out.println(" 5) Cerrar sesión");
        System.out.println(" 6) Salir");
        System.out.println("--------------------------------------------------------------");
    }

    private void login() {
        System.out.println();
        String accountInput = readLine("Cuenta: ");
        if (accountInput == null) {
            return;
        }
        String password = readPassword("Contraseña: ");
        if (password == null) {
            return;
        }

        Map<String, Object> request = baseRequest("LOGIN");
        request.put("account", accountInput.trim());
        request.put("password", password);

        Map<String, Object> response = send(request);
        if (response == null) {
            return;
        }
        printResponse(response);
        if ("OK".equals(Json.str(response, "status", ""))) {
            token = Json.str(response, "token", null);
            account = Json.str(response, "account", accountInput.trim());
            holder = Json.str(response, "holder_name", "");
        }
    }

    private void balance() {
        if (!requireLogin()) {
            return;
        }
        Map<String, Object> request = baseRequest("BALANCE");
        request.put("account", account);
        Map<String, Object> response = send(request);
        if (response != null) {
            printResponse(response);
        }
    }

    private void movement(boolean deposit) {
        if (!requireLogin()) {
            return;
        }
        String raw = readLine("Monto a " + (deposit ? "consignar" : "retirar") + ": ");
        if (raw == null) {
            return;
        }
        BigDecimal amount = parseAmount(raw);
        if (amount == null) {
            System.out.println("Monto inválido. Use un valor positivo con máximo 2 decimales.");
            return;
        }

        Map<String, Object> request = baseRequest(deposit ? "DEPOSIT" : "WITHDRAW");
        request.put("account", account);
        request.put("amount", amount);
        Map<String, Object> response = send(request);
        if (response != null) {
            printResponse(response);
        }
    }

    private void logout() {
        if (token == null) {
            System.out.println("No hay una sesión activa.");
            return;
        }
        Map<String, Object> request = baseRequest("LOGOUT");
        Map<String, Object> response = send(request);
        if (response != null) {
            printResponse(response);
        }
        token = null;
        account = null;
        holder = null;
    }

    private Map<String, Object> baseRequest(String operation) {
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("version", "1.0");
        request.put("request_id", UUID.randomUUID().toString());
        request.put("op", operation);
        if (token != null) {
            request.put("token", token);
        }
        if (account != null) {
            request.put("account", account);
        }
        return request;
    }

    private Map<String, Object> send(Map<String, Object> request) {
        try {
            return BankConnection.send(
                    host, port, request, CONNECT_TIMEOUT_MS, READ_TIMEOUT_MS);
        } catch (IOException ex) {
            System.out.println();
            System.out.println("ERROR DE RED: " + ex.getMessage());
            System.out.println("Verifique que el orquestador esté en "
                    + host + ":" + port);
            return null;
        }
    }

    private void printResponse(Map<String, Object> response) {
        String status = Json.str(response, "status", "ERROR");
        String code = Json.str(response, "code", "");
        String message = Json.str(response, "message", "");
        BigDecimal balance = Json.decimal(response, "balance");
        String server = Json.str(response, "server_id", "");
        String routedTo = Json.str(response, "routed_to", "");
        double total = Json.lng(response, "total_ms", 0);

        System.out.println();
        if ("OK".equals(status)) {
            System.out.println("[OK] " + message);
        } else {
            System.out.println("[ERROR] " + message + " (" + code + ")");
        }
        if (balance != null) {
            System.out.println("Saldo: " + formatMoney(balance));
        }
        String atendido = !server.isEmpty() ? server : routedTo;
        if (!atendido.isEmpty()) {
            System.out.println("Atendido por: " + atendido
                    + (total > 0 ? String.format(Locale.ROOT, " | %.1f ms", total) : ""));
        }
        if (Json.bool(response, "duplicate", false)) {
            System.out.println("Nota: la operación ya había sido registrada (idempotencia).");
        }
    }

    private boolean requireLogin() {
        if (token == null) {
            System.out.println();
            System.out.println("Debe iniciar sesión primero (opción 1).");
            return false;
        }
        return true;
    }

    private BigDecimal parseAmount(String raw) {
        if (raw == null) {
            return null;
        }
        String cleaned = raw.trim().replace("$", "").replace(" ", "").replace(',', '.');
        try {
            return Protocol.normalizeAmount(new BigDecimal(cleaned));
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    private String readLine(String prompt) {
        System.out.print(prompt);
        System.out.flush();
        try {
            return input.readLine();
        } catch (IOException ex) {
            return null;
        }
    }

    private String readPassword(String prompt) {
        String preset = System.getenv("BANK_PASSWORD");
        if (preset != null && !preset.isEmpty()) {
            return preset;
        }
        if (console != null) {
            char[] password = console.readPassword(prompt);
            return password == null ? null : new String(password);
        }
        return readLine(prompt);
    }

    private static String formatMoney(BigDecimal value) {
        NumberFormat format = NumberFormat.getNumberInstance(LOCALE);
        format.setMinimumFractionDigits(2);
        format.setMaximumFractionDigits(2);
        return "$" + format.format(value);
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
}
