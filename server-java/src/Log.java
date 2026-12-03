import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;

/** Log simple y sincronizado para no mezclar líneas entre hilos. */
public final class Log {

    private static final DateTimeFormatter FORMAT =
            DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss.SSS");

    private Log() {
    }

    public static void info(String message) {
        write("INFO", message);
    }

    public static void warn(String message) {
        write("WARN", message);
    }

    public static void error(String message) {
        write("ERROR", message);
    }

    private static void write(String level, String message) {
        String line = String.format(
                "%s [%s] [%s] %s",
                LocalDateTime.now().format(FORMAT),
                Thread.currentThread().getName(),
                level,
                message);
        synchronized (System.out) {
            System.out.println(line);
            System.out.flush();
        }
    }
}
