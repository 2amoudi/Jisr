plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Release signing: set JISR_KEYSTORE / JISR_STORE_PASSWORD / JISR_KEY_ALIAS / JISR_KEY_PASSWORD
// (the GitHub workflow takes them from repository secrets). Without them the debug key is used.
val keystorePath: String? = System.getenv("JISR_KEYSTORE")

android {
    namespace = "com.hadtcs.jisr"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.hadtcs.jisr"
        minSdk = 24
        targetSdk = 35
        versionCode = 3
        versionName = "1.2.0"
    }

    signingConfigs {
        create("release") {
            if (keystorePath != null && file(keystorePath).exists()) {
                storeFile = file(keystorePath)
                storePassword = System.getenv("JISR_STORE_PASSWORD")
                keyAlias = System.getenv("JISR_KEY_ALIAS")
                keyPassword = System.getenv("JISR_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = if (keystorePath != null) signingConfigs.getByName("release")
                            else signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { buildConfig = true }
}
