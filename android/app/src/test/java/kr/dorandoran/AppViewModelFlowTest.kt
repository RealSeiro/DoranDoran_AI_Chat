package kr.dorandoran

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.ExecutorCoroutineDispatcher
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.newSingleThreadContext
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import kotlinx.coroutines.withTimeout
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test

/**
 * 화면이 부르는 AppViewModel을 그대로 써서, 어르신이 실제로 겪을 장면을 서버와 함께 재현한다.
 * 서버가 켜져 있을 때만 돈다:  DORANDORAN_TEST_SERVER=http://localhost:8000 ./gradlew testDebugUnitTest
 */
@OptIn(ExperimentalCoroutinesApi::class, kotlinx.coroutines.DelicateCoroutinesApi::class)
class AppViewModelFlowTest {
    private val url = System.getenv("DORANDORAN_TEST_SERVER")
    private lateinit var main: ExecutorCoroutineDispatcher

    private class MemoryStore : SessionStore {
        override var serverUrl: String? = null
        override var session: Session? = null
    }

    @Before fun setUp() { main = newSingleThreadContext("ui"); Dispatchers.setMain(main) }
    @After fun tearDown() { Dispatchers.resetMain(); main.close() }

    /** 화면에서 버튼을 누른 뒤, 처리 중 표시가 사라질 때까지 기다리기 */
    private fun AppViewModel.idle(): ScreenState = runBlocking { withTimeout(30_000) { state.first { !it.pending } } }

    @Test
    fun elderComesBackAfterLunchAndKeepsTalkingWithoutErrors() {
        assumeTrue(!url.isNullOrBlank())
        val vm = AppViewModel(MemoryStore())
        assertTrue(vm.setServerUrl(url!!))
        vm.startAsElder("점심먹고온어르신"); vm.idle()
        vm.openTalk()
        val first = vm.idle()
        assertNotNull(first.conversationId)
        assertEquals(1, first.messages.size)                          // AI가 먼저 인사
        vm.send("안녕, 오늘 날씨 좋다"); vm.idle()

        // 서버가 30분 동안 말이 없는 대화를 정리했다고 치자 (대화 끝)
        runBlocking { ServerApi(url, vm.state.value.session!!.token).endConversation(first.conversationId!!) }

        // 어르신은 그냥 이어서 말한다 → 오류 없이 새 대화에서 답이 와야 함
        vm.send("나 밥 먹고 왔어")
        val after = vm.idle()
        assertNull("오류가 보이면 안 됨: ${after.error}", after.error)
        assertNotEquals(first.conversationId, after.conversationId)
        assertEquals("나 밥 먹고 왔어", after.messages.last { it.fromElder }.text)
        assertFalse(after.messages.last().fromElder)                   // 마지막은 AI의 답
        assertFalse(after.conversationEnded)
    }

    @Test
    fun serverAddressChangeKeepsTheElderLoggedIn() {
        assumeTrue(!url.isNullOrBlank())
        val store = MemoryStore()
        val vm = AppViewModel(store)
        vm.setServerUrl(url!!)
        vm.startAsElder("주소바뀐어르신"); vm.idle()
        val before = vm.state.value.session!!

        // 같은 서버를 다른 주소로 (터널을 다시 켜서 주소가 바뀐 상황과 같음)
        val other = url.replace("localhost", "127.0.0.1").takeIf { it != url } ?: url.replace("127.0.0.1", "localhost")
        assertTrue(vm.changeServerUrl(other))
        val after = vm.idle()
        assertNull(after.error)
        assertEquals(before, after.session)                            // 로그인 유지
        assertEquals(normalizeServerUrl(other), store.serverUrl)
        vm.openTalk()
        assertNotNull(vm.idle().conversationId)                        // 새 주소로 대화도 됨

        // 다른 서버(토큰이 안 맞음)로 바꾸면 → 로그인 화면으로 (계정이 꼬이지 않게)
        val vm2 = AppViewModel(MemoryStore().apply { serverUrl = url; session = before.copy(token = "forged.token.value") })
        vm2.changeServerUrl(url)
        val s2 = vm2.idle()
        assertNull(s2.session)
        assertNotNull(s2.error)
    }
}
