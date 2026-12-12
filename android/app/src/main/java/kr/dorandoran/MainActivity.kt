@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package kr.dorandoran

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import androidx.navigation.NavHostController
import androidx.navigation.compose.*
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

private val Green = Color(0xff0f6243)
private val Background = Color(0xfffbfefc)
private val Mint = Color(0xffe7f5ed)
private val Paper = Color(0xffffffff)
private val Ink = Color(0xff172b23)

/** 서버의 공유 항목 이름 (보호자 화면에서 "공유 안 됨" 항목을 보여 줄 때) */
private val CATEGORY_LABELS = mapOf("MEAL" to "식사", "MOOD" to "기분", "ACTIVITY" to "활동",
    "HEALTH" to "건강 관련 언급", "PLAY" to "놀이 참여")

class MainActivity : ComponentActivity() {
    private var openTalk by mutableIntStateOf(0)
    private val modelFactory = viewModelFactory {
        initializer {
            AppViewModel(PreferencesSessionStore(getSharedPreferences("dorandoran-session", Context.MODE_PRIVATE)))
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.action == OPEN_TALK) openTalk++
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null && intent.action == OPEN_TALK) openTalk++
        enableEdgeToEdge()
        setContent {
            MaterialTheme(
                colorScheme = lightColorScheme(primary = Green, background = Background, surface = Paper,
                    onBackground = Ink, onSurface = Ink, primaryContainer = Mint),
                typography = Typography(
                    bodyLarge = androidx.compose.ui.text.TextStyle(fontSize = 19.sp, lineHeight = 28.sp),
                    labelLarge = androidx.compose.ui.text.TextStyle(fontSize = 18.sp, lineHeight = 24.sp),
                    bodyMedium = androidx.compose.ui.text.TextStyle(fontSize = 18.sp, lineHeight = 26.sp)
                )
            ) {
                val model: AppViewModel = viewModel(factory = modelFactory)
                val appState by model.state.collectAsStateWithLifecycle()
                val userId = appState.session?.userId
                // 로그인되면 푸시 받을 기기를 서버에 등록 (Firebase 설정 파일이 있을 때만)
                LaunchedEffect(userId) {
                    if (userId != null && FirebaseApp.getApps(this@MainActivity).isNotEmpty()) {
                        FirebaseMessaging.getInstance().token.addOnSuccessListener { model.registerDevice(it) }
                    }
                }
                Dorandoran(openTalk = openTalk, model = model)
            }
        }
    }
}

@Composable
fun Dorandoran(openTalk: Int, model: AppViewModel) {
    val state by model.state.collectAsStateWithLifecycle()
    val nav = rememberNavController()
    val current by nav.currentBackStackEntryAsState()
    val start = remember {
        when (model.state.value.session?.role) {
            Role.ELDER -> "home"
            Role.GUARDIAN -> "guardian"
            null -> "login"
        }
    }
    val route = current?.destination?.route ?: start
    val seniorMode = route in setOf("home", "talk", "quiz", "memories", "sharing")
    var handledTalk by remember { mutableIntStateOf(0) }
    val go: (String) -> Unit = {
        if (route != it) {
            model.clearError()
            nav.open(it)
        }
    }
    // 로그인이 풀리면(만료·나가기) 첫 화면으로
    LaunchedEffect(state.session == null, route) {
        if (state.session == null && route !in setOf("login", "senior-login", "guardian-login")) {
            nav.navigate("login") { popUpTo(0) }
        }
    }
    LaunchedEffect(openTalk, seniorMode) {
        if (seniorMode && openTalk > handledTalk) {
            handledTalk = openTalk
            go("talk")
        }
    }
    BackHandler(route == "home" || route == "guardian") { /* 첫 화면에서 뒤로 가기로 로그아웃되지 않게 */ }
    Scaffold(containerColor = Background, topBar = {
        TopAppBar(
            title = {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(painterResource(R.drawable.ic_talk), contentDescription = null, tint = Green)
                    Text("도란도란", color = Green, fontWeight = FontWeight.Bold)
                }
            },
            navigationIcon = {
                if (route !in setOf("login", "home", "guardian")) TextButton(onClick = { nav.popBackStack() }) {
                    Text("‹ 뒤로")
                }
            },
            colors = TopAppBarDefaults.topAppBarColors(containerColor = Mint)
        )
    }, bottomBar = {
        if (seniorMode) NavigationBar(containerColor = Paper) {
            listOf(
                Triple("home", "홈", R.drawable.ic_home),
                Triple("talk", "대화", R.drawable.ic_talk),
                Triple("quiz", "놀이", R.drawable.ic_quiz),
                Triple("memories", "기억", R.drawable.ic_memories)
            ).forEach { (path, label, icon) ->
                NavigationBarItem(
                    selected = route == path, onClick = { go(path) },
                    modifier = Modifier.heightIn(min = 56.dp),
                    colors = NavigationBarItemDefaults.colors(indicatorColor = Mint, selectedIconColor = Green, selectedTextColor = Green),
                    icon = { Icon(painterResource(icon), contentDescription = null, modifier = Modifier.size(25.dp)) },
                    label = { Text(label, fontSize = 15.sp, fontWeight = FontWeight.SemiBold) }
                )
            }
        }
    }) { padding ->
        NavHost(nav, startDestination = start, modifier = Modifier.padding(padding).imePadding()) {
            composable("login") { RoleScreen(state, model, go) }
            composable("senior-login") { SeniorLoginScreen(state, model) { nav.navigate("home") { popUpTo(0) } } }
            composable("guardian-login") { GuardianLoginScreen(state, model) { nav.navigate("guardian") { popUpTo(0) } } }
            composable("home") { HomeScreen(state, go) }
            composable("talk") { TalkScreen(state, model) }
            composable("memories") { MemoriesScreen(state, model) }
            composable("quiz") { QuizScreen(state, model) { go("talk") } }
            composable("sharing") { SharingScreen(state, model) }
            composable("guardian") { GuardianScreen(state, model) { go("guardian-activity") } }
            composable("guardian-activity") { GuardianActivity(state, model) { nav.popBackStack() } }
        }
    }
}

// ─────────────────────────── 처음 화면 ───────────────────────────
@Composable
private fun RoleScreen(state: ScreenState, model: AppViewModel, go: (String) -> Unit) {
    // 서버 주소는 기본값(DEFAULT_SERVER_URL)이 들어 있어 처음 화면에서 묻지 않는다.
    // 다른 서버로 바꿀 때는 로그인 뒤 설정 화면의 '서버 주소 바꾸기'를 쓴다.
    Screen {
        Heading("도란도란 시작하기")
        Text("어떤 모드로 시작할까요?")
        Action("어르신으로 시작") { go("senior-login") }
        Action("보호자로 시작") { go("guardian-login") }
        Status(state)
    }
}

@Composable
private fun SeniorLoginScreen(state: ScreenState, model: AppViewModel, done: () -> Unit) {
    var name by rememberSaveable { mutableStateOf("") }
    LaunchedEffect(state.session) { if (state.session?.role == Role.ELDER) done() }
    Screen {
        Heading("어르신으로 시작")
        Text("이름만 알려 주세요. AI가 이름으로 불러 드려요.")
        OutlinedTextField(name, { name = it.take(30) }, singleLine = true, label = { Text("이름") },
            modifier = Modifier.fillMaxWidth())
        Action("시작하기", name.isNotBlank() && !state.pending) { model.startAsElder(name) }
        Status(state, "준비하고 있어요.")
    }
}

@Composable
private fun GuardianLoginScreen(state: ScreenState, model: AppViewModel, done: () -> Unit) {
    var signup by rememberSaveable { mutableStateOf(false) }
    var name by rememberSaveable { mutableStateOf("") }
    var email by rememberSaveable { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    LaunchedEffect(state.session) { if (state.session?.role == Role.GUARDIAN) done() }
    Screen {
        Heading(if (signup) "보호자 가입" else "보호자 로그인")
        if (signup) OutlinedTextField(name, { name = it.take(30) }, singleLine = true, label = { Text("이름") },
            modifier = Modifier.fillMaxWidth())
        OutlinedTextField(email, { email = it.take(254) }, singleLine = true, label = { Text("이메일") },
            modifier = Modifier.fillMaxWidth(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email))
        OutlinedTextField(password, { password = it.take(128) }, singleLine = true, label = { Text("비밀번호 (6자 이상)") },
            modifier = Modifier.fillMaxWidth(), visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password))
        val ok = email.isNotBlank() && password.length >= 6 && (!signup || name.isNotBlank()) && !state.pending
        Action(if (signup) "가입하기" else "로그인", ok) {
            if (signup) model.guardianSignup(name, email, password) else model.guardianLogin(email, password)
        }
        TextButton(onClick = { signup = !signup; model.clearError() }, modifier = Modifier.heightIn(min = 48.dp)) {
            Text(if (signup) "이미 계정이 있어요 → 로그인" else "처음이에요 → 가입하기")
        }
        Status(state)
    }
}

// ─────────────────────────── 어르신 ───────────────────────────
@Composable
private fun HomeScreen(state: ScreenState, go: (String) -> Unit) {
    AskNotificationPermissionOnce()
    Screen {
        Heading("안녕하세요${state.session?.name?.let { ", $it 님" } ?: ""}!")
        Text("오늘은 어떤 이야기를 나눌까요?")
        Spacer(Modifier.height(4.dp))
        Button(
            onClick = { go("talk") },
            modifier = Modifier.fillMaxWidth().heightIn(min = 142.dp),
            shape = RoundedCornerShape(24.dp),
            contentPadding = PaddingValues(18.dp)
        ) {
            Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Icon(painterResource(R.drawable.ic_talk), contentDescription = null, modifier = Modifier.size(48.dp))
                Text("AI와 대화하기", fontSize = 24.sp, fontWeight = FontWeight.Bold)
            }
        }
        OutlinedButton(
            onClick = { go("quiz") },
            modifier = Modifier.fillMaxWidth().heightIn(min = 68.dp),
            shape = RoundedCornerShape(18.dp),
            border = BorderStroke(1.5.dp, Green),
            contentPadding = PaddingValues(14.dp)
        ) {
            Icon(painterResource(R.drawable.ic_quiz), contentDescription = null, modifier = Modifier.size(28.dp))
            Spacer(Modifier.width(10.dp))
            Text("놀이하기", fontSize = 21.sp, fontWeight = FontWeight.Bold)
        }
        OutlinedButton(onClick = { go("sharing") }, modifier = Modifier.fillMaxWidth().heightIn(min = 56.dp)) {
            Text("보호자 연결 · 공유 설정")
        }
    }
}

@Composable
private fun QuizScreen(state: ScreenState, model: AppViewModel, toTalk: () -> Unit) {
    LoadWhenIdle(state) { if (!state.categoriesLoaded) model.loadCategories() }
    Screen {
        Heading("놀이")
        Text("하고 싶은 놀이를 골라 주세요. 언제든 그만할 수 있어요.")
        Status(state)
        Text("관심사 퀴즈", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
        state.categories.forEach { c ->
            Action(c.label, !state.pending) { model.startQuiz(c.code); toTalk() }
        }
        if (state.error != null && !state.categoriesLoaded) Action("다시 불러오기") { model.loadCategories() }
        HorizontalDivider()
        Text("추억 이야기", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
        Text("AI가 기억하는 이야기로 옛날 이야기를 나눠요.")
        Action("추억 이야기 나누기", !state.pending) { model.startRecall(); toTalk() }
    }
}

@Composable
private fun MemoriesScreen(state: ScreenState, model: AppViewModel) {
    var confirming by remember { mutableStateOf<Memory?>(null) }
    LoadWhenIdle(state) { model.loadMemories() }
    Screen {
        Heading("나의 기억")
        Text("도란도란이 기억하고 있는 이야기예요. 언제든 지울 수 있어요. 보호자에게는 보이지 않아요.")
        Status(state)
        if (state.memoriesLoaded && state.memories.isEmpty()) Text("아직 기억한 이야기가 없어요. 대화를 나누면 생겨요.")
        state.memories.forEach { memory ->
            HorizontalDivider()
            memory.topic?.let { Text(it, style = MaterialTheme.typography.titleLarge) }
            Text(memory.content)
            Text(memory.createdDay, style = MaterialTheme.typography.bodyMedium, color = Color(0xff52675c))
            TextButton(onClick = { model.clearError(); confirming = memory }, enabled = !state.pending,
                modifier = Modifier.heightIn(min = 48.dp)) { Text("지우기") }
        }
        if (state.error != null) Action("다시 불러오기", !state.pending) { model.loadMemories() }
    }
    confirming?.let { memory ->
        AlertDialog(
            onDismissRequest = { confirming = null },
            title = { Text("이 기억을 지울까요?") },
            text = { Text(memory.content) },
            confirmButton = {
                TextButton(onClick = { confirming = null; model.deleteMemory(memory.id) },
                    modifier = Modifier.heightIn(min = 48.dp)) { Text("지우기") }
            },
            dismissButton = {
                TextButton(onClick = { confirming = null }, modifier = Modifier.heightIn(min = 48.dp)) { Text("취소") }
            }
        )
    }
}

@Composable
private fun SharingScreen(state: ScreenState, model: AppViewModel) {
    LoadWhenIdle(state) { model.loadSharing() }
    var leaving by remember { mutableStateOf(false) }
    Screen {
        Heading("보호자 연결 · 공유")
        Text("보호자가 볼 수 있는 건 어르신이 허락한 항목의 하루 요약뿐이에요. 대화 원문과 기억은 보이지 않아요.")
        Status(state)

        Text("새 보호자 연결", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
        val invite = state.invite
        // 코드를 띄워 둔 동안 3초마다 목록을 확인해, 보호자가 코드를 넣으면 바로 공유 설정이 나타나게 한다
        LaunchedEffect(invite) {
            while (invite != null) {
                kotlinx.coroutines.delay(3_000)
                model.pollSharing()
            }
        }
        if (invite == null) {
            Action("연결 코드 만들기", !state.pending) { model.createInvite() }
        } else {
            Surface(color = Mint, shape = RoundedCornerShape(20.dp), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(invite.code.chunked(3).joinToString(" "), fontSize = 40.sp, fontWeight = FontWeight.Bold,
                        color = Green, modifier = Modifier.semantics { contentDescription = "연결 코드 ${invite.code}" })
                    Text("보호자 앱에 이 숫자를 입력하게 해 주세요. 30분 동안 한 번 쓸 수 있어요.", textAlign = TextAlign.Center)
                }
            }
            Text("보호자가 코드를 넣으면 아래에 저절로 나타나요.", style = MaterialTheme.typography.bodyMedium)
            OutlinedButton(onClick = { model.loadSharing() }, modifier = Modifier.heightIn(min = 48.dp)) {
                Text("목록 새로고침")
            }
        }

        if (state.error != null && !state.sharingLoaded) Action("다시 불러오기", !state.pending) { model.loadSharing() }
        val byLink = state.consents.groupBy { it.linkId }
        if (state.sharingLoaded && byLink.isEmpty()) Text("아직 연결된 보호자가 없어요.")
        byLink.forEach { (linkId, items) ->
            HorizontalDivider()
            Text("${items.first().guardianName} 님에게 공유", style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Bold)
            // 스위치를 켜는 순간 이 줄이 사라지면 아래 줄들이 올라가 다른 스위치를 잘못 누르게 되므로, 줄은 늘 남기고 글만 바꾼다
            val shared = items.count { it.granted }
            Text(if (shared == 0) "아직 공유하는 항목이 없어요. 보여 줄 항목을 켜 주세요." else "보호자에게 ${shared}개 항목을 보여 주고 있어요.",
                color = if (shared == 0) Color(0xff8a4b00) else Green, maxLines = 1)
            items.forEach { c ->
                Row(Modifier.fillMaxWidth().heightIn(min = 56.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(c.label)
                        if (c.category == "HEALTH") Text("건강 이야기는 민감한 정보예요. 신중히 정해 주세요.",
                            style = MaterialTheme.typography.bodyMedium, color = Color(0xff8a4b00))
                    }
                    Switch(checked = c.granted, enabled = !state.pending,
                        onCheckedChange = { model.setConsent(linkId, c.category, it) },
                        modifier = Modifier.semantics { contentDescription = "${c.label} 공유" })
                }
            }
            TextButton(onClick = { model.unlink(linkId) }, enabled = !state.pending,
                modifier = Modifier.heightIn(min = 48.dp)) { Text("이 보호자와 연결 끊기") }
        }

        HorizontalDivider()
        ServerAddressSetting(state, model)
        TextButton(onClick = { leaving = true }, modifier = Modifier.heightIn(min = 48.dp)) { Text("이 기기에서 나가기") }
    }
    if (leaving) {
        AlertDialog(
            onDismissRequest = { leaving = false },
            title = { Text("이 기기에서 나갈까요?") },
            text = { Text("어르신 계정은 이름만으로 만들어져서, 나가면 같은 계정으로 다시 들어올 수 없어요. 대화와 기억도 이 기기에서 다시 볼 수 없어요.") },
            confirmButton = { TextButton(onClick = { leaving = false; model.signOut() }) { Text("나가기") } },
            dismissButton = { TextButton(onClick = { leaving = false }) { Text("취소") } }
        )
    }
}

// ─────────────────────────── 보호자 ───────────────────────────
@Composable
private fun GuardianScreen(state: ScreenState, model: AppViewModel, open: () -> Unit) {
    var code by rememberSaveable { mutableStateOf("") }
    LoadWhenIdle(state) { model.loadElders() }
    Screen {
        Heading("보호자 모드")
        state.session?.let { Text("${it.name} 님으로 로그인했어요.") }
        Status(state)
        state.notice?.let { Text(it, Modifier.semantics { liveRegion = LiveRegionMode.Polite }, color = Green) }

        if (state.elders.isNotEmpty()) Text("연결된 어르신", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
        state.elders.forEach { link ->
            Action("${link.elderName} 님의 하루 보기", !state.pending) { model.selectElder(link); open() }
        }
        if (state.eldersLoaded && state.elders.isEmpty()) Text("아직 연결된 어르신이 없어요.")
        if (state.error != null && !state.eldersLoaded) Action("다시 불러오기", !state.pending) { model.loadElders() }

        HorizontalDivider()
        Text("어르신 연결하기", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
        Text("어르신 앱의 '보호자 연결 · 공유 설정'에서 만든 6자리 코드를 입력해 주세요.")
        OutlinedTextField(code, { code = it.filter(Char::isDigit).take(6) }, singleLine = true,
            label = { Text("연결 코드 6자리") }, modifier = Modifier.fillMaxWidth(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword))
        Action("연결하기", code.length == 6 && !state.pending) { model.join(code); code = "" }

        HorizontalDivider()
        ServerAddressSetting(state, model)
        OutlinedButton(onClick = { model.signOut() }, modifier = Modifier.heightIn(min = 48.dp)) { Text("로그아웃") }
    }
}

@Composable
private fun GuardianActivity(state: ScreenState, model: AppViewModel, back: () -> Unit) {
    val elder = state.selectedElder
    // 연결을 끊으면 선택된 어르신이 없어지므로 목록 화면으로 돌아간다 (지난 요약이 남아 보이지 않게)
    if (elder == null) {
        LaunchedEffect(Unit) { back() }
        return
    }
    var selected by rememberSaveable { mutableStateOf(LocalDate.now().toString()) }
    val today = LocalDate.now()
    val date = LocalDate.parse(selected).coerceAtMost(today)
    LoadWhenIdle(state, elder?.elderId to date) { model.loadDay(date) }
    val formatter = remember { DateTimeFormatter.ofPattern("yyyy년 M월 d일", Locale.KOREAN) }
    Screen {
        Heading("${elder?.elderName ?: "어르신"} 님의 하루")
        Surface(color = Mint, shape = RoundedCornerShape(24.dp), modifier = Modifier.fillMaxWidth()) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                TextButton(onClick = { selected = date.minusDays(1).toString() },
                    modifier = Modifier.sizeIn(minWidth = 48.dp, minHeight = 48.dp).semantics { contentDescription = "이전 날짜" }
                ) { Text("‹", fontSize = 26.sp) }
                Text(date.format(formatter), modifier = Modifier.weight(1f), textAlign = TextAlign.Center,
                    fontWeight = FontWeight.Bold)
                TextButton(enabled = date.isBefore(today), onClick = { selected = date.plusDays(1).toString() },
                    modifier = Modifier.sizeIn(minWidth = 48.dp, minHeight = 48.dp).semantics { contentDescription = "다음 날짜" }
                ) { Text("›", fontSize = 26.sp) }
            }
        }
        Status(state)
        if (state.error != null && state.report?.day != date) Action("다시 불러오기", !state.pending) { model.loadDay(date) }
        else OutlinedButton(onClick = { model.loadDay(date) }, enabled = !state.pending,
            modifier = Modifier.heightIn(min = 48.dp)) { Text("새로고침") }
        val report = state.report?.takeIf { it.day == date }
        if (report != null) {
            OutlinedCard(modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(20.dp),
                border = BorderStroke(1.dp, Color(0xffbfd7c9))) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(if (date == today) "오늘의 이야기" else "이날의 이야기", color = Green,
                        style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    if (report.items.isEmpty()) Text("어르신이 공유한 항목이 없어요. 어르신 앱의 '보호자 연결 · 공유'에서 허락한 항목만 여기에 보여요.")
                    report.items.forEach { item ->
                        Text(item.label, fontWeight = FontWeight.Bold)
                        Text(item.summary ?: "이날은 이야기가 없었어요.")
                    }
                    val hidden = report.hidden.filter { it != "PLAY" }.mapNotNull { CATEGORY_LABELS[it] }
                    if (hidden.isNotEmpty()) {
                        HorizontalDivider()
                        Text("공유하지 않은 항목: ${hidden.joinToString(", ")}", style = MaterialTheme.typography.bodyMedium)
                    }
                    Text("AI가 대화를 요약한 내용이에요. 의학적 판단이 아니에요.", style = MaterialTheme.typography.bodyMedium)
                }
            }
            Text(if (date == today) "오늘의 놀이" else "이날의 놀이", style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Bold)
            val play = report.play
            if (play == null) {
                Text("놀이 참여는 공유되지 않았어요.")
            } else {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    val recall = play.firstOrNull { it.kind == "RECALL" }
                    val quiz = play.firstOrNull { it.kind == "QUIZ" }
                    ActivityTile(Modifier.weight(1f), R.drawable.ic_talk, "추억 이야기", "${recall?.sessions ?: 0}번")
                    ActivityTile(Modifier.weight(1f), R.drawable.ic_quiz, "관심사 퀴즈",
                        "${quiz?.sessions ?: 0}번 · ${quiz?.quizCorrect ?: 0}/${quiz?.quizAnswered ?: 0} 정답")
                }
            }
        }
        if (elder != null) {
            HorizontalDivider()
            TextButton(onClick = { model.unlinkElder(elder) }, enabled = !state.pending,
                modifier = Modifier.heightIn(min = 48.dp)) { Text("이 어르신과 연결 끊기") }
        }
    }
}

@Composable
private fun ActivityTile(modifier: Modifier, icon: Int, label: String, value: String) {
    Surface(modifier = modifier, color = Mint, shape = RoundedCornerShape(16.dp)) {
        Column(Modifier.padding(12.dp), horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Icon(painterResource(icon), null, tint = Green)
            Text(label, textAlign = TextAlign.Center, color = Green)
            Text(value, textAlign = TextAlign.Center, color = Green, fontWeight = FontWeight.Bold)
        }
    }
}

// ─────────────────────────── 공통 ───────────────────────────
/**
 * 화면을 열 때 한 번 불러오기. 다른 요청(예: AI 답 기다리는 중)이 진행 중이면 그게 끝난 뒤에 불러온다.
 * (요청은 한 번에 하나만 처리하므로, 바로 부르면 조용히 무시되어 빈 화면이 남을 수 있음)
 */
@Composable
private fun LoadWhenIdle(state: ScreenState, key: Any? = Unit, load: () -> Unit) {
    var done by remember(key) { mutableStateOf(false) }
    LaunchedEffect(key, state.pending) {
        if (!done && !state.pending) {
            done = true
            load()
        }
    }
}

/** 서버 주소 바꾸기 (서버를 다시 켜서 주소가 바뀌었을 때). 로그인은 그대로 유지된다. */
@Composable
private fun ServerAddressSetting(state: ScreenState, model: AppViewModel) {
    var open by rememberSaveable { mutableStateOf(false) }
    var url by rememberSaveable { mutableStateOf(state.serverUrl) }
    var invalid by remember { mutableStateOf(false) }
    if (!open) {
        TextButton(onClick = { open = true; url = state.serverUrl }, modifier = Modifier.heightIn(min = 48.dp)) {
            Text("서버 주소 바꾸기")
        }
        return
    }
    Text("다른 서버(예: 시험용 내 컴퓨터 서버)를 쓸 때만 바꾸세요. 기본은 dorandoranchat.duckdns.org 예요.")
    OutlinedTextField(url, { url = it; invalid = false }, singleLine = true, isError = invalid,
        label = { Text("서버 주소") }, modifier = Modifier.fillMaxWidth(),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
    if (invalid) Text("주소를 확인해 주세요. 예: dorandoranchat.duckdns.org", color = MaterialTheme.colorScheme.error)
    Action("새 주소 저장", url.isNotBlank() && !state.pending) {
        if (model.changeServerUrl(url)) open = false else invalid = true
    }
    state.notice?.let { Text(it, color = Green) }
}

/** 안드로이드 13부터는 알림을 보여 주려면 앱이 직접 허락을 받아야 한다. 처음 한 번만 묻는다. */
@Composable
private fun AskNotificationPermissionOnce() {
    if (Build.VERSION.SDK_INT < 33) return
    val context = LocalContext.current
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    LaunchedEffect(Unit) {
        val prefs = context.getSharedPreferences("dorandoran-ui", Context.MODE_PRIVATE)
        val granted = context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
        if (!granted && !prefs.getBoolean("asked-notifications", false)) {
            prefs.edit().putBoolean("asked-notifications", true).apply()
            launcher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }
}
private fun NavHostController.open(route: String) {
    if (route == "home" && popBackStack("home", false)) return
    navigate(route) { launchSingleTop = true }
}

@Composable
fun Screen(scrollState: ScrollState = rememberScrollState(), content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(scrollState).padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp), content = content)
}

@Composable
fun Heading(text: String) {
    Text(text, modifier = Modifier.semantics { heading() },
        style = MaterialTheme.typography.headlineLarge, fontWeight = FontWeight.Bold)
}

@Composable
fun Action(label: String, enabled: Boolean = true, action: () -> Unit) {
    Button(action, enabled = enabled, modifier = Modifier.fillMaxWidth().heightIn(min = 56.dp)) {
        Text(label)
    }
}

@Composable
fun Status(state: ScreenState, waiting: String = "잠시만 기다려 주세요.") {
    if (state.pending) Text(waiting, Modifier.semantics { liveRegion = LiveRegionMode.Polite })
    state.error?.let {
        Text(it, Modifier.semantics { liveRegion = LiveRegionMode.Polite }, color = MaterialTheme.colorScheme.error)
    }
}
