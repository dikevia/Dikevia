plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

val requireStableBetaSignature = providers.environmentVariable("DIKEVIA_ANDROID_STABLE_BETA").orNull == "1"
val betaStorePath = providers.environmentVariable("DIKEVIA_ANDROID_KEYSTORE").orNull
val betaStorePassword = providers.environmentVariable("DIKEVIA_ANDROID_STORE_PASSWORD").orNull
val betaKeyAlias = providers.environmentVariable("DIKEVIA_ANDROID_KEY_ALIAS").orNull
val betaKeyPassword = providers.environmentVariable("DIKEVIA_ANDROID_KEY_PASSWORD").orNull

abstract class SyncEmbeddingAssets : DefaultTask() {
    @get:InputFiles
    @get:PathSensitive(PathSensitivity.RELATIVE)
    abstract val embeddingFiles: ConfigurableFileCollection

    @get:OutputDirectory
    abstract val outputDirectory: DirectoryProperty

    @get:javax.inject.Inject
    abstract val fileSystemOperations: FileSystemOperations

    @TaskAction
    fun copyEmbeddingAssets() {
        fileSystemOperations.sync {
            from(embeddingFiles)
            into(outputDirectory)
        }
    }
}

// Use the shared browser assets without including the rest of the web UI.
val syncEmbeddingAssets by tasks.registering(SyncEmbeddingAssets::class) {
    embeddingFiles.from(
        rootProject.file("../frontend/native-embedding.html"),
        rootProject.file("../frontend/legal-embedding-worker.js"),
    )
    outputDirectory.set(layout.buildDirectory.dir("generated/embeddingAssets"))
}

androidComponents {
    onVariants { variant ->
        variant.sources.assets?.addGeneratedSourceDirectory(
            syncEmbeddingAssets,
            SyncEmbeddingAssets::outputDirectory,
        )
    }
}

android {
    namespace = "fr.dikevia.commercial"
    compileSdk = 35

    defaultConfig {
        applicationId = "fr.dikevia.commercial"
        minSdk = 24
        targetSdk = 35
        versionCode = 13
        versionName = "0.3.10"

        // Public Auth0 Native Client ID; no client secret belongs in the APK.
        val nativeClientId = providers.gradleProperty("auth0AndroidClientId")
            .orElse("nxJSApdmOBBviDXs5WaSkkstLxYIdgWe").get()
        buildConfigField("String", "AUTH0_CLIENT_ID", "\"$nativeClientId\"")
        buildConfigField("String", "AUTH0_DOMAIN", "\"dev-brlgaz1yh2de3mjo.us.auth0.com\"")
        buildConfigField("String", "AUTH0_API_AUDIENCE", "\"https://api.dikevia.fr\"")
        buildConfigField("String", "AUTH0_OIDC_SCOPES", "\"openid profile email offline_access\"")
        manifestPlaceholders["auth0Domain"] = "dev-brlgaz1yh2de3mjo.us.auth0.com"
        manifestPlaceholders["auth0Scheme"] = "\${applicationId}.auth0"
    }

    flavorDimensions += "edition"
    productFlavors {
        create("standard") {
            dimension = "edition"
            applicationId = "fr.dikevia.commercial"
            resValue("string", "app_name", "Dikévia")
            buildConfigField("String", "APP_URL", "\"https://dikevia-vector-beta-staging.onrender.com/?dikevia_app=standard\"")
        }
        create("admin") {
            dimension = "edition"
            applicationId = "fr.dikevia.admin"
            resValue("string", "app_name", "Dikévia Administration")
            buildConfigField("String", "APP_URL", "\"https://dikevia-vector-beta-staging.onrender.com/?dikevia_app=admin\"")
        }
    }

    buildFeatures {
        buildConfig = true
        compose = true
    }

    signingConfigs {
        if (requireStableBetaSignature) {
            require(
                !betaStorePath.isNullOrBlank() && !betaStorePassword.isNullOrBlank()
                    && !betaKeyAlias.isNullOrBlank() && !betaKeyPassword.isNullOrBlank(),
            ) { "Stable Android beta signing requires a keystore, alias and both passwords." }
            create("stableBeta") {
                storeFile = file(requireNotNull(betaStorePath)).also {
                    require(it.isFile) { "Stable Android beta keystore is unavailable." }
                }
                storePassword = betaStorePassword
                keyAlias = betaKeyAlias
                keyPassword = betaKeyPassword
            }
        }
    }

    buildTypes {
        debug {
            if (requireStableBetaSignature) signingConfig = signingConfigs.getByName("stableBeta")
            applicationIdSuffix = ".beta"
            versionNameSuffix = "-beta"
            // Beta APKs launch the actual Jetpack Compose implementation for native testing.
            buildConfigField("boolean", "ENABLE_NATIVE_PREVIEW", "true")
            val phoneHost = providers.gradleProperty("dikeviaPhoneHost").orNull == "true"
            buildConfigField("boolean", "PHONE_LOCAL_BACKEND", phoneHost.toString())
        }
        release {
            isMinifyEnabled = false
            // Keep the release launcher unchanged until native feature parity and device
            // acceptance tests are complete.
            buildConfigField("boolean", "ENABLE_NATIVE_PREVIEW", "false")
            buildConfigField("boolean", "PHONE_LOCAL_BACKEND", "false")
        }
    }

    compileOptions {
        isCoreLibraryDesugaringEnabled = true
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.4")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("androidx.fragment:fragment-ktx:1.8.5")
    implementation("com.auth0.android:auth0:3.21.3")
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    debugImplementation("androidx.compose.ui:ui-tooling")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20250107")
}
