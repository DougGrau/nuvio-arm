import com.dokar.quickjs.QuickJs;
import com.sun.jna.Library;
import com.sun.jna.Native;
import com.sun.jna.Pointer;
import com.sun.jna.StringArray;
import com.sun.jna.Structure;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.Map;
import kotlin.coroutines.EmptyCoroutineContext;
import kotlinx.coroutines.BuildersKt;
import kotlinx.coroutines.Dispatchers;

/** Runs on the bundled JVM using only disposable, synthesized media. */
public final class NativeSmoke {
    public interface Mpv extends Library {
        Pointer mpv_create();
        int mpv_set_option_string(Pointer handle, String name, String value);
        int mpv_initialize(Pointer handle);
        int mpv_command(Pointer handle, StringArray arguments);
        Pointer mpv_wait_event(Pointer handle, double timeout);
        String mpv_error_string(int error);
        void mpv_terminate_destroy(Pointer handle);
    }

    public interface Engine extends Library {
        int nuvio_engine_api_version();
        String nuvio_engine_version_string();
        String nuvio_engine_protocol_backend_version();
    }

    @Structure.FieldOrder({"eventId", "error", "replyUserdata", "data"})
    public static final class MpvEvent extends Structure {
        public int eventId;
        public int error;
        public long replyUserdata;
        public Pointer data;
        public MpvEvent(Pointer pointer) { super(pointer); read(); }
    }

    public static void main(String[] args) throws Exception {
        String architecture = System.getProperty("os.arch");
        if (!architecture.equals("aarch64") && !architecture.equals("arm64")) {
            throw new IllegalStateException("Expected an ARM64 JVM, got " + architecture);
        }
        Map<String, Path> libraries = new HashMap<>();
        for (String argument : args) {
            Path library = Path.of(argument).toAbsolutePath();
            libraries.put(library.getFileName().toString(), library);
            if (library.getFileName().toString().equals("jnidispatch.dll")) {
                System.setProperty("jna.boot.library.path", library.getParent().toString());
                System.setProperty("jna.nosys", "true");
            }
            System.load(library.toString());
            System.out.println("Loaded " + library.getFileName());
        }
        testEngine(required(libraries, "nuvio_engine.dll"));
        testQuickJs(required(libraries, "libquickjs.dll"));
        testPlayback(required(libraries, "libmpv-2.dll"));
    }

    private static Path required(Map<String, Path> libraries, String name) {
        Path path = libraries.get(name);
        if (path == null) throw new IllegalStateException("Missing native smoke input: " + name);
        return path;
    }

    private static void testEngine(Path path) {
        Engine engine = Native.load(path.toString(), Engine.class);
        int api = engine.nuvio_engine_api_version();
        String version = engine.nuvio_engine_version_string();
        String backend = engine.nuvio_engine_protocol_backend_version();
        if (api != 3 || !"0.1.6".equals(version) || backend == null || backend.isBlank() || backend.equals("unavailable")) {
            throw new IllegalStateException("Unexpected engine: api=" + api + ", version=" + version + ", backend=" + backend);
        }
        System.out.println("Engine API " + api + ", version " + version + ", libtorrent " + backend + ": passed");
    }

    private static void testQuickJs(Path path) throws Exception {
        System.setProperty("com.dokar.quickjs.library.path", path.getParent().toString());
        System.setProperty("com.dokar.quickjs.library.name", path.getFileName().toString());
        try (QuickJs quickJs = QuickJs.Companion.create(Dispatchers.getDefault())) {
            quickJs.setEvaluationTimeoutMillis(5000);
            // Use the published non-reified entry point from Java; Kotlin's
            // generic evaluate<T> wrapper must be inlined by its compiler.
            Object result = BuildersKt.<Object>runBlocking(
                EmptyCoroutineContext.INSTANCE,
                (scope, continuation) -> quickJs.evaluateInternal("1 + 1", "native-smoke.js", false, continuation)
            );
            if (!(result instanceof Number) || ((Number) result).intValue() != 2) {
                throw new IllegalStateException("QuickJS returned unexpected result: " + result);
            }
            System.out.println("QuickJS evaluation 1 + 1 = 2: passed");
        }
    }

    private static void testPlayback(Path path) throws Exception {
        Mpv mpv = Native.load(path.toString(), Mpv.class, Map.of(Library.OPTION_STRING_ENCODING, "UTF-8"));
        Pointer handle = mpv.mpv_create();
        if (handle == null) throw new IllegalStateException("mpv_create failed");
        Path wave = Files.createTempFile("nuvio-arm64-native-smoke-", ".wav");
        try {
            Files.write(wave, pcmWave());
            for (String[] option : new String[][] {
                {"config", "no"}, {"load-scripts", "no"}, {"ytdl", "no"},
                {"vo", "null"}, {"ao", "null"}, {"audio-display", "no"},
                {"terminal", "no"}, {"input-default-bindings", "no"}, {"idle", "yes"}
            }) check(mpv, "option " + option[0], mpv.mpv_set_option_string(handle, option[0], option[1]));
            check(mpv, "initialize", mpv.mpv_initialize(handle));
            check(mpv, "load local PCM WAV", mpv.mpv_command(handle, new StringArray(new String[] {"loadfile", wave.toString(), "replace"}, "UTF-8")));
            long deadline = System.nanoTime() + 20_000_000_000L;
            boolean loaded = false;
            while (System.nanoTime() < deadline) {
                Pointer pointer = mpv.mpv_wait_event(handle, 0.25);
                if (pointer == null) throw new IllegalStateException("mpv_wait_event returned null");
                MpvEvent event = new MpvEvent(pointer);
                if (event.eventId == 8) loaded = true; // MPV_EVENT_FILE_LOADED
                if (event.eventId == 7) { // MPV_EVENT_END_FILE
                    if (event.data == null) throw new IllegalStateException("Missing mpv end-file data");
                    int reason = event.data.getInt(0);
                    int error = event.data.getInt(4);
                    if (!loaded || reason != 0 || error < 0) {
                        throw new IllegalStateException("Local playback failed: loaded=" + loaded + ", reason=" + reason + ", error=" + mpv.mpv_error_string(error));
                    }
                    System.out.println("libmpv synthesized PCM WAV decoded through EOF with null audio/video outputs: passed");
                    return;
                }
                if (event.eventId == 1) throw new IllegalStateException("mpv shut down before playback EOF");
            }
            throw new IllegalStateException("Timed out waiting for local PCM playback EOF");
        } finally {
            mpv.mpv_terminate_destroy(handle);
            Files.deleteIfExists(wave);
        }
    }

    private static void check(Mpv mpv, String operation, int result) {
        if (result < 0) throw new IllegalStateException("mpv " + operation + ": " + mpv.mpv_error_string(result));
    }

    private static byte[] pcmWave() {
        int rate = 16000, samples = rate / 2, dataSize = samples * 2;
        ByteBuffer wave = ByteBuffer.allocate(44 + dataSize).order(ByteOrder.LITTLE_ENDIAN);
        wave.put("RIFF".getBytes(StandardCharsets.US_ASCII)).putInt(36 + dataSize);
        wave.put("WAVEfmt ".getBytes(StandardCharsets.US_ASCII)).putInt(16);
        wave.putShort((short) 1).putShort((short) 1).putInt(rate).putInt(rate * 2);
        wave.putShort((short) 2).putShort((short) 16);
        wave.put("data".getBytes(StandardCharsets.US_ASCII)).putInt(dataSize);
        for (int i = 0; i < samples; i++) wave.putShort((short) (Math.sin(i * 2 * Math.PI * 440 / rate) * 1000));
        return wave.array();
    }
}
