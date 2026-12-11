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
        val original = "시장에 다녀왔어요. 친구와 사과를 샀어요. 세 번째 문장은 생략돼요."
        val reply = repository.reply(original, null)
        val activity = TalkActivity(java.time.LocalTime.NOON, false)
        val turn = Turn(1, java.time.LocalDate.of(2026, 12, 4), original, reply.text, reply.summary, activity)
        val day = SeniorDay(talks = listOf(activity), answers = mapOf("q1" to QuizActivity(Interest.Flowers, true)))
        assertTrue(day.sharedSummaries.isEmpty())

        val shared = day.withConsent(turn, true)
        val summary = shared.sharedSummaries.getValue(1).text
        assertTrue(summary.contains("친구와 사과를 샀어요."))
        assertTrue(summary.contains("도란도란 답변"))
        assertTrue(!summary.contains("세 번째"))
        val withdrawn = shared.withConsent(turn, false)
        assertTrue(withdrawn.sharedSummaries.isEmpty())
        assertEquals(day, withdrawn)
    }

    @Test
    fun addMemoryCreatesIndependentEditableEntries() = runBlocking {
        val repository = MockRepository()
        val first = repository.addMemory("  소풍  ", "  도시락을 먹었어요.  ")
        val second = repository.addMemory("소풍", "친구와 걸었어요.")
        assertTrue(first.id != second.id)
        assertEquals("소풍", first.title)
        assertEquals("도시락을 먹었어요.", first.text)
        assertEquals(listOf(second, first), repository.memories().take(2))
    }
}
