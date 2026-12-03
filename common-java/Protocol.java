import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.LinkedHashMap;
import java.util.Map;

/** Constantes y utilidades compartidas del protocolo Cliente-Servidor. */
public final class Protocol {

    public static final String VERSION = "1.0";
    public static final int MAX_MESSAGE = 65536;

    public static final String OP_LOGIN = "LOGIN";
    public static final String OP_LOGOUT = "LOGOUT";
    public static final String OP_BALANCE = "BALANCE";
    public static final String OP_DEPOSIT = "DEPOSIT";
    public static final String OP_WITHDRAW = "WITHDRAW";
    public static final String OP_HEALTH = "HEALTH";

    private static final BigDecimal MAX_AMOUNT = new BigDecimal("9999999999999.99");

    private Protocol() {
    }

    public static Map<String, Object> response(Map<String, Object> request) {
        Map<String, Object> response = new LinkedHashMap<>();
        response.put("version", VERSION);
        response.put("request_id", Json.str(request, "request_id", ""));
        response.put("op", Json.str(request, "op", "").toUpperCase());
        return response;
    }

    public static Map<String, Object> ok(Map<String, Object> request, String code, String message) {
        Map<String, Object> response = response(request);
        response.put("status", "OK");
        response.put("code", code);
        response.put("message", message);
        return response;
    }

    public static Map<String, Object> error(Map<String, Object> request, String code, String message) {
        Map<String, Object> response = response(request);
        response.put("status", "ERROR");
        response.put("code", code);
        response.put("message", message);
        return response;
    }

    public static Map<String, Object> errorFor(
            String requestId, String op, String code, String message) {
        Map<String, Object> response = new LinkedHashMap<>();
        response.put("version", VERSION);
        response.put("request_id", requestId == null ? "" : requestId);
        response.put("op", op == null ? "" : op.toUpperCase());
        response.put("status", "ERROR");
        response.put("code", code);
        response.put("message", message);
        return response;
    }

    /**
     * Valida un monto monetario: positivo, con maximo dos decimales y
     * dentro del rango de DECIMAL(15,2). Devuelve null si es invalido.
     */
    public static BigDecimal normalizeAmount(BigDecimal raw) {
        if (raw == null || raw.signum() <= 0) {
            return null;
        }
        BigDecimal value = raw.stripTrailingZeros();
        if (value.scale() > 2) {
            return null;
        }
        if (value.compareTo(MAX_AMOUNT) > 0) {
            return null;
        }
        try {
            return value.setScale(2, RoundingMode.UNNECESSARY);
        } catch (ArithmeticException ex) {
            return null;
        }
    }
}
