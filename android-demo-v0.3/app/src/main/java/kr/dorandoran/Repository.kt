package kr.dorandoran

import android.content.SharedPreferences
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

data class Memory(val id: String, val title: String, val text: String)
data class Reply(val conversationId: String, val text: String, val summary: String? = null)
enum class Interest(val label: String) { Flowers("꽃"), Music("음악"), Food("음식") }
data class Question(val id: String, val interest: Interest, val text: String, val choices: List<String>, val correct: Int)
data class Feedback(val text: String)

interface ConversationRepository {
    suspend fun reply(text: String, conversationId: String?, recall: Boolean = false): Reply
    suspend fun memories(): List<Memory>
    suspend fun addMemory(title: String, text: String): Memory
    suspend fun updateMemory(memory: Memory): Memory
    suspend fun deleteMemory(id: String)
    suspend fun questions(): List<Question>
    suspend fun answer(question: Question, answer: String): Feedback
}

class AccessDenied : Exception()
class SessionExpired : Exception()

class MockRepository(
    private val savedInterests: Set<Interest> = setOf(Interest.Flowers, Interest.Music),
    private val memoryPreferences: SharedPreferences? = null
) : ConversationRepository {
    private val memoryLock = Mutex()
    private var saved = listOf(
        Memory("1", "봄날의 산책", "친구와 벚꽃이 핀 길을 걸었어요."),
        Memory("2", "가족과 만든 송편", "온 가족이 모여 반달 모양 송편을 빚었어요.")
    )

    override suspend fun reply(text: String, conversationId: String?, recall: Boolean): Reply {
        delay(450)
        val response = when {
            recall -> "그때 함께한 사람이나 그날의 풍경도 기억나세요?"
            "산책" in text -> "산책길에서 어떤 풍경이 가장 기억에 남으세요?"
            "노래" in text -> "어떤 노래가 생각나셨어요?"
            "가족" in text -> "가족과 함께 어떤 시간을 보내셨어요?"
            else -> "이야기를 들려주셔서 고마워요. 조금 더 들려주실래요?"
        }
        return Reply(conversationId ?: "demo-conversation", response, summarizeExchange(text, response))
    }

    override suspend fun memories(): List<Memory> {
        delay(250)
        return withContext(Dispatchers.IO) { memoryLock.withLock { readMemories() } }
    }

    override suspend fun addMemory(title: String, text: String): Memory {
        val memory = Memory(UUID.randomUUID().toString(), title.trim(), text.trim())
        require(memory.title.isNotEmpty() && memory.text.isNotEmpty())
        delay(350)
        changeMemories { listOf(memory) + it }
        return memory
    }

    override suspend fun updateMemory(memory: Memory): Memory {
        val updated = memory.copy(title = memory.title.trim(), text = memory.text.trim())
        require(updated.title.isNotEmpty() && updated.text.isNotEmpty())
        delay(350)
        changeMemories { memories ->
            check(memories.any { it.id == updated.id })
            memories.map { if (it.id == updated.id) updated else it }
        }
        return updated
    }

    override suspend fun deleteMemory(id: String) {
        delay(350)
        changeMemories { memories -> memories.filterNot { it.id == id } }
    }

    private fun readMemories(): List<Memory> {
        val stored = memoryPreferences?.getString("memories", null) ?: return saved
        val array = JSONArray(stored)
        return List(array.length()) { index ->
            val item = array.getJSONObject(index)
            Memory(item.getString("id"), item.getString("title"), item.getString("text"))
        }
    }

    private suspend fun changeMemories(change: (List<Memory>) -> List<Memory>) = withContext(Dispatchers.IO) {
        memoryLock.withLock {
            val updated = change(readMemories())
            val preferences = memoryPreferences
            if (preferences != null) {
                val encoded = JSONArray()
                updated.forEach {
                    encoded.put(JSONObject().put("id", it.id).put("title", it.title).put("text", it.text))
                }
                if (!preferences.edit().putString("memories", encoded.toString()).commit()) {
                    throw IllegalStateException("Could not save demo memories")
                }
            }
            saved = updated
        }
    }

    override suspend fun questions(): List<Question> {
        delay(300)
        return if (savedInterests.isEmpty()) QUESTION_BANK else QUESTION_BANK.filter { it.interest in savedInterests }
    }

    override suspend fun answer(question: Question, answer: String): Feedback {
        delay(250)
        return Feedback(if (question.choices[question.correct] == answer) "정답이에요!" else
            "괜찮아요! 정답은 ${question.choices[question.correct]}입니다.")
    }

    private companion object {
        val QUESTION_BANK = listOf(
            Question("q1", Interest.Flowers, "봄에 피는 꽃은 무엇일까요?",
                listOf("국화", "진달래", "코스모스", "해바라기"), 1),
            Question("q2", Interest.Music, "피아노는 무엇을 눌러 소리를 낼까요?",
                listOf("줄", "북채", "활", "건반"), 3),
            Question("q3", Interest.Food, "추석에 자주 먹는 떡은 무엇일까요?",
                listOf("송편", "가래떡", "절편", "백설기"), 0)
        )
    }
}

private fun summarizeExchange(text: String, reply: String): String {
    val boundary = Regex("[^.!?。！？]+[.!?。！？]*")
    fun sentences(value: String) = boundary.findAll(value.trim().replace(Regex("\\s+"), " ")).map { it.value.trim() }
    fun shorten(value: String, limit: Int): String {
        val length = value.codePointCount(0, value.length)
        return if (length <= limit) value
        else value.substring(0, value.offsetByCodePoints(0, limit)).trimEnd() + "…"
    }
    val story = sentences(text).take(2).joinToString(" ").ifEmpty { text.trim() }
    val answer = sentences(reply).lastOrNull() ?: reply
    return "어르신 이야기 · ${shorten(story, 100)}\n도란도란 답변 · ${shorten(answer, 85)}"
}
