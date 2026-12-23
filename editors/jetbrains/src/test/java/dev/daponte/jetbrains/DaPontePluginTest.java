package dev.daponte.jetbrains;

import com.intellij.testFramework.fixtures.BasePlatformTestCase;
import com.redhat.devtools.lsp4ij.LanguageServersRegistry;
import org.jetbrains.plugins.textmate.TextMateService;
import org.jetbrains.plugins.textmate.api.TextMateBundleProvider;

import java.nio.file.Files;

/** The plugin as the IDE loads it, without a window: the grammar is found and .dp files go to the Da Ponte server. */
public class DaPontePluginTest extends BasePlatformTestCase {
    public void testTheGrammarIsInstalledBesideThePlugin() {
        var bundles = new DaPonteBundle().getBundles();
        assertEquals(1, bundles.size());
        assertTrue(Files.isRegularFile(bundles.get(0).getPath().resolve("syntaxes").resolve("daponte.tmLanguage.json")));
        assertTrue(TextMateBundleProvider.Companion.getEP_NAME().getExtensionList().stream().anyMatch(p -> p instanceof DaPonteBundle));
    }

    public void testVeyFilesAreReadByTheGrammar() {
        // at startup the TextMate plugin loads its bundles in the background; a test loads them first
        TextMateService.getInstance().reloadEnabledBundles();
        var language = TextMateService.getInstance().getLanguageDescriptorByFileName("arm.dp");
        assertNotNull(language);
        assertTrue(TextMateService.getInstance().getFileNameMatcherToScopeNameMapping().values().stream()
                .anyMatch(s -> s.toString().equals("source.daponte")));
        assertNull(TextMateService.getInstance().getLanguageDescriptorByFileName("arm.notvey"));
    }

    public void testTheServerIsRegisteredForVeyFiles() {
        var server = LanguageServersRegistry.getInstance().getServerDefinition("daponte");
        assertNotNull(server);
        var file = myFixture.configureByText("arm.dp", "module arm { }");
        assertTrue(LanguageServersRegistry.getInstance().isFileSupported(file));
    }

    public void testTheLocatorPrefersTheSetting() throws Exception {
        var fake = Files.createTempFile("daponte", ".exe");
        try {
            DaPonteLocator.set(fake.toString());
            assertEquals(fake, DaPonteLocator.find());
            DaPonteLocator.set(fake + ".missing");
            assertNull(DaPonteLocator.find());  // a wrong path is reported, not silently replaced
        } finally {
            DaPonteLocator.set("");
            Files.deleteIfExists(fake);
        }
    }
}
