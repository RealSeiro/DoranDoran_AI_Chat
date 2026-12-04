package kr.dorandoran

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.time.LocalDate

/**
 * 앱의 실제 통신 코드(ServerApi)로 서버 기능을 처음부터 끝까지 돌려 보는 시험.
 * 서버가 켜져 있을 때만 돈다:  DORANDORAN_TEST_SERVER=http://localhost:8000 ./gradlew testDebugUnitTest
 * (서버는 AI_MODULE=fake 로 켜면 API 비용 없이 돈다)
 */
class ServerFlowTest {
    private val url = System.getenv("DORANDORAN_TEST_SERVER")

    @Test
    fun elderTalksPlaysSharesAndGuardianSeesOnlyWhatWasAllowed() = runBlocking {
        assumeTrue("DORANDORAN_TEST_SERVER가 없으면 건너뜀", !url.isNullOrBlank())
        val stamp = System.nanoTime()

        // 어르신: 이름만으로 시작 → 대화
        val elder = ServerApi(url!!).startAsElder("김순자")
        assertEquals(Role.ELDER, elder.role)
        val e = ServerApi(url, elder.token)
        val (cid, greeting) = e.startConversation()
        assertTrue(greeting.isNotBlank())
        val turn = e.say(cid, "점심에 국수 먹었어. 나는 트로트를 좋아해")
        assertTrue(turn.say.isNotBlank())
        assertFalse(turn.ended)

        // 퀴즈: 분야 목록 → 시작하면 첫 문제가 화면용으로 온다 → 그만하기
        val categories = e.quizCategories()
        assertTrue(categories.any { it.code == "MUSIC" })
        val quiz = e.startPlay(cid, "QUIZ", "MUSIC")
        assertEquals("QUIZ", quiz.play?.kind)
        assertNotNull(quiz.play?.question)
        assertNull(e.stopPlay(cid).play)

        // 기억: 대화에서 근거가 확인된 것만 저장됨 → 지우기
        val memories = e.memories()
        memories.firstOrNull()?.let { m ->
            e.deleteMemory(m.id)
            assertTrue(e.memories().none { it.id == m.id })
        }

        // 보호자 연결: 어르신이 코드 만들기 → 보호자가 가입 후 코드 입력
        val invite = e.createInviteCode()
        assertEquals(6, invite.code.length)
        val guardian = ServerApi(url).guardianSignup("박지훈", "g$stamp@test.kr", "pw123456")
        val g = ServerApi(url, guardian.token)
        val link = g.joinWithCode(invite.code)
        assertEquals(elder.userId, link.elderId)

        // 기본은 전부 '공유 안 함' → 보호자 화면엔 아무 항목도 없음
        val before = g.day(link.elderId, LocalDate.now())
        assertTrue(before.items.isEmpty())
        assertNull(before.play)

        // 어르신이 식사·놀이만 허락 → 보호자에겐 그것만 보임
        val consents = e.consents()
        assertTrue(consents.all { !it.granted })
        e.setConsent(link.linkId, "MEAL", true)
        e.setConsent(link.linkId, "PLAY", true)
        e.endConversation(cid)                      // 끝나면 서버가 항목별 요약 저장
        val after = g.day(link.elderId, LocalDate.now())
        assertEquals(listOf("MEAL"), after.items.map { it.category })
        assertNotNull(after.play)
        assertTrue("HEALTH" in after.hidden)

        // 남의 데이터: 보호자 토큰으로 어르신 기억을 볼 수 없음
        try {
            g.memories(); throw AssertionError("보호자가 어르신 기억을 봤음")
        } catch (_: AccessDenied) { }

        // 연결 끊기 → 보호자는 더 못 봄
        e.unlink(link.linkId)
        try {
            g.day(link.elderId, LocalDate.now()); throw AssertionError("연결을 끊었는데 보임")
        } catch (_: AccessDenied) { }

        // 정리: 시험 계정 삭제
        e.deleteAccount()
        g.deleteAccount()
    }

    @Test
    fun wrongLoginAndExpiredTokenAreReportedClearly() = runBlocking {
        assumeTrue(!url.isNullOrBlank())
        try {
            ServerApi(url!!).guardianLogin("nobody${System.nanoTime()}@test.kr", "wrong-pass")
            throw AssertionError("틀린 로그인이 통과함")
        } catch (e: ServerMessage) {
            assertEquals(401, e.status)                 // '만료'가 아니라 서버 문장(비밀번호가 맞지 않음)으로 안내
        }
        try {
            ServerApi(url, "forged.token.value").memories()
            throw AssertionError("위조 토큰이 통과함")
        } catch (_: SessionExpired) { }
    }
}
