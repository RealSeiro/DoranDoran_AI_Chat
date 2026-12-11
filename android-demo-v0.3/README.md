# 도란도란 Android

Android Studio에서 이 `android-demo-v0.3` 폴더를 열고 Gradle JDK 17 또는 21과 Android SDK Platform 36, Build Tools 35.0.0을 설정합니다. 최소 실행 버전은 Android 8.0(API 26)입니다.

Windows

    .\gradlew.bat assembleDebug testDebugUnitTest lintDebug

macOS/Linux

    ./gradlew assembleDebug testDebugUnitTest lintDebug

APK는 `app/build/outputs/apk/debug/app-debug.apk`에 생성됩니다. 이 빌드는 개발 환경의 디버그 키로 서명됩니다.

로그인·계정 연결·대화 답변과 요약에는 시연 데이터를 사용합니다. 실제 계정 인증과 기기 간 활동 공유에는 서버 연동이 필요합니다.
