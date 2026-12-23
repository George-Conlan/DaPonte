package dev.daponte.jetbrains;

import com.intellij.ide.util.PropertiesComponent;

import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

/**
 * Where Da Ponte is: the path set in Settings, then `daponte` on the PATH, then where the installers put it
 * (%LOCALAPPDATA%\Programs\daponte on Windows, ~/.local/bin on macOS and Linux).
 */
public final class DaPonteLocator {
    static final String KEY = "dev.daponte.path";

    private DaPonteLocator() { }

    static String setting() { return PropertiesComponent.getInstance().getValue(KEY, ""); }

    static void set(String path) { PropertiesComponent.getInstance().setValue(KEY, path, ""); }

    public static Path find() {
        String given = setting().trim();
        if (!given.isEmpty()) {
            Path p = Path.of(given);
            return Files.isRegularFile(p) ? p : null;
        }
        boolean windows = System.getProperty("os.name", "").toLowerCase().startsWith("windows");
        String exe = windows ? "daponte.exe" : "daponte";
        List<Path> places = new ArrayList<>();
        String path = System.getenv("PATH");
        if (path != null) for (String dir : path.split(File.pathSeparator)) if (!dir.isBlank()) places.add(Path.of(dir.trim(), exe));
        if (windows) {
            String local = System.getenv("LOCALAPPDATA");
            if (local != null) places.add(Path.of(local, "Programs", "daponte", exe));
        } else {
            places.add(Path.of(System.getProperty("user.home"), ".local", "bin", exe));
        }
        for (Path p : places) if (Files.isRegularFile(p)) return p;
        return null;
    }
}
