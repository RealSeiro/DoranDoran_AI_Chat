package kr.dorandoran

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ServerApiTest {
    @Test
    fun serverUrlAcceptsHttpsAndOnlyLocalHttp() {
        assertEquals("https://abc.trycloudflare.com", normalizeServerUrl(" https://abc.trycloudflare.com/ "))
        assertEquals("http://10.0.2.2:8000", normalizeServerUrl("http://10.0.2.2:8000"))
        assertEquals("http://localhost:8000", normalizeServerUrl("http://localhost:8000/"))
        // 바깥 서버에 암호화 안 된 http는 안 됨 (대화 내용·토큰이 그대로 노출됨)
        assertNull(normalizeServerUrl("http://abc.trycloudflare.com"))
        assertNull(normalizeServerUrl("http://192.168.0.10:8000"))
        // 카톡으로 받은 주소처럼 https:// 없이 넣어도 https로 받음
        assertEquals("https://abc.trycloudflare.com", normalizeServerUrl("abc.trycloudflare.com"))
        assertNull(normalizeServerUrl("ftp://abc.trycloudflare.com"))
        assertNull(normalizeServerUrl(""))
    }

    @Test
    fun serverErrorSentenceIsShownButValidationListIsNot() {
        assertEquals("코드가 틀렸거나 만료되었어요", detailOf("""{"detail":"코드가 틀렸거나 만료되었어요"}"""))
        assertNull(detailOf("""{"detail":[{"loc":["body","name"],"msg":"too long"}]}"""))
        assertNull(detailOf("not json"))
    }

    @Test
    fun sessionSurvivesSaveAndLoad() {
        val s = Session(Role.GUARDIAN, 42, "tok.en.value", "박지훈")
        assertEquals(s, decodeSession(encodeSession(s)))
        assertNull(decodeSession("{broken"))
    }
}
