package dev.daponte.jetbrains;

import com.intellij.openapi.fileChooser.FileChooserDescriptorFactory;
import com.intellij.openapi.options.Configurable;
import com.intellij.openapi.ui.TextFieldWithBrowseButton;
import com.intellij.util.ui.FormBuilder;
import org.jetbrains.annotations.Nls;

import javax.swing.JComponent;
import javax.swing.JLabel;

/** Settings > Languages & Frameworks > Da Ponte: the path of the daponte program (empty: found on its own). */
public final class DaPonteSettings implements Configurable {
    private TextFieldWithBrowseButton field;

    @Override
    public @Nls String getDisplayName() { return "Da Ponte"; }

    @Override
    public JComponent createComponent() {
        field = new TextFieldWithBrowseButton();
        field.addBrowseFolderListener(null, FileChooserDescriptorFactory.singleFile());
        java.nio.file.Path found = DaPonteLocator.find();
        String note = found == null ? "Da Ponte was not found: install it from daponte.georgeconlan.com, or give its path."
                                    : "Using " + found + ". Leave empty to find it on the PATH or where the installer put it.";
        return FormBuilder.createFormBuilder()
                .addLabeledComponent("Path to daponte:", field)
                .addComponent(new JLabel(note))
                .getPanel();
    }

    @Override
    public boolean isModified() { return field != null && !field.getText().trim().equals(DaPonteLocator.setting()); }

    @Override
    public void apply() { if (field != null) DaPonteLocator.set(field.getText().trim()); }

    @Override
    public void reset() { if (field != null) field.setText(DaPonteLocator.setting()); }
}
