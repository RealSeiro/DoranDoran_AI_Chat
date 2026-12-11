# 도란도란 Android

Android Studio에서 이 `android` 폴더를 열고 Gradle JDK 17 또는 21과 Android SDK Platform 36, Build Tools 35.0.0을 설정합니다. 최소 실행 버전은 Android 8.0(API 26)입니다.

Windows

    .\gradlew.bat assembleDebug testDebugUnitTest lintDebug

macOS/Linux

    ./gradlew assembleDebug testDebugUnitTest lintDebug

APK는 `app/build/outputs/apk/debug/app-debug.apk`에 생성됩니다. 이 빌드는 개발 환경의 디버그 키로 서명됩니다.

## 서버 연결

앱은 서버(`server/`)하고만 통신합니다. **LLM API 키는 앱에 없고 서버에만 있습니다.**

1. 서버는 클라우드에 24시간 켜져 있습니다: `https://dorandoranchat.duckdns.org` (`server/DEPLOY.md`의 "지금 운영 중인 서버")
2. 이 주소가 앱의 기본값입니다 (`ServerApi.kt`의 `DEFAULT_SERVER_URL`). 처음 화면에서 바로 시작하면 됩니다.
3. 어르신은 이름만 넣고 시작, 보호자는 이메일로 가입·로그인

- 내 컴퓨터 시험용 서버(`server/start-server.bat` → `https://xxxx.trycloudflare.com`)를 쓸 때만 앱의 **서버 주소 바꾸기**로 바꿉니다.
- 0.2 이하 버전이 저장해 둔 `trycloudflare` 주소는 0.3으로 업데이트할 때 한 번 지워져 기본 주소로 바뀝니다 (`PreferencesSessionStore`). 그 뒤에 직접 넣은 주소는 건드리지 않습니다.
- 서버 주소를 바꾸면 `DEFAULT_SERVER_URL`을 고치고 `versionCode`를 올려 다시 빌드합니다. 다만 설정의 "서버 주소 바꾸기"로 주소를 직접 바꿔 둔 폰은 그 주소를 계속 쓰므로, 그 폰은 앱에서 주소를 다시 바꿔야 합니다. 도메인(DuckDNS)은 그대로 두고 IP만 바꾸면 앱은 고칠 필요가 없습니다.
- 주소는 `https://`만 받습니다. 개발 중 에뮬레이터에서 내 PC 서버를 쓸 때만 `http://10.0.2.2:8000`을 허용합니다 (`res/xml/network_security_config.xml`).
- 서버가 정한 규칙(근거 없는 기억 저장 금지, 퀴즈 정답 판정, 보호자는 동의한 항목만)은 서버가 지키므로 앱은 서버 응답을 그대로 보여 줍니다.

## 화면 ↔ 서버 API

| 화면 | 하는 일 | 서버 주소 |
|---|---|---|
| 처음 화면 | 어르신/보호자 선택 (서버 주소는 기본값, 바꿀 때는 로그인 뒤 설정에서) | — |
| 어르신 시작 | 이름으로 계정 만들기 (토큰을 폰에 저장, 다음부터 바로 홈) | `POST /auth/elder` |
| 대화 | 열면 AI가 먼저 인사, 말·글 보내기, 놀이 상태 표시, 대화 마치기 | `POST /conversations`, `/turns`, `/end` |
| 놀이 | 퀴즈 분야 고르기, 추억 이야기, 그만하기 (진행은 대화 화면에서) | `GET /quiz/categories`, `POST /conversations/{id}/play`, `/play/stop` |
| 기억 | AI가 기억하는 내용 보기·지우기 | `GET /me/memories`, `DELETE /me/memories/{id}` |
| 보호자 연결·공유 | 6자리 연결 코드 만들기, 항목별 공유 켜고 끄기(기본 꺼짐), 연결 끊기 | `POST /me/invite-codes`, `GET·PUT /me/consents`, `DELETE /links/{id}` |
| 보호자 | 가입·로그인, 코드로 어르신 연결, 날짜별 하루 요약·놀이 참여 | `/auth/signup`, `/auth/login`, `POST·GET /links`, `GET /elders/{id}/days/{day}` |
| 푸시 | 하루 1번 대화 알림 (`data.type = DAILY_INVITE`), 같은 날 중복 알림 거름 | `POST /devices` |

## 시험

- `./gradlew testDebugUnitTest`: 서버 주소 검사, 오류 문장 처리, 로그인 정보 저장
- 서버와 함께 처음부터 끝까지: 서버를 `AI_MODULE=fake`로 켠 뒤
  `DORANDORAN_TEST_SERVER=http://localhost:8000 ./gradlew testDebugUnitTest`
  → 어르신 대화·퀴즈·기억 삭제·연결 코드·보호자 연결·공유 동의(기본 꺼짐)·연결 끊기까지 앱의 실제 통신 코드로 확인

## 보안

- 서버 주소는 HTTPS만 (암호화 안 된 연결은 운영체제 수준에서 막음)
- 로그인 토큰은 앱 전용 저장소에 두고, 클라우드 백업·기기 이전에서 뺌 (`res/xml/data_extraction_rules.xml`)
- 서버의 오류 내용은 사람에게 보여 줄 문장만 표시
