package kr.dorandoran

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.os.Handler
import android.os.Looper
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.Alignment
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import java.util.Locale

@Composable
fun TalkScreen(state: ScreenState, model: AppViewModel) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    var draft by remember { mutableStateOf("") }
    var submitted by remember { mutableStateOf(false) }
    var previousCount by remember { mutableIntStateOf(state.turns.size) }
    var micDenied by remember { mutableStateOf(false) }
    var recall by rememberSaveable { mutableStateOf(false) }
    var confirmShare by remember { mutableStateOf<Turn?>(null) }
    val scroll = rememberScrollState()
    val turnCount = state.turns.size
    LaunchedEffect(turnCount) {
        if (turnCount > 0) scroll.scrollTo(scroll.maxValue)
    }
    val onSpeech by rememberUpdatedState<(String) -> Unit> { text ->
        draft = text
        submitted = true
        model.send(text, recall)
    }
    val voice = remember(context) { KoreanVoice(context) { onSpeech(it) } }

    DisposableEffect(owner, voice) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_PAUSE) voice.stop()
        }
        owner.lifecycle.addObserver(observer)
        onDispose {
            owner.lifecycle.removeObserver(observer)
            voice.close()
        }
    }

    LaunchedEffect(state.turns.size, state.error) {
        if (submitted && state.turns.size > previousCount) {
            draft = ""
            submitted = false
            if (owner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) {
                voice.speak(state.turns.last().reply)
            }
        }
        if (state.error != null) submitted = false
        previousCount = state.turns.size
    }

    val microphone = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        micDenied = !granted
        if (granted && owner.lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)) voice.listen()
    }
    Screen(scrollState = scroll) {
        Heading("AI 대화")
        FilterChip(selected = recall, onClick = { recall = !recall },
            enabled = !state.pending && !voice.listening,
            label = { Text(if (recall) "일상 대화로 돌아가기" else "추억 이야기 나누기") }, modifier = Modifier.heightIn(min = 48.dp))
        Text(if (recall) "어릴 때 즐겨 듣던 노래나 기억나는 일을 말씀해 주세요."
            else "오늘은 어떤 하루를 보내셨어요?")
        Text("시연 모드 · 예시 답변")
        state.turns.forEach { turn ->
            ConversationBubble("나", turn.input, own = true)
            ConversationBubble("도란도란", turn.reply, own = false)
            if (turn.summary != null) {
                TextButton(
                    onClick = { if (turn.shared) model.setTurnSharing(turn.id, false) else confirmShare = turn },
                    modifier = Modifier.heightIn(min = 48.dp)
                ) { Text(if (turn.shared) "이 요약 공유 취소" else "이 대화 요약 공유") }
            }
        }
        Text("마이크는 말씀을 글로 바꾸는 데 사용해요. 글로 입력해도 괜찮아요.")
        Action(if (voice.listening) "말하기 중지" else "말하기 시작", !state.pending) {
            if (voice.listening) voice.stop()
            else if (context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                micDenied = false
                voice.listen()
            } else microphone.launch(Manifest.permission.RECORD_AUDIO)
        }
        if (micDenied) {
            Text("마이크 권한이 꺼져 있어요. 글로 입력하거나 앱 설정에서 권한을 켤 수 있어요.")
            Action("앱 설정 열기") {
                context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${context.packageName}")))
            }
        }
        voice.message?.let { Text(it, Modifier.semantics { liveRegion = LiveRegionMode.Polite }) }
        OutlinedTextField(draft, { draft = it }, enabled = !state.pending,
            label = { Text("하고 싶은 이야기") }, modifier = Modifier.fillMaxWidth())
        Action(if (state.error == null) "이야기 보내기" else "다시 보내기", draft.isNotBlank() && !state.pending) {
            voice.stop()
            submitted = true
            model.send(draft, recall)
        }
        Status(state, "답변을 기다리고 있어요.")
        state.turns.lastOrNull()?.let { turn ->
            OutlinedButton(onClick = { if (voice.speaking) voice.stop() else voice.speak(turn.reply) },
                modifier = Modifier.heightIn(min = 48.dp)) {
                Text(if (voice.speaking) "읽기 중지" else "답변 다시 듣기")
            }
        }
    }
    confirmShare?.let { turn ->
        AlertDialog(
            onDismissRequest = { confirmShare = null },
            title = { Text("이 요약을 보호자와 나눌까요?") },
            text = { Text(turn.summary.orEmpty()) },
            confirmButton = {
                TextButton(onClick = {
                    model.setTurnSharing(turn.id, true)
                    confirmShare = null
                }) { Text("공유하기") }
            },
            dismissButton = { TextButton(onClick = { confirmShare = null }) { Text("취소") } }
        )
    }
}

@Composable
private fun ConversationBubble(speaker: String, message: String, own: Boolean) {
    BoxWithConstraints(
        modifier = Modifier.fillMaxWidth(),
        contentAlignment = if (own) Alignment.CenterEnd else Alignment.CenterStart
    ) {
        Surface(
            modifier = Modifier.widthIn(max = maxWidth * 0.88f),
            shape = RoundedCornerShape(18.dp),
            color = if (own) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceVariant
        ) {
            Column(Modifier.padding(horizontal = 14.dp, vertical = 10.dp)) {
                Text(speaker, fontWeight = FontWeight.Bold)
                Text(message, modifier = if (own) Modifier else Modifier.semantics { liveRegion = LiveRegionMode.Polite })
            }
        }
    }
}

private class KoreanVoice(private val context: Context, private val onResult: (String) -> Unit) {
    var listening by mutableStateOf(false)
        private set
    var speaking by mutableStateOf(false)
        private set
    var message by mutableStateOf<String?>(null)
        private set
    private var recognizer: SpeechRecognizer? = null
    private var ready = false
    private var closed = false
    private var activeUtterance = 0
    private val main = Handler(Looper.getMainLooper())
    private val tts: TextToSpeech = initializeTts()

    private fun initializeTts(): TextToSpeech = TextToSpeech(context) { result ->
        main.post {
            if (!closed) {
                ready = result == TextToSpeech.SUCCESS && tts.setLanguage(Locale.KOREAN) >= TextToSpeech.LANG_AVAILABLE
            }
        }
    }

    init {
        tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) = Unit
            override fun onDone(utteranceId: String?) = finishSpeaking(utteranceId, false)
            @Suppress("OVERRIDE_DEPRECATION")
            override fun onError(utteranceId: String?) = finishSpeaking(utteranceId, true)
        })
    }

    private fun finishSpeaking(id: String?, failed: Boolean) {
        main.post {
            if (!closed && id == activeUtterance.toString()) {
                speaking = false
                if (failed) message = "읽어 드리지 못했어요. 화면에서 답변을 확인해 주세요."
            }
        }
    }

    fun listen() {
        stop()
        if (!SpeechRecognizer.isRecognitionAvailable(context)) {
            message = "이 기기에서 음성 인식을 사용할 수 없어요. 글로 입력해 주세요."
            return
        }
        try {
            val session = SpeechRecognizer.createSpeechRecognizer(context)
            recognizer = session
            session.setRecognitionListener(object : RecognitionListener {
                override fun onResults(results: Bundle?) {
                    if (recognizer !== session) return
                    val text = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()
                    stop()
                    if (text.isNullOrBlank()) message = "말씀을 듣지 못했어요. 다시 말씀해 주세요."
                    else onResult(text)
                }

                override fun onError(error: Int) {
                    if (recognizer !== session) return
                    stop()
                    message = when (error) {
                        SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "마이크 권한을 확인해 주세요."
                        SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT ->
                            "연결을 확인하거나 글로 입력해 주세요."
                        else -> "말씀을 듣지 못했어요. 다시 말씀하시거나 글로 입력해 주세요."
                    }
                }
                override fun onReadyForSpeech(params: Bundle?) = Unit
                override fun onBeginningOfSpeech() = Unit
                override fun onRmsChanged(rmsdB: Float) = Unit
                override fun onBufferReceived(buffer: ByteArray?) = Unit
                override fun onEndOfSpeech() = Unit
                override fun onPartialResults(partialResults: Bundle?) = Unit
                override fun onEvent(eventType: Int, params: Bundle?) = Unit
            })
            listening = true
            message = "듣고 있어요."
            session.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ko-KR"))
        } catch (_: RuntimeException) {
            stop()
            message = "마이크를 시작하지 못했어요. 다시 시도하거나 글로 입력해 주세요."
        }
    }

    fun speak(text: String) {
        stop()
        if (!ready) {
            message = "한국어 읽기 기능을 사용할 수 없어요. 화면에서 답변을 확인해 주세요."
            return
        }
        speaking = tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, activeUtterance.toString()) == TextToSpeech.SUCCESS
        if (!speaking) message = "답변을 읽지 못했어요. 다시 듣기를 눌러 주세요."
    }

    fun stop() {
        val session = recognizer
        recognizer = null
        session?.cancel()
        session?.destroy()
        activeUtterance++
        tts.stop()
        listening = false
        speaking = false
        message = null
    }

    fun close() {
        closed = true
        stop()
        tts.shutdown()
    }
}
