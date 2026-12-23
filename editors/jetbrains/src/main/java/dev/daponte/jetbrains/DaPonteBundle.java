package dev.daponte.jetbrains;

import com.intellij.openapi.application.PathManager;
import org.jetbrains.plugins.textmate.api.TextMateBundleProvider;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.List;

/**
 * The TextMate grammar for .dp files, the VS Code extension's own. It travels inside the plugin's jar and is unpacked
 * into the IDE's system folder the first time it is wanted (again when the plugin's version changes), since the IDE
 * reads a bundle from a folder.
 */
public final class DaPonteBundle implements TextMateBundleProvider {
    static final List<String> FILES = List.of("package.json", "language-configuration.json", "syntaxes/daponte.tmLanguage.json");

    @Override
    public List<PluginBundle> getBundles() {
        try {
            String version = new String(resource("version.txt"), java.nio.charset.StandardCharsets.UTF_8).trim();
            Path dir = Path.of(PathManager.getSystemPath(), "daponte-textmate", version, "daponte");
            for (String f : FILES) {
                Path target = dir.resolve(f);
                if (!Files.isRegularFile(target)) {
                    Files.createDirectories(target.getParent());
                    Path part = target.resolveSibling(target.getFileName() + ".part");
                    Files.write(part, resource("textmate/daponte/" + f));
                    Files.move(part, target, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
                }
            }
            return List.of(new PluginBundle("Da Ponte", dir));
        } catch (IOException | RuntimeException e) {
            return List.of();  // no colouring; the language server still works
        }
    }

    private static byte[] resource(String name) throws IOException {
        try (InputStream in = DaPonteBundle.class.getResourceAsStream("/dev/daponte/jetbrains/" + name)) {
            if (in == null) throw new IOException("missing " + name);
            return in.readAllBytes();
        }
    }
}
