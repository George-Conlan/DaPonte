// The Da Ponte plugin for JetBrains IDEs: Android Studio, IntelliJ IDEA (Community and Ultimate), CLion, PyCharm, GoLand,
// WebStorm, Rider and the rest built on the IntelliJ Platform. It starts `daponte lsp` through Red Hat's LSP4IJ plugin
// (free, and it works in every one of them) and colours .dp files with the VS Code extension's TextMate grammar.
//
//     gradle buildPlugin        -> build/distributions/daponte-jetbrains-VERSION.zip  (Settings > Plugins > Install from disk)
//     gradle verifyPlugin       -> checked against the IDEs listed below
import org.jetbrains.intellij.platform.gradle.TestFrameworkType

plugins {
    java
    id("org.jetbrains.intellij.platform") version "2.10.4"
}

group = "dev.daponte"
version = providers.provider {
    val pkg = file("../vscode/package.json").readText()
    Regex("\"version\"\\s*:\\s*\"([^\"]+)\"").find(pkg)!!.groupValues[1]
}.get()

repositories {
    mavenCentral()
    intellijPlatform { defaultRepositories() }
}

tasks.withType<JavaCompile> { options.release = 21 }

dependencies {
    intellijPlatform {
        val ide = providers.gradleProperty("daponteIde").get()
        if (ide.isNotEmpty()) local(ide) else intellijIdea("2025.3")
        bundledPlugin("org.jetbrains.plugins.textmate")
        plugin("com.redhat.devtools.lsp4ij", "0.31.0")
        testFramework(TestFrameworkType.Platform)
    }
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.opentest4j:opentest4j:1.3.0")
}

intellijPlatform {
    instrumentCode = false  // nothing to instrument (no forms), and it needs a full JDK layout
    pluginConfiguration {
        ideaVersion { sinceBuild = "253"; untilBuild = provider { null } }
    }
    publishing { token = providers.environmentVariable("PUBLISH_TOKEN") }
    pluginVerification { ides { create(org.jetbrains.intellij.platform.gradle.IntelliJPlatformType.IntellijIdea, "2025.3"); file(providers.gradleProperty("androidStudio").orElse("C:/Program Files/Android/Android Studio").get()).takeIf { it.isDirectory }?.let { local(it) } } }
}

// The TextMate bundle the IDE reads: the VS Code extension's grammar, language settings and a package.json naming
// them, packed into the jar (DaPonteBundle unpacks them), with the version that names the unpacked copy.
val bundle = tasks.register<Copy>("daponteBundle") {
    from("../vscode") { include("package.json", "language-configuration.json", "syntaxes/daponte.tmLanguage.json") }
    into(layout.buildDirectory.dir("bundle/dev/daponte/jetbrains/textmate/daponte"))
    doLast { layout.buildDirectory.file("bundle/dev/daponte/jetbrains/version.txt").get().asFile.writeText(project.version.toString()) }
}
sourceSets["main"].resources.srcDir(layout.buildDirectory.dir("bundle"))
tasks.named("processResources") { dependsOn(bundle) }

// `gradle runAndroidStudio -PdaponteProject=DIR`: Android Studio from its usual place, with the plugin and LSP4IJ, opened
// on DIR (to try the plugin in the IDE it is most often used in).
val androidStudio = providers.gradleProperty("androidStudio").orElse("C:/Program Files/Android/Android Studio")
intellijPlatformTesting.runIde.register("runAndroidStudio") {
    localPath = file(androidStudio.get())
    task { args(providers.gradleProperty("daponteProject").map { listOf(it) }.orElse(listOf())) }
    plugins { plugin("com.redhat.devtools.lsp4ij", "0.31.0") }
}
