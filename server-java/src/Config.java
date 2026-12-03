/** Configuración del servidor Java, leída de variables de entorno. */
public final class Config {

    public final String listenHost;
    public final int listenPort;
    public final String serverId;
    public final String dbHost;
    public final int dbPort;
    public final String dbName;
    public final String dbUser;
    public final String dbPassword;
    public final String dbUrl;
    public final int threads;
    public final int poolSize;
    public final int sessionMinutes;
    public final int connectTimeoutMs;
    public final int artificialDelayMs;

    private Config(
            String listenHost,
            int listenPort,
            String serverId,
            String dbHost,
            int dbPort,
            String dbName,
            String dbUser,
            String dbPassword,
            String dbUrl,
            int threads,
            int poolSize,
            int sessionMinutes,
            int connectTimeoutMs,
            int artificialDelayMs) {
        this.listenHost = listenHost;
        this.listenPort = listenPort;
        this.serverId = serverId;
        this.dbHost = dbHost;
        this.dbPort = dbPort;
        this.dbName = dbName;
        this.dbUser = dbUser;
        this.dbPassword = dbPassword;
        this.dbUrl = dbUrl;
        this.threads = threads;
        this.poolSize = poolSize;
        this.sessionMinutes = sessionMinutes;
        this.connectTimeoutMs = connectTimeoutMs;
        this.artificialDelayMs = artificialDelayMs;
    }

    public static Config fromEnv() {
        String listenHost = env("LISTEN_HOST", "0.0.0.0");
        int listenPort = envInt("LISTEN_PORT", 9100);
        String serverId = env("SERVER_ID", "app-java-1");

        String dbHost = env("DB_HOST", "127.0.0.1");
        int dbPort = envInt("DB_PORT", 3306);
        String dbName = env("DB_NAME", "bank_db");
        String dbUser = env("DB_USER", "bankapp");
        String dbPassword = env("DB_PASSWORD", "bankapp_pwd");

        String dbUrl = env("DB_URL", null);
        if (dbUrl == null) {
            dbUrl = "jdbc:mysql://" + dbHost + ":" + dbPort + "/" + dbName
                    + "?useSSL=false"
                    + "&allowPublicKeyRetrieval=true"
                    + "&serverTimezone=UTC"
                    + "&useUnicode=true"
                    + "&characterEncoding=utf8"
                    + "&connectTimeout=" + envInt("DB_CONNECT_TIMEOUT_MS", 5000)
                    + "&socketTimeout=15000";
        }

        return new Config(
                listenHost,
                listenPort,
                serverId,
                dbHost,
                dbPort,
                dbName,
                dbUser,
                dbPassword,
                dbUrl,
                envInt("THREADS", 32),
                envInt("POOL_SIZE", 10),
                envInt("SESSION_MINUTES", 60),
                envInt("DB_CONNECT_TIMEOUT_MS", 5000),
                envInt("ARTIFICIAL_DELAY_MS", 0));
    }

    private static String env(String name, String defaultValue) {
        String value = System.getenv(name);
        if (value == null || value.trim().isEmpty()) {
            return defaultValue;
        }
        return value.trim();
    }

    private static int envInt(String name, int defaultValue) {
        String value = System.getenv(name);
        if (value == null || value.trim().isEmpty()) {
            return defaultValue;
        }
        try {
            return Integer.parseInt(value.trim());
        } catch (NumberFormatException ex) {
            return defaultValue;
        }
    }
}
