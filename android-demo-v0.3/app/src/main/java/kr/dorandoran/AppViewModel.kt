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
import java.io.IOException
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime

private const val DEMO_SENIOR_PHONE = "01000000001"

internal fun normalizeDemoPhone(input: String): String? =
    input.trim().replace(Regex("[ -]"), "").takeIf { Regex("010[0-9]{8}").matches(it) }

data class TalkActivity(val time: LocalTime, val recall: Boolean)
data class QuizActivity(val topic: Interest, val correct: Boolean)
data class SharedSummary(val talk: TalkActivity, val text: String)

data class SeniorDay(
    val talks: List<TalkActivity> = emptyList(),
    val answers: Map<String, QuizActivity> = emptyMap(),
    val sharedSummaries: Map<Long, SharedSummary> = emptyMap()
) {
    internal fun withConsent(turn: Turn, share: Boolean): SeniorDay {
        val text = turn.summary ?: return this
        return copy(sharedSummaries = if (share) sharedSummaries + (turn.id to SharedSummary(turn.activity, text))
            else sharedSummaries - turn.id)
    }
}

data class Turn(
    val id: Long,
    val date: LocalDate,
    val input: String,
    val reply: String,
    val summary: String?,
    val activity: TalkActivity,
    val shared: Boolean = false
)
data class ScreenState(
    val pending: Boolean = false,
    val error: String? = null,
    val turns: List<Turn> = emptyList(),
    val conversationId: String? = null,
    val memories: List<Memory> = emptyList(),
    val memoriesLoaded: Boolean = false,
    val savedMemoryId: String? = null,
    val questions: List<Question> = emptyList(),
    val quizLoaded: Boolean = false,
    val questionIndex: Int = 0,
    val feedback: Feedback? = null,
    val demoLinkMessage: String? = null,
    val guardianReport: Map<LocalDate, SeniorDay>? = null
)

class AppViewModel(
    private val repository: ConversationRepository = MockRepository()
) : ViewModel() {
    private val mutable = MutableStateFlow(ScreenState())
    val state = mutable.asStateFlow()
    private var guardianPhone: String? = null
    private var demoSeniorPhone: String? = null
    private var linkedSeniorPhone: String? = null
    private val reports = mutableMapOf<String, Map<LocalDate, SeniorDay>>()
    private var nextTurnId = 0L

    fun demoLogin(phone: String, guardian: Boolean) {
        val changedSenior = !guardian && demoSeniorPhone != phone
        if (guardian) guardianPhone = phone else demoSeniorPhone = phone
        linkedSeniorPhone = null
        mutable.update {
            val session = if (changedSenior) it.copy(turns = emptyList(), conversationId = null,
                questions = emptyList(), quizLoaded = false, questionIndex = 0, feedback = null) else it
            session.copy(demoLinkMessage = null, guardianReport = null)
        }
    }

    fun clearDemoLogin() {
        guardianPhone = null
        linkedSeniorPhone = null
        mutable.update { it.copy(demoLinkMessage = null, guardianReport = null) }
    }

    fun linkDemoSenior(phone: String): Boolean {
        val own = guardianPhone ?: return false
        val message = when {
            phone == own -> "보호자 본인 번호와 다른 어르신 번호를 입력해 주세요."
            phone == DEMO_SENIOR_PHONE || phone == demoSeniorPhone -> "시연용 어르신과 연결됐어요."
            else -> "시연용 번호를 찾지 못했어요. 어르신 로그인에 사용한 시연 번호나 예시 번호를 입력해 주세요."
        }
        linkedSeniorPhone = phone.takeIf { it != own && (it == DEMO_SENIOR_PHONE || it == demoSeniorPhone) }
        val report = linkedSeniorPhone?.let { reports[it].orEmpty() }
        mutable.update { it.copy(demoLinkMessage = message, guardianReport = report) }
        return report != null
    }

    private fun updateDay(phone: String, date: LocalDate, change: (SeniorDay) -> SeniorDay) {
        val previous = reports[phone].orEmpty()
        val updated = previous + (date to change(previous[date] ?: SeniorDay()))
        reports[phone] = updated
        if (phone == linkedSeniorPhone) mutable.update { it.copy(guardianReport = updated) }
    }

    fun setTurnSharing(id: Long, share: Boolean) {
        if (guardianPhone != null) return
        val owner = demoSeniorPhone ?: return
        val turn = mutable.value.turns.firstOrNull { it.id == id && it.summary != null } ?: return
        updateDay(owner, turn.date) { it.withConsent(turn, share) }
        mutable.update { state -> state.copy(turns = state.turns.map { if (it.id == id) it.copy(shared = share) else it }) }
    }

    private fun request(work: suspend () -> Unit) {
        if (mutable.value.pending) return
        mutable.update { it.copy(pending = true, error = null) }
        viewModelScope.launch {
            try {
                withTimeout(10_000) { work() }
            } catch (_: TimeoutCancellationException) {
                fail("응답이 늦어지고 있어요. 다시 시도해 주세요.")
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: SessionExpired) {
                fail("로그인 시간이 만료됐어요. 다시 로그인해야 해요.")
            } catch (_: AccessDenied) {
                fail("이 정보에 접근할 권한이 없어요.")
            } catch (_: IOException) {
                fail("네트워크 연결을 확인한 뒤 다시 시도해 주세요.")
            } catch (_: Exception) {
                fail("처리하지 못했어요. 잠시 후 다시 시도해 주세요.")
            } finally {
                mutable.update { it.copy(pending = false) }
            }
        }
    }

    private fun fail(message: String) = mutable.update { it.copy(error = message) }

    fun clearError() = mutable.update { it.copy(error = null) }

    fun send(text: String, recall: Boolean) {
        if (text.isBlank()) return
        request {
            val owner = demoSeniorPhone ?: return@request
            val started = LocalDateTime.now()
            val reply = repository.reply(text.trim(), mutable.value.conversationId, recall)
            val turn = Turn(++nextTurnId, started.toLocalDate(), text.trim(), reply.text, reply.summary,
                TalkActivity(started.toLocalTime(), recall))
            if (owner == demoSeniorPhone) {
                mutable.update { it.copy(turns = it.turns + turn, conversationId = reply.conversationId) }
            }
            updateDay(owner, turn.date) { it.copy(talks = it.talks + turn.activity) }
        }
    }

    fun loadMemories() = request {
        val memories = repository.memories()
        mutable.update { it.copy(memories = memories, memoriesLoaded = true) }
    }

    fun clearSavedMemory() = mutable.update { it.copy(savedMemoryId = null) }

    fun addMemory(title: String, text: String) = request {
        val memory = repository.addMemory(title, text)
        mutable.update { it.copy(memories = listOf(memory) + it.memories, savedMemoryId = memory.id) }
    }

    fun updateMemory(memory: Memory) = request {
        val updated = repository.updateMemory(memory)
        mutable.update { state ->
            state.copy(
                memories = state.memories.map { if (it.id == updated.id) updated else it },
                savedMemoryId = updated.id
            )
        }
    }

    fun deleteMemory(memory: Memory) = request {
        repository.deleteMemory(memory.id)
        mutable.update { state -> state.copy(memories = state.memories.filterNot { it.id == memory.id }) }
    }

    fun loadQuiz() {
        if (mutable.value.pending) return
        mutable.update { it.copy(questions = emptyList(), quizLoaded = false, questionIndex = 0, feedback = null) }
        request {
            val questions = repository.questions()
            mutable.update { it.copy(questions = questions, quizLoaded = true) }
        }
    }

    fun answer(question: Question, text: String) {
        if (text.isBlank() || mutable.value.feedback != null) return
        request {
            val owner = demoSeniorPhone ?: return@request
            val date = LocalDate.now()
            val feedback = repository.answer(question, text.trim())
            if (owner == demoSeniorPhone) mutable.update { it.copy(feedback = feedback) }
            updateDay(owner, date) { it.copy(answers = it.answers + (question.id to QuizActivity(question.interest, text.trim() == question.choices[question.correct]))) }
        }
    }

    fun nextQuestion() = mutable.update { it.copy(questionIndex = it.questionIndex + 1, feedback = null) }

}
