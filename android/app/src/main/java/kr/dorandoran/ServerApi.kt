package kr.dorandoran

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.time.LocalDate

/*
 * 서버와 주고받는 곳은 이 파일 하나뿐이다. 주소·모양은 server/app/schemas.py (또는 서버의 /docs)와 같다.
 * 앱은 서버하고만 통신하고, LLM API 키는 앱에 없다 (서버에만 있음).
 */

// ── 서버가 돌려주는 모양 ──
data class Session(val role: Role, val userId: Long, val token: String, val name: String)
enum class Role { ELDER, GUARDIAN }

data class PlayView(
    val kind: String,               // RECALL | QUIZ
    val quizCategory: String?,
    val question: String?,          // 퀴즈: 지금 화면에 띄울 문제
    val answered: Int?,
    val correct: Int?,
    val total: Int?
)

data class TurnResult(val say: String, val ended: Boolean, val play: PlayView?)
data class Memory(val id: Long, val kind: String, val content: String, val topic: String?, val createdDay: String)
data class Category(val code: String, val label: String)
data class InviteCode(val code: String, val expiresAt: String)
data class Link(val linkId: Long, val elderId: Long, val elderName: String, val guardianId: Long, val guardianName: String)
data class Consent(val linkId: Long, val guardianName: String, val category: String, val label: String, val granted: Boolean)
data class PlayStat(val kind: String, val sessions: Int, val completed: Int, val quizAnswered: Int, val quizCorrect: Int)
data class DayItem(val category: String, val label: String, val summary: String?)
data class DayReport(val day: LocalDate, val items: List<DayItem>, val play: List<PlayStat>?, val hidden: List<String>)

// ── 실패 종류 (화면에서 안내 문구를 고르는 데 씀) ──
class SessionExpired : Exception()
class AccessDenied : Exception()
/** 서버에서 이미 끝난(30분 정리 등) 또는 없는 대화. 앱은 새 대화를 열고 다시 보낸다. */
class ConversationGone : Exception()
/** 서버가 사람에게 보여 줄 문장(detail)과 함께 거절한 경우: 입력 오류, 횟수 제한(429), 충돌(409) 등 */
class ServerMessage(val status: Int, override val message: String) : Exception(message)

/** 팀 공용 클라우드 서버 (Azure, server/DEPLOY.md). 앱을 처음 열면 이 주소가 들어가 있다. */
const val DEFAULT_SERVER_URL = "https://dorandoranchat.duckdns.org"

/**
 * 서버 주소 정리. https만 허용하고, 개발용으로 에뮬레이터(10.0.2.2)·같은 기기(localhost)만 http를 허용한다.
 * 맞지 않으면 null.
 */
fun normalizeServerUrl(input: String): String? {
    var raw = input.trim().trimEnd('/')
    if (raw.isEmpty()) return null
    if ("://" !in raw) raw = "https://$raw"          // 카톡으로 받은 "xxxx.trycloudflare.com"도 받기
    val uri = try { URI(raw) } catch (_: Exception) { return null }
    val host = uri.host ?: return null
    val local = host == "10.0.2.2" || host == "localhost" || host == "127.0.0.1"
    return when {
        uri.scheme == "https" -> raw
        uri.scheme == "http" && local -> raw
        else -> null
    }
}

class ServerApi(baseUrl: String, private var token: String? = null) {
    private val base = baseUrl.trimEnd('/')

    fun useToken(value: String?) { token = value }

    // ── 계정 ──
    suspend fun startAsElder(name: String): Session =
        session(call("POST", "/auth/elder", JSONObject().put("name", name)) as JSONObject, name)

    suspend fun guardianSignup(name: String, email: String, password: String): Session =
        session(call("POST", "/auth/signup", JSONObject().put("name", name).put("email", email)
            .put("password", password)) as JSONObject, name)

    suspend fun guardianLogin(email: String, password: String): Session =
        session(call("POST", "/auth/login", JSONObject().put("email", email).put("password", password)) as JSONObject,
            email.substringBefore('@'))

    suspend fun registerDevice(fcmToken: String) {
        call("POST", "/devices", JSONObject().put("fcm_token", fcmToken))
    }

    suspend fun deleteAccount() { call("DELETE", "/me") }

    // ── 대화·놀이 (어르신) ──
    /** 대화 시작: AI가 먼저 인사한다. 진행 중이던 대화가 있으면 서버가 정리하고 새로 연다. */
    suspend fun startConversation(): Pair<Long, String> {
        val o = call("POST", "/conversations") as JSONObject
        return o.getLong("conversation_id") to o.getString("say")
    }

    suspend fun say(conversationId: Long, text: String): TurnResult {
        val o = call("POST", "/conversations/$conversationId/turns", JSONObject().put("text", text)) as JSONObject
        return TurnResult(o.getString("say"), o.getBoolean("ended"), playOf(o))
    }

    suspend fun endConversation(conversationId: Long) { call("POST", "/conversations/$conversationId/end") }

    suspend fun startPlay(conversationId: Long, kind: String, quizCategory: String? = null): TurnResult {
        val body = JSONObject().put("kind", kind)
        if (quizCategory != null) body.put("quiz_category", quizCategory)
        val o = call("POST", "/conversations/$conversationId/play", body) as JSONObject
        return TurnResult(o.getString("say"), false, playOf(o))
    }

    suspend fun stopPlay(conversationId: Long): TurnResult {
        val o = call("POST", "/conversations/$conversationId/play/stop") as JSONObject
        return TurnResult(o.getString("say"), false, playOf(o))
    }

    suspend fun quizCategories(): List<Category> =
        (call("GET", "/quiz/categories") as JSONArray).objects { Category(it.getString("code"), it.getString("label")) }

    // ── 기억 (어르신 본인만) ──
    suspend fun memories(): List<Memory> = (call("GET", "/me/memories") as JSONArray).objects {
        Memory(it.getLong("id"), it.getString("kind"), it.getString("content"), it.optStringOrNull("topic"),
            it.getString("created_at").take(10))
    }

    suspend fun deleteMemory(id: Long) { call("DELETE", "/me/memories/$id") }

    // ── 보호자 연결·공유 동의 ──
    suspend fun createInviteCode(): InviteCode {
        val o = call("POST", "/me/invite-codes") as JSONObject
        return InviteCode(o.getString("code"), o.getString("expires_at"))
    }

    suspend fun joinWithCode(code: String): Link = linkOf(call("POST", "/links", JSONObject().put("code", code)) as JSONObject)

    suspend fun links(): List<Link> = (call("GET", "/links") as JSONArray).objects(::linkOf)

    suspend fun unlink(linkId: Long) { call("DELETE", "/links/$linkId") }

    suspend fun consents(): List<Consent> = (call("GET", "/me/consents") as JSONArray).objects {
        Consent(it.getLong("link_id"), it.getString("guardian_name"), it.getString("category"),
            it.getString("label"), it.getBoolean("granted"))
    }

    suspend fun setConsent(linkId: Long, category: String, granted: Boolean) {
        val one = JSONObject().put("link_id", linkId).put("category", category).put("granted", granted)
        call("PUT", "/me/consents", JSONArray().put(one))
    }

    // ── 보호자 화면 ──
    suspend fun day(elderId: Long, day: LocalDate): DayReport {
        val o = call("GET", "/elders/$elderId/days/$day") as JSONObject
        val play = if (o.isNull("play")) null else o.getJSONArray("play").objects {
            PlayStat(it.getString("kind"), it.getInt("sessions"), it.getInt("completed"),
                it.getInt("quiz_answered"), it.getInt("quiz_correct"))
        }
        return DayReport(
            day,
            o.getJSONArray("items").objects { DayItem(it.getString("category"), it.getString("label"), it.optStringOrNull("summary")) },
            play,
            o.getJSONArray("hidden_categories").let { a -> List(a.length()) { a.getString(it) } }
        )
    }

    // ── 공통 ──
    private fun session(o: JSONObject, name: String) =
        Session(Role.valueOf(o.getString("role")), o.getLong("user_id"), o.getString("token"), name)

    private fun linkOf(o: JSONObject) = Link(o.getLong("link_id"), o.getLong("elder_id"), o.getString("elder_name"),
        o.getLong("guardian_id"), o.getString("guardian_name"))

    private fun playOf(o: JSONObject): PlayView? {
        if (o.isNull("play")) return null
        val p = o.getJSONObject("play")
        return PlayView(p.getString("kind"), p.optStringOrNull("quiz_category"), p.optStringOrNull("question"),
            p.optIntOrNull("answered"), p.optIntOrNull("correct"), p.optIntOrNull("total"))
    }

    /** 요청 하나. 응답 본문(JSON 객체나 배열)을 돌려주고, 실패는 위의 예외로 바꾼다. */
    private suspend fun call(method: String, path: String, body: Any? = null): Any = withContext(Dispatchers.IO) {
        val connection = URL(base + path).openConnection() as HttpURLConnection
        try {
            connection.requestMethod = method
            connection.connectTimeout = 10_000
            connection.readTimeout = 45_000          // AI 답변은 몇 초~십몇 초 걸릴 수 있음
            connection.useCaches = false
            connection.setRequestProperty("Accept", "application/json")
            token?.let { connection.setRequestProperty("Authorization", "Bearer $it") }
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
            val text = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            when {
                status in 200..299 -> parse(text)
                // 토큰을 보냈는데 401 = 로그인 만료. 토큰 없이 401(로그인 실패 등)은 서버 문장을 그대로 보여 준다
                status == 401 && token != null -> throw SessionExpired()
                status == 403 -> throw AccessDenied()
                status == 410 -> throw ConversationGone()
                else -> throw ServerMessage(status, detailOf(text) ?: "처리하지 못했어요. 잠시 후 다시 시도해 주세요.")
            }
        } finally {
            connection.disconnect()
        }
    }

    private fun parse(text: String): Any {
        val t = text.trim()
        if (t.isEmpty()) return JSONObject()
        return if (t.startsWith("[")) JSONArray(t) else JSONObject(t)
    }
}

/** 서버 오류 응답의 detail. 문장이면 그대로, 입력 검사 실패(목록)면 null → 일반 안내 문구를 쓴다. */
internal fun detailOf(text: String): String? = try {
    val detail = JSONObject(text).opt("detail")
    (detail as? String)?.takeIf { it.isNotBlank() }
} catch (_: Exception) {
    null
}

private fun <T> JSONArray.objects(make: (JSONObject) -> T): List<T> = List(length()) { make(getJSONObject(it)) }
private fun JSONObject.optStringOrNull(key: String): String? = if (isNull(key)) null else optString(key)
private fun JSONObject.optIntOrNull(key: String): Int? = if (isNull(key)) null else optInt(key)
