plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

android {
    namespace = "com.pocketdesk.pocketdesk"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    val releaseKeystorePath = System.getenv("POCKETDESK_KEYSTORE_PATH").orEmpty()
    val releaseKeystorePassword = System.getenv("POCKETDESK_KEYSTORE_PASSWORD").orEmpty()
    val releaseKeyAlias = System.getenv("POCKETDESK_KEY_ALIAS").orEmpty()
    val releaseKeyPassword = System.getenv("POCKETDESK_KEY_PASSWORD").orEmpty()
    val hasReleaseSigning =
        releaseKeystorePath.isNotBlank() &&
            releaseKeystorePassword.isNotBlank() &&
            releaseKeyAlias.isNotBlank() &&
            releaseKeyPassword.isNotBlank()
    val releaseTaskRequested =
        gradle.startParameter.taskNames.any { it.contains("Release", ignoreCase = true) }

    defaultConfig {
        applicationId = "com.pocketdesk.pocketdesk"
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        // Uses the version code from pubspec.yaml. When using split APKs, 1000 * ABI_VERSION
        // is added automatically by Flutter. (https://developer.android.com/studio/build/configure-apk-splits#configure-APK-versions)
        // You can force using the value of versionCode by specifying the `-P force-version-code-ignoring-abi=true`
        // flag during build.
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        if (hasReleaseSigning) {
            create("release") {
                storeFile = file(releaseKeystorePath)
                storePassword = releaseKeystorePassword
                keyAlias = releaseKeyAlias
                keyPassword = releaseKeyPassword
            }
        }
    }

    buildTypes {
        release {
            // Release builds must use the externally supplied keystore. Never
            // fall back to the debug key for a release build.
            if (hasReleaseSigning) {
                signingConfig = signingConfigs.getByName("release")
            } else if (releaseTaskRequested) {
                throw GradleException(
                    "Release signing is not configured. Set POCKETDESK_KEYSTORE_PATH, " +
                        "POCKETDESK_KEYSTORE_PASSWORD, POCKETDESK_KEY_ALIAS and " +
                        "POCKETDESK_KEY_PASSWORD."
                )
            }
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
