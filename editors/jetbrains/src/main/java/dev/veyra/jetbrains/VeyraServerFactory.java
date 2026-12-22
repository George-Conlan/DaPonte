package dev.veyra.jetbrains;

import com.intellij.execution.configurations.GeneralCommandLine;
import com.intellij.notification.NotificationGroupManager;
import com.intellij.notification.NotificationType;
import com.intellij.openapi.project.Project;
import com.redhat.devtools.lsp4ij.LanguageServerFactory;
import com.redhat.devtools.lsp4ij.server.OSProcessStreamConnectionProvider;
import com.redhat.devtools.lsp4ij.server.StreamConnectionProvider;
import org.jetbrains.annotations.NotNull;

import java.nio.file.Path;

/** Starts `veyra lsp` for a project, the Veyra found by {@link VeyraLocator}. */
public final class VeyraServerFactory implements LanguageServerFactory {
    @Override
    public @NotNull StreamConnectionProvider createConnectionProvider(@NotNull Project project) {
        Path veyra = VeyraLocator.find();
        if (veyra == null) {
            NotificationGroupManager.getInstance().getNotificationGroup("Veyra").createNotification(
                    "Veyra was not found",
                    "Install it from veyra.georgeconlan.com, or set its path in Settings > Languages & Frameworks > Veyra.",
                    NotificationType.WARNING).notify(project);
        }
        GeneralCommandLine line = new GeneralCommandLine(veyra == null ? "veyra" : veyra.toString(), "lsp");
        String base = project.getBasePath();
        if (base != null) line.setWorkDirectory(base);
        line.setCharset(java.nio.charset.StandardCharsets.UTF_8);
        return new OSProcessStreamConnectionProvider(line) { };
    }
}
