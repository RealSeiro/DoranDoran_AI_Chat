plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}
android {
    namespace = "kr.dorandoran"
    compileSdk = 36
    defaultConfig {
        applicationId = "kr.dorandoran"
        minSdk = 26
        targetSdk = 36
        versionCode = 7
        versionName = "0.7"
    }
    buildFeatures { compose = true }
    testOptions { unitTests.all { it.environment("DORANDORAN_TEST_SERVER", System.getenv("DORANDORAN_TEST_SERVER") ?: "") } }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }
if (file("google-services.json").isFile) apply(plugin = "com.google.gms.google-services")

dependencies {
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")          // 단위 시험에서 진짜 JSON 파서 사용
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.10.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.10.2")
    implementation("com.google.firebase:firebase-messaging:24.1.2")
    implementation(platform("androidx.compose:compose-bom:2025.10.01"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.11.0")
    implementation("androidx.navigation:navigation-compose:2.9.5")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.9.4")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.9.4")
}
