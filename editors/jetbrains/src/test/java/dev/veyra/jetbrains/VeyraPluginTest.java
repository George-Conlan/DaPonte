package dev.veyra.jetbrains;

import com.intellij.testFramework.fixtures.BasePlatformTestCase;
import com.redhat.devtools.lsp4ij.LanguageServersRegistry;
import org.jetbrains.plugins.textmate.TextMateService;
import org.jetbrains.plugins.textmate.api.TextMateBundleProvider;

import java.nio.file.Files;

/** The plugin as the IDE loads it, without a window: the grammar is found and .vey files go to the Veyra server. */
public class VeyraPluginTest extends BasePlatformTestCase {
    public void testTheGrammarIsInstalledBesideThePlugin() {
        var bundles = new VeyraBundle().getBundles();
        assertEquals(1, bundles.size());
        assertTrue(Files.isRegularFile(bundles.get(0).getPath().resolve("syntaxes").resolve("veyra.tmLanguage.json")));
        assertTrue(TextMateBundleProvider.Companion.getEP_NAME().getExtensionList().stream().anyMatch(p -> p instanceof VeyraBundle));
    }

    public void testVeyFilesAreReadByTheGrammar() {
        // at startup the TextMate plugin loads its bundles in the background; a test loads them first
        TextMateService.getInstance().reloadEnabledBundles();
        var language = TextMateService.getInstance().getLanguageDescriptorByFileName("arm.vey");
        assertNotNull(language);
        assertTrue(TextMateService.getInstance().getFileNameMatcherToScopeNameMapping().values().stream()
                .anyMatch(s -> s.toString().equals("source.veyra")));
        assertNull(TextMateService.getInstance().getLanguageDescriptorByFileName("arm.notvey"));
    }

    public void testTheServerIsRegisteredForVeyFiles() {
        var server = LanguageServersRegistry.getInstance().getServerDefinition("veyra");
        assertNotNull(server);
        var file = myFixture.configureByText("arm.vey", "module arm { }");
        assertTrue(LanguageServersRegistry.getInstance().isFileSupported(file));
    }

    public void testTheLocatorPrefersTheSetting() throws Exception {
        var fake = Files.createTempFile("veyra", ".exe");
        try {
            VeyraLocator.set(fake.toString());
            assertEquals(fake, VeyraLocator.find());
            VeyraLocator.set(fake + ".missing");
            assertNull(VeyraLocator.find());  // a wrong path is reported, not silently replaced
        } finally {
            VeyraLocator.set("");
            Files.deleteIfExists(fake);
        }
    }
}
