package kr.dorandoran

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeout
import org.json.JSONObject
import java.io.IOException
import java.time.LocalDate

/** 대화 화면의 말 한 줄 */
data class Message(val id: Long, val fromElder: Boolean, val text: String)

data class ScreenState(
    val pending: Boolean = false,
    val error: String? = null,
    val notice: String? = null,
    val serverUrl: String = "",
    val session: Session? = null,
    // 대화
    val conversationId: Long? = null,
    val messages: List<Message> = emptyList(),
    val play: PlayView? = null,
    val conversationEnded: Boolean = false,
    // 기억
    val memories: List<Memory> = emptyList(),
    val memoriesLoaded: Boolean = false,
    // 놀이 분야
    val categories: List<Category> = emptyList(),
    val categoriesLoaded: Boolean = false,
    // 어르신: 보호자 연결·공유 동의
    val invite: InviteCode? = null,
    val consents: List<Consent> = emptyList(),
    val sharingLoaded: Boolean = false,
    // 보호자
    val elders: List<Link> = emptyList(),
    val eldersLoaded: Boolean = false,
    val selectedElder: Link? = null,
    val report: DayReport? = null
)

/** 서버 주소와 로그인 정보를 폰에 보관하는 곳 (앱 전용 저장소, 다른 앱은 못 읽음) */
interface SessionStore {
    var serverUrl: String?
    var session: Session?
}

class AppViewModel(
    private val store: SessionStore,
    private val makeApi: (String, String?) -> ServerApi = { url, token -> ServerApi(url, token) }
) : ViewModel() {
    private val mutable = MutableStateFlow(ScreenState(serverUrl = store.serverUrl.orEmpty(), session = store.session))
    val state = mutable.asStateFlow()
    private var nextMessageId = 0L

    private fun api(): ServerApi = makeApi(mutable.value.serverUrl, mutable.value.session?.token)

    // ── 공통: 요청 하나 실행 (중복 누름 방지, 시간 제한, 오류 안내) ──
    private fun request(work: suspend () -> Unit) {
        if (mutable.value.pending) return
        mutable.update { it.copy(pending = true, error = null, notice = null) }
        viewModelScope.launch {
            try {
                withTimeout(50_000) { work() }
            } catch (_: TimeoutCancellationException) {
                fail("응답이 늦어지고 있어요. 다시 시도해 주세요.")
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: SessionExpired) {
                store.session = null
                mutable.update { ScreenState(serverUrl = it.serverUrl, error = "로그인이 만료됐어요. 다시 로그인해 주세요.") }
            } catch (_: AccessDenied) {
                fail("이 정보에 접근할 권한이 없어요.")
            } catch (e: ServerMessage) {
                fail(e.message)
            } catch (_: IOException) {
                fail("서버에 연결하지 못했어요. 인터넷과 서버 주소를 확인해 주세요.")
            } catch (_: Exception) {
                fail("처리하지 못했어요. 잠시 후 다시 시도해 주세요.")
            } finally {
                mutable.update { it.copy(pending = false) }
            }
        }
    }

    private fun fail(message: String) = mutable.update { it.copy(error = message) }
    fun clearError() = mutable.update { it.copy(error = null, notice = null) }

    // ── 서버 주소 ──
    /** 맞는 주소면 저장하고 true. https만 (에뮬레이터 10.0.2.2·localhost는 개발용 http 허용) */
    fun setServerUrl(input: String): Boolean {
        val url = normalizeServerUrl(input) ?: return false
        if (url != mutable.value.serverUrl) {
            // 다른 서버의 계정은 이 서버에 없으므로 로그인도 새로 해야 한다
            store.session = null
            mutable.update { ScreenState(serverUrl = url) }
        }
        store.serverUrl = url
        return true
    }

    // ── 로그인 ──
    private fun signedIn(session: Session) {
        store.session = session
        mutable.update { ScreenState(serverUrl = it.serverUrl, session = session) }
    }

    fun startAsElder(name: String) = request { signedIn(api().startAsElder(name.trim())) }
    fun guardianLogin(email: String, password: String) =
        request { signedIn(api().guardianLogin(email.trim(), password)) }
    fun guardianSignup(name: String, email: String, password: String) =
        request { signedIn(api().guardianSignup(name.trim(), email.trim(), password)) }

    /**
     * 로그인한 채로 서버 주소만 바꾸기 (무료 터널은 서버를 켤 때마다 주소가 바뀜).
     * 같은 서버면 로그인이 그대로 이어지고, 다른 서버라 토큰이 안 맞으면 다시 로그인 화면으로 간다.
     */
    fun changeServerUrl(input: String): Boolean {
        val url = normalizeServerUrl(input) ?: return false
        store.serverUrl = url
        mutable.update {
            it.copy(serverUrl = url, conversationId = null, messages = emptyList(), play = null, conversationEnded = false,
                memoriesLoaded = false, categoriesLoaded = false, sharingLoaded = false, eldersLoaded = false, report = null)
        }
        request {
            api().links()                                  // 로그인이 이 서버에서도 통하는지 확인 (안 통하면 SessionExpired)
            mutable.update { it.copy(notice = "서버 주소를 바꿨어요.") }
        }
        return true
    }

    /** 이 기기에서 나가기. 어르신 계정은 이름만으로 만들어져 다시 들어올 방법이 없으므로 화면에서 한 번 더 확인한다. */
    fun signOut() {
        store.session = null
        mutable.update { ScreenState(serverUrl = it.serverUrl) }
    }

    /** 푸시 알림을 받을 기기 등록 (Firebase 설정이 있을 때만 불림). 실패해도 화면엔 알리지 않는다. */
    fun registerDevice(fcmToken: String) {
        if (mutable.value.session == null) return
        viewModelScope.launch { runCatching { api().registerDevice(fcmToken) } }
    }

    // ── 대화 ──
    private fun addMessage(fromElder: Boolean, text: String) {
        if (text.isBlank()) return
        mutable.update { it.copy(messages = it.messages + Message(++nextMessageId, fromElder, text)) }
    }

    private suspend fun ensureConversation(): Long {
        mutable.value.conversationId?.let { if (!mutable.value.conversationEnded) return it }
        val (id, greeting) = api().startConversation()
        mutable.update { it.copy(conversationId = id, messages = emptyList(), play = null, conversationEnded = false) }
        addMessage(false, greeting)
        return id
    }

    /**
     * 진행 중인 대화에서 일하기. 서버가 그 대화를 이미 끝냈으면(30분 동안 말이 없어 정리됨, 서버가 바뀜)
     * 새 대화를 열고 한 번만 다시 한다. 어르신은 오류를 보지 않고 그냥 이어서 이야기하게 된다.
     */
    private suspend fun <T> inConversation(work: suspend (Long) -> T): T {
        val id = ensureConversation()
        return try {
            work(id)
        } catch (e: Exception) {
            if (e !is ConversationGone && !(e is ServerMessage && e.status == 404)) throw e
            mutable.update { it.copy(conversationEnded = true, play = null) }
            work(ensureConversation())
        }
    }

    /** 대화 화면을 열 때: 진행 중인 대화가 없으면 새로 시작 (AI가 먼저 인사) */
    fun openTalk() {
        val s = mutable.value
        if (s.conversationId == null || s.conversationEnded) request { ensureConversation() }
    }

    fun send(text: String) {
        val said = text.trim()
        if (said.isEmpty()) return
        request {
            val out = inConversation { id -> api().say(id, said) }
            addMessage(true, said)
            addMessage(false, out.say)
            mutable.update { it.copy(play = out.play, conversationEnded = out.ended) }
        }
    }

    /** 대화 끝내기: 서버가 하루 요약을 만들고, 보호자에겐 동의한 항목만 보인다 */
    fun endTalk() {
        val id = mutable.value.conversationId ?: return
        if (mutable.value.conversationEnded) return
        request {
            try {
                api().endConversation(id)
            } catch (_: ConversationGone) { /* 서버가 이미 끝냈음: 그대로 끝난 것으로 표시 */ }
            mutable.update { it.copy(conversationEnded = true, play = null) }
        }
    }

    fun startQuiz(category: String) = request {
        val out = inConversation { id -> api().startPlay(id, "QUIZ", category) }
        addMessage(false, out.say)
        mutable.update { it.copy(play = out.play) }
    }

    /** 회상 놀이: 서버가 저장된 기억 중 하나로 시작 (기억이 없으면 서버가 안내 문장으로 거절) */
    fun startRecall() = request {
        val out = inConversation { id -> api().startPlay(id, "RECALL") }
        addMessage(false, out.say)
        mutable.update { it.copy(play = out.play) }
    }

    fun stopPlay() {
        val id = mutable.value.conversationId ?: return
        request {
            try {
                addMessage(false, api().stopPlay(id).say)
            } catch (_: ConversationGone) {
                mutable.update { it.copy(conversationEnded = true) }
            }
            mutable.update { it.copy(play = null) }
        }
    }

    fun loadCategories() = request {
        val list = api().quizCategories()
        mutable.update { it.copy(categories = list, categoriesLoaded = true) }
    }

    // ── 기억 ──
    fun loadMemories() = request {
        val list = api().memories()
        mutable.update { it.copy(memories = list, memoriesLoaded = true) }
    }

    fun deleteMemory(id: Long) = request {
        api().deleteMemory(id)
        mutable.update { s -> s.copy(memories = s.memories.filterNot { it.id == id }) }
    }

    // ── 어르신: 보호자 연결·공유 동의 ──
    fun loadSharing() = request {
        val consents = api().consents()
        mutable.update { it.copy(consents = consents, sharingLoaded = true) }
    }

    /** 연결 코드를 띄워 둔 동안 화면이 몇 초마다 부른다. 버튼을 막거나 오류를 띄우지 않고 조용히 목록만 맞춘다.
     *  새 보호자가 생기면 코드는 쓰인 것이므로 지우고, 공유할 항목을 고르라고 안내한다. */
    fun pollSharing() {
        if (mutable.value.pending) return
        viewModelScope.launch {
            val consents = try { api().consents() } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) { return@launch }
            mutable.update { s ->
                if (s.pending) return@update s
                val known = s.consents.map { it.linkId }.toSet()
                val added = consents.firstOrNull { it.linkId !in known }
                if (added == null) s.copy(consents = consents, sharingLoaded = true)
                else s.copy(consents = consents, sharingLoaded = true, invite = null,
                    notice = "${added.guardianName} 님과 연결됐어요. 아래에서 보호자에게 보여 줄 항목을 켜 주세요.")
            }
        }
    }

    fun createInvite() = request {
        val code = api().createInviteCode()
        mutable.update { it.copy(invite = code) }
    }

    fun setConsent(linkId: Long, category: String, granted: Boolean) = request {
        api().setConsent(linkId, category, granted)
        mutable.update { s ->
            s.copy(consents = s.consents.map {
                if (it.linkId == linkId && it.category == category) it.copy(granted = granted) else it
            })
        }
    }

    fun unlink(linkId: Long) = request {
        api().unlink(linkId)
        mutable.update { s -> s.copy(consents = s.consents.filterNot { it.linkId == linkId }) }
    }

    // ── 보호자 ──
    fun loadElders() = request {
        val links = api().links()
        mutable.update { it.copy(elders = links, eldersLoaded = true) }
    }

    fun join(code: String) = request {
        val link = api().joinWithCode(code.trim())
        mutable.update { s ->
            s.copy(elders = s.elders.filterNot { it.linkId == link.linkId } + link,
                notice = "${link.elderName} 님과 연결됐어요. 어르신이 공유를 허락한 항목만 보여요.")
        }
    }

    fun selectElder(link: Link) = mutable.update { it.copy(selectedElder = link, report = null) }

    fun loadDay(day: LocalDate) {
        val elder = mutable.value.selectedElder ?: return
        request {
            val report = api().day(elder.elderId, day)
            mutable.update { it.copy(report = report) }
        }
    }

    fun unlinkElder(link: Link) = request {
        api().unlink(link.linkId)
        mutable.update { s ->
            s.copy(elders = s.elders.filterNot { it.linkId == link.linkId }, selectedElder = null, report = null,
                notice = "${link.elderName} 님과 연결을 끊었어요.")
        }
    }
}

/** SharedPreferences에 보관 (MainActivity에서 연결). 세션은 JSON 한 줄로 저장한다. */
class PreferencesSessionStore(private val prefs: android.content.SharedPreferences) : SessionStore {
    init {
        // 클라우드 서버로 옮기기 전 버전에서 저장한 임시 터널 주소(trycloudflare)는 이미 꺼진 주소라 한 번만 지운다.
        // 그 서버의 로그인도 클라우드 서버에서는 통하지 않으므로 함께 지운다. 이후 직접 넣은 주소는 건드리지 않는다.
        if (!prefs.getBoolean("cloud-default-v1", false)) {
            val edit = prefs.edit().putBoolean("cloud-default-v1", true)
            if (prefs.getString("server-url", null)?.contains(".trycloudflare.com") == true) edit.remove("server-url").remove("session")
            edit.apply()
        }
    }

    override var serverUrl: String?
        get() = prefs.getString("server-url", null) ?: DEFAULT_SERVER_URL
        set(value) { prefs.edit().putString("server-url", value).apply() }

    override var session: Session?
        get() = prefs.getString("session", null)?.let { decodeSession(it) }
        set(value) { prefs.edit().putString("session", value?.let(::encodeSession)).apply() }
}

internal fun encodeSession(s: Session): String = JSONObject()
    .put("role", s.role.name).put("user_id", s.userId).put("token", s.token).put("name", s.name).toString()

internal fun decodeSession(text: String): Session? = try {
    val o = JSONObject(text)
    Session(Role.valueOf(o.getString("role")), o.getLong("user_id"), o.getString("token"), o.getString("name"))
} catch (_: Exception) {
    null
}
