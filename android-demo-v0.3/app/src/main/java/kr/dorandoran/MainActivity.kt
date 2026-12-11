@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package kr.dorandoran

import android.os.Bundle
import android.content.Intent
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.ui.semantics.contentDescription
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlinx.coroutines.delay
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.text.input.KeyboardType
import androidx.activity.compose.BackHandler
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import androidx.navigation.NavHostController
import androidx.navigation.compose.*

private val Green = Color(0xff0f6243)
private val Background = Color(0xfffbfefc)
private val Mint = Color(0xffe7f5ed)
private val Paper = Color(0xffffffff)
private val Ink = Color(0xff172b23)

class MainActivity : ComponentActivity() {
    private var openTalk by mutableIntStateOf(0)
    private val modelFactory = viewModelFactory {
        initializer {
            AppViewModel(MockRepository(memoryPreferences = getSharedPreferences("demo-memories", MODE_PRIVATE)))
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
                Dorandoran(openTalk = openTalk, model = viewModel(factory = modelFactory))
            }
        }
    }
}

@Composable
fun Dorandoran(openTalk: Int = 0, model: AppViewModel = viewModel()) {
    val state by model.state.collectAsStateWithLifecycle()
    val nav = rememberNavController()
    val current by nav.currentBackStackEntryAsState()
    val route = current?.destination?.route ?: "login"
    val seniorMode = route in setOf("home", "talk", "quiz", "memories")
    var handledTalk by remember { mutableIntStateOf(0) }
    val go: (String) -> Unit = {
        if (route != it) {
            model.clearError()
            nav.open(it)
        }
    }
    BackHandler(route == "home" || route == "guardian") {
        model.clearDemoLogin()
        nav.popBackStack("login", inclusive = false)
    }
    LaunchedEffect(openTalk, seniorMode) {
        if (seniorMode && openTalk > handledTalk) {
            handledTalk = openTalk
            go("talk")
        }
    }
    Scaffold(containerColor = Background, topBar = {
        TopAppBar(
            title = {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(painterResource(R.drawable.ic_talk), contentDescription = null, tint = Green)
                    Text("도란도란", color = Green, fontWeight = FontWeight.Bold)
                }
            },
            navigationIcon = {
                if (route != "login" && route != "guardian" && route != "guardian-activity") TextButton(onClick = {
                    if (route == "home") { model.clearDemoLogin(); nav.popBackStack("login", inclusive = false) }
                    else nav.popBackStack()
                }) { Text(if (route == "home") "역할 선택" else "‹ 뒤로") }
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
        NavHost(nav, startDestination = "login", modifier = Modifier.padding(padding).imePadding()) {
            composable("login") {
                Screen {
                    Heading("도란도란 시작하기")
                    Text("어떤 모드로 시작할까요?")
                    Action("어르신으로 시작") { go("senior-login") }
                    Action("보호자로 시작") { go("guardian-login") }
                    Text("전화번호로 시작해요. 시연 모드입니다.")
                }
            }
            composable("senior-login") {
                PhoneScreen("어르신 로그인", "본인 전화번호", "시연 로그인") { model.demoLogin(it, guardian = false); go("home") }
            }
            composable("guardian-login") {
                PhoneScreen("보호자 로그인", "보호자 본인 전화번호", "시연 로그인") { model.demoLogin(it, guardian = true); go("guardian") }
            }
            composable("home") {
                Screen {
                    Heading("안녕하세요!")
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
                        Text("관심사 퀴즈 풀기", fontSize = 21.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }
            composable("talk") { TalkScreen(state, model) }
            composable("memories") { MemoriesScreen(state, model) }
            composable("quiz") { QuizScreen(state, model) }
            composable("guardian") {
                PhoneScreen("보호자 모드", "어르신 전화번호", "시연 연결", state.demoLinkMessage,
                    onExit = { model.clearDemoLogin(); nav.popBackStack("login", inclusive = false) },
                    onSubmit = { if (model.linkDemoSenior(it)) go("guardian-activity") })
            }
            composable("guardian-activity") {
                Screen {
                    val report = state.guardianReport
                    if (report != null) {
                        GuardianActivity(report)
                    } else {
                        Heading("어르신의 하루")
                        Text("활동을 보려면 어르신을 연결해 주세요.")
                    }
                    OutlinedButton(
                        onClick = { nav.popBackStack() },
                        modifier = Modifier.fillMaxWidth().heightIn(min = 56.dp)
                    ) { Text("연결된 어르신 관리") }
                }
            }
        }
    }
}

@Composable
private fun PhoneScreen(
    title: String,
    label: String,
    submit: String,
    message: String? = null,
    onExit: (() -> Unit)? = null,
    onSubmit: (String) -> Unit
) {
    var phone by remember { mutableStateOf("") }
    var invalid by remember { mutableStateOf(false) }
    Screen {
        Heading(title)
        Text(if (onExit == null) "시연용 번호를 입력해 주세요. 인증 문자는 보내지 않아요."
            else "어르신 로그인에 사용한 시연 번호나 예시 번호 010-0000-0001을 입력해 주세요.")
        OutlinedTextField(phone, { phone = it; invalid = false }, label = { Text(label) },
            modifier = Modifier.fillMaxWidth(), singleLine = true, isError = invalid,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone))
        if (invalid) Text("010으로 시작하는 전화번호 11자리를 입력해 주세요.",
            color = MaterialTheme.colorScheme.error)
        Action(submit, phone.isNotBlank()) {
            val normalized = normalizeDemoPhone(phone)
            if (normalized == null) invalid = true else onSubmit(normalized)
        }
        message?.let { Text(it, Modifier.semantics { liveRegion = LiveRegionMode.Polite }) }
        if (onExit != null) {
            OutlinedButton(onClick = onExit, modifier = Modifier.heightIn(min = 48.dp)) { Text("역할 다시 선택") }
        }
    }
}

@Composable
private fun GuardianActivity(report: Map<LocalDate, SeniorDay>) {
    var today by remember { mutableStateOf(LocalDate.now()) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(30_000)
            today = LocalDate.now()
        }
    }
    var selectedDay by rememberSaveable { mutableStateOf<String?>(null) }
    val date = selectedDay?.let(LocalDate::parse)?.coerceAtMost(today) ?: today
    val day = report[date] ?: SeniorDay()
    val formatter = remember { DateTimeFormatter.ofPattern("yyyy년 M월 d일", Locale.KOREAN) }

    Heading("어르신의 하루")
    Surface(color = Mint, shape = RoundedCornerShape(24.dp), modifier = Modifier.fillMaxWidth()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(
                onClick = { selectedDay = date.minusDays(1).toString() },
                modifier = Modifier.sizeIn(minWidth = 48.dp, minHeight = 48.dp)
                    .semantics { contentDescription = "이전 날짜" }
            ) { Text("‹", fontSize = 26.sp) }
            Text(date.format(formatter), modifier = Modifier.weight(1f),
                textAlign = androidx.compose.ui.text.style.TextAlign.Center, fontWeight = FontWeight.Bold)
            TextButton(
                enabled = date.isBefore(today),
                onClick = {
                    val next = date.plusDays(1)
                    selectedDay = next.takeIf { it.isBefore(today) }?.toString()
                },
                modifier = Modifier.sizeIn(minWidth = 48.dp, minHeight = 48.dp)
                    .semantics { contentDescription = "다음 날짜" }
            ) { Text("›", fontSize = 26.sp) }
        }
    }

    OutlinedCard(modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(20.dp),
        border = BorderStroke(1.dp, Color(0xffbfd7c9))) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(painterResource(R.drawable.ic_talk), null, tint = Green)
                Text(if (date == today) "오늘의 이야기" else "이날의 이야기",
                    color = Green, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            }
            val summaries = day.sharedSummaries.values.sortedByDescending { it.talk.time }
            if (summaries.isEmpty()) {
                Text("공유된 대화 요약이 없어요.")
            } else {
                val time = DateTimeFormatter.ofPattern("a h:mm", Locale.KOREAN)
                summaries.forEach { summary ->
                    val label = if (summary.talk.recall) "추억 대화" else "일상 대화"
                    Text("$label · ${summary.talk.time.format(time)}", fontWeight = FontWeight.Bold)
                    Text(summary.text)
                }
                HorizontalDivider()
                Text("어르신이 공유에 동의한 대화의 요약입니다.")
            }
        }
    }

    val time = DateTimeFormatter.ofPattern("a h:mm", Locale.KOREAN)
    val answers = day.answers.values
    val correct = answers.count { it.correct }
    GuardianDetails("AI 대화 참여", if (day.talks.isEmpty()) emptyList() else listOf(
        "완료한 대화" to "${day.talks.size}회",
        "일상 대화" to "${day.talks.count { !it.recall }}회",
        "추억 대화" to "${day.talks.count { it.recall }}회",
        "마지막 대화" to day.talks.last().time.format(time)
    ), "이날 대화 기록이 없어요.")
    GuardianDetails("관심사 퀴즈", if (answers.isEmpty()) emptyList() else listOf(
        "응답한 문항" to "${answers.size}문제",
        "정답" to "${correct}문제",
        "오답" to "${answers.size - correct}문제"
    ) + answers.groupingBy { it.topic.label }.eachCount().map { (topic, count) -> topic to "${count}문제" },
        "이날 퀴즈 기록이 없어요.", "같은 문제를 여러 번 풀면 마지막 응답을 표시해요.")
}

@Composable
private fun GuardianDetails(title: String, rows: List<Pair<String, String>>, emptyText: String, note: String? = null) {
    OutlinedCard(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            if (rows.isEmpty()) Text(emptyText) else {
                if (note != null) Text(note)
                rows.forEach { (label, value) ->
                    HorizontalDivider()
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(label, Modifier.weight(1f))
                        Text(value, color = Green, fontWeight = FontWeight.Bold)
                    }
                }
            }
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

@Composable
private fun MemoriesScreen(state: ScreenState, model: AppViewModel) {
    var editingId by rememberSaveable { mutableStateOf<String?>(null) }
    var adding by rememberSaveable { mutableStateOf(false) }
    var confirmingId by rememberSaveable { mutableStateOf<String?>(null) }
    var retryDeleteId by rememberSaveable { mutableStateOf<String?>(null) }
    LaunchedEffect(editingId, adding, state.savedMemoryId) {
        if (state.savedMemoryId != null && (adding || editingId == state.savedMemoryId)) {
            adding = false
            editingId = null
            model.clearSavedMemory()
        }
    }
    LaunchedEffect(retryDeleteId, state.memories) {
        if (retryDeleteId != null && state.memories.none { it.id == retryDeleteId }) retryDeleteId = null
    }
    LaunchedEffect(state.pending, state.memoriesLoaded, state.error) {
        if (!state.pending && !state.memoriesLoaded && state.error == null) model.loadMemories()
    }
    Screen {
        Heading("나의 기억")
        Action("새 기억 추가", state.memoriesLoaded && !state.pending) {
            model.clearError()
            model.clearSavedMemory()
            adding = true
        }
        Text("도란도란이 기억하고 있는 이야기예요. 언제든 수정하거나 삭제할 수 있어요.")
        Status(state)
        if (state.memoriesLoaded && state.memories.isEmpty()) Text("저장된 기억이 없어요.")
        state.memories.forEach { memory ->
            HorizontalDivider()
            Text(memory.title, style = MaterialTheme.typography.titleLarge)
            Text(memory.text)
            OutlinedButton(onClick = {
                model.clearError()
                model.clearSavedMemory()
                editingId = memory.id
            }, enabled = !state.pending,
                modifier = Modifier.heightIn(min = 48.dp)) { Text("수정") }
            TextButton(onClick = { model.clearError(); confirmingId = memory.id }, enabled = !state.pending,
                modifier = Modifier.heightIn(min = 48.dp)) { Text("삭제") }
        }
        if (state.error != null && editingId == null && !adding) {
            val retryId = retryDeleteId
            Action(if (retryId == null) "목록 다시 불러오기" else "삭제 다시 시도", !state.pending) {
                if (retryId == null) model.loadMemories() else confirmingId = retryId
            }
        }
    }
    val editing = state.memories.firstOrNull { it.id == editingId }
    if (adding || editing != null) {
        var title by rememberSaveable(editing?.id) { mutableStateOf(editing?.title.orEmpty()) }
        var detail by rememberSaveable(editing?.id) { mutableStateOf(editing?.text.orEmpty()) }
        val close = { editingId = null; adding = false; model.clearError() }
        AlertDialog(
            onDismissRequest = { if (!state.pending) close() },
            title = { Text(if (adding) "새 기억 추가" else "기억 수정") },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    OutlinedTextField(title, { title = it }, label = { Text("제목") }, enabled = !state.pending,
                        modifier = Modifier.fillMaxWidth())
                    OutlinedTextField(detail, { detail = it }, label = { Text("내용") }, enabled = !state.pending,
                        modifier = Modifier.fillMaxWidth())
                    Status(state)
                }
            },
            confirmButton = {
                TextButton(enabled = !state.pending && title.isNotBlank() && detail.isNotBlank(),
                    modifier = Modifier.heightIn(min = 48.dp),
                    onClick = {
                        if (editing == null) model.addMemory(title, detail)
                        else model.updateMemory(editing.copy(title = title, text = detail))
                    }) {
                    Text(if (state.error == null) "저장" else "다시 저장")
                }
            },
            dismissButton = {
                TextButton(onClick = close, enabled = !state.pending, modifier = Modifier.heightIn(min = 48.dp)) {
                    Text("취소")
                }
            }
        )
    }
    val confirming = state.memories.firstOrNull { it.id == confirmingId }
    if (confirming != null) {
        AlertDialog(
            onDismissRequest = { confirmingId = null },
            title = { Text("이 기억을 삭제할까요?") },
            text = { Text(confirming.title) },
            confirmButton = {
                TextButton(onClick = {
                    confirmingId = null
                    retryDeleteId = confirming.id
                    model.deleteMemory(confirming)
                }, modifier = Modifier.heightIn(min = 48.dp)) { Text("삭제") }
            },
            dismissButton = {
                TextButton(onClick = { confirmingId = null }, modifier = Modifier.heightIn(min = 48.dp)) {
                    Text("취소")
                }
            }
        )
    }
}

@Composable
private fun QuizScreen(state: ScreenState, model: AppViewModel) {
    LaunchedEffect(state.pending, state.quizLoaded, state.error) {
        if (!state.pending && !state.quizLoaded && state.error == null) model.loadQuiz()
    }
    Screen {
        Heading("관심사 퀴즈")
        Status(state)
        val question = state.questions.getOrNull(state.questionIndex)
        if (question != null) {
            var selected by rememberSaveable(question.id) { mutableStateOf<String?>(null) }
            Text(question.interest.label)
            Text(question.text, style = MaterialTheme.typography.headlineSmall)
            question.choices.forEach { choice ->
                Action(choice, !state.pending && state.feedback == null) {
                    selected = choice
                    model.answer(question, choice)
                }
            }
            val retry = selected
            if (state.error != null && retry != null) {
                Action("다시 시도", !state.pending) { model.answer(question, retry) }
            }
            state.feedback?.let {
                Text(it.text, Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                Action("다음 문제") { model.nextQuestion() }
            }
        } else if (!state.pending) {
            if (state.error == null) Text(if (state.questions.isEmpty()) "준비된 문제가 없어요." else "퀴즈를 모두 풀었어요.")
            Action(if (state.questions.isEmpty()) "다시 불러오기" else "처음부터 풀기") { model.loadQuiz() }
        }
    }
}
