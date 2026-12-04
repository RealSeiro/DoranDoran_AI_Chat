package kr.dorandoran

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MockRepositoryTest {
    @Test
    fun memoryCanBeEditedThenDeletedWithoutChangingOtherRecords() = runBlocking {
        val repository = MockRepository()
        val original = repository.memories()
        val updated = original.first().copy(title = " 봄날의 꽃길 ", text = "친구와 산책했어요.")

        val saved = repository.updateMemory(updated)
        assertEquals(updated.copy(title = "봄날의 꽃길"), saved)
        assertEquals(listOf(saved) + original.drop(1), repository.memories())

        repository.deleteMemory(saved.id)
        repository.deleteMemory(saved.id)
        assertEquals(original.drop(1), repository.memories())
        assertEquals(original, MockRepository().memories())
    }

    @Test
    fun questionsMatchStoredInterestsAndOfferFourAnswers() = runBlocking {
        val repository = MockRepository(savedInterests = setOf(Interest.Music))
        val question = repository.questions().single()

        assertEquals(Interest.Music, question.interest)
        assertEquals(4, question.choices.distinct().size)
        assertEquals("정답이에요!", repository.answer(question, question.choices[question.correct]).text)
        val wrong = question.choices.first { it != question.choices[question.correct] }
        assertEquals("괜찮아요! 정답은 ${question.choices[question.correct]}입니다.", repository.answer(question, wrong).text)
        assertTrue(MockRepository(savedInterests = emptySet()).questions().size > 1)
    }

    @Test
    fun recallUsesTheSameConversationAndARecallResponse() = runBlocking {
        val repository = MockRepository()
        val first = repository.reply("산책했어요.", null)
        assertTrue(first.text.contains("산책"))

        val recall = repository.reply("어릴 때 산책했어요.", first.conversationId, recall = true)
        assertEquals(first.conversationId, recall.conversationId)
        assertTrue(recall.text.contains("그때"))
    }
    @Test
    fun summaryRequiresExplicitConsentAndCanBeWithdrawn() = runBlocking {
        val repository = MockRepository()
        val original = "시장에 다녀왔어요. 비공개 주소는 이 문장에 있어요."
        val reply = repository.reply(original, null)
        val turn = Turn(1, java.time.LocalDate.of(2026, 12, 4), original, reply.text, reply.summary)
        val day = SeniorDay(talked = true, answeredQuestionIds = setOf("q1"))
        assertEquals("", day.summary)

        val shared = day.withConsent(turn, true)
        assertEquals("시장에 다녀온 이야기를 나누셨어요.", shared.summary)
        assertTrue(!shared.summary.contains("비공개"))
        val withdrawn = shared.withConsent(turn, false)
        assertEquals("", withdrawn.summary)
        assertTrue(withdrawn.talked)
        assertEquals(1, withdrawn.answeredQuestionIds.size)
    }
}
