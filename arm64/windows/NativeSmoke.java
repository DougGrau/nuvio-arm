import java.nio.file.Path;

/** Runs on the bundled JVM, so every loaded DLL must work in an ARM64 process. */
public final class NativeSmoke {
    public static void main(String[] args) {
        String architecture = System.getProperty("os.arch");
        if (!architecture.equals("aarch64") && !architecture.equals("arm64")) {
            throw new IllegalStateException("Expected an ARM64 JVM, got " + architecture);
        }
        for (String argument : args) {
            Path library = Path.of(argument).toAbsolutePath();
            System.load(library.toString());
            System.out.println("Loaded " + library.getFileName());
        }
    }
}
