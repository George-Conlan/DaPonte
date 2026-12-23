package dev.daponte.jetbrains;

import com.intellij.execution.configurations.GeneralCommandLine;
import com.intellij.notification.NotificationGroupManager;
import com.intellij.notification.NotificationType;
import com.intellij.openapi.project.Project;
import com.redhat.devtools.lsp4ij.LanguageServerFactory;
import com.redhat.devtools.lsp4ij.server.OSProcessStreamConnectionProvider;
import com.redhat.devtools.lsp4ij.server.StreamConnectionProvider;
import org.jetbrains.annotations.NotNull;

import java.nio.file.Path;

/** Starts `daponte lsp` for a project, the Da Ponte found by {@link DaPonteLocator}. */
public final class DaPonteServerFactory implements LanguageServerFactory {
    @Override
    public @NotNull StreamConnectionProvider createConnectionProvider(@NotNull Project project) {
        Path daponte = DaPonteLocator.find();
        if (daponte == null) {
            NotificationGroupManager.getInstance().getNotificationGroup("Da Ponte").createNotification(
                    "Da Ponte was not found",
                    "Install it from daponte.georgeconlan.com, or set its path in Settings > Languages & Frameworks > Da Ponte.",
                    NotificationType.WARNING).notify(project);
        }
        GeneralCommandLine line = new GeneralCommandLine(daponte == null ? "daponte" : daponte.toString(), "lsp");
        String base = project.getBasePath();
        if (base != null) line.setWorkDirectory(base);
        line.setCharset(java.nio.charset.StandardCharsets.UTF_8);
        return new OSProcessStreamConnectionProvider(line) { };
    }
}
