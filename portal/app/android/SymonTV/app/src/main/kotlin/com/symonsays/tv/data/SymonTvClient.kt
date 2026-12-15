// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).
package com.symonsays.tv.data

import com.symonsays.tv.model.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.net.CookieHandler
import java.net.CookieManager
import java.net.CookiePolicy
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

class SymonTvHttpException(val statusCode: Int, message: String) : Exception(message)

class SymonTvClient(
    rawHost: String,
    private val bearerToken: String = ""
) {
    val baseUrl: String = SymonTvJsonParser.normalizeBaseUrl(rawHost)

    companion object {
        init {
            if (CookieHandler.getDefault() == null) {
                CookieHandler.setDefault(CookieManager(null, CookiePolicy.ACCEPT_ALL))
            }
        }
    }

    private suspend fun request(
        path: String,
        method: String = "GET",
        jsonBody: String? = null,
        readTimeoutMs: Int = 25_000
    ): String = withContext(Dispatchers.IO) {
        val cleanPath = path.trimStart('/')
        val conn = (URL("$baseUrl/$cleanPath").openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 10_000
            readTimeout = readTimeoutMs
            setRequestProperty("Accept", "application/json")
            if (bearerToken.isNotBlank()) {
                setRequestProperty("Authorization", "Bearer ${bearerToken.trim()}")
            }
            if (jsonBody != null) {
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
            }
        }
        try {
            if (jsonBody != null) {
                conn.outputStream.use { os ->
                    os.write(jsonBody.toByteArray(Charsets.UTF_8))
                }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else (conn.errorStream ?: conn.inputStream)
            val body = stream?.bufferedReader(Charsets.UTF_8)?.use(BufferedReader::readText) ?: ""
            if (code !in 200..299) {
                val detail = try {
                    JSONObject(body).optString("detail", body.ifBlank { "HTTP $code" })
                } catch (_: Exception) {
                    body.ifBlank { "HTTP $code" }
                }
                throw SymonTvHttpException(code, detail)
            }
            body
        } finally {
            conn.disconnect()
        }
    }

    suspend fun fetchAuthStatus(): AuthStatus =
        SymonTvJsonParser.parseAuthStatus(request("api/auth/status"))

    suspend fun loginAndMintToken(email: String, password: String): String {
        val payload = JSONObject().put("email", email).put("password", password).toString()
        request("api/auth/login", method = "POST", jsonBody = payload)
        return try {
            val mintBody = JSONObject()
                .put("label", "SymonTV Android/FireTV")
                .put("scope", "symontraining")
                .toString()
            SymonTvJsonParser.parseMintedToken(
                request("api/admin/tokens", method = "POST", jsonBody = mintBody)
            )
        } catch (_: Exception) {
            ""
        }
    }

    suspend fun fetchOpsOverview(): OpsOverview =
        SymonTvJsonParser.parseOpsOverview(request("api/admin/ops/overview"))

    suspend fun setCustomerChatEnabled(enabled: Boolean): Unit {
        val body = JSONObject()
            .put("enabled", enabled)
            .put("note", "Toggled from SymonTV")
            .toString()
        request("api/admin/settings/customer_chat_enabled", method = "PUT", jsonBody = body)
    }

    suspend fun fetchDotOverview(): DotOverview =
        SymonTvJsonParser.parseDotOverview(request("api/dot"))

    suspend fun runDotTick(prompt: String = ""): String {
        val body = JSONObject().put("prompt", prompt).toString()
        val res = JSONObject(request("api/dot/tick", method = "POST", jsonBody = body, readTimeoutMs = 45_000))
        return res.optString("detail", res.optJSONObject("note")?.optString("content", "Dot tick complete") ?: "Done")
    }

    suspend fun decideDotApproval(id: Int, approve: Boolean) {
        val body = JSONObject().put("decision", if (approve) "approve" else "deny").toString()
        request("api/dot/approvals/$id/decide", method = "POST", jsonBody = body)
    }

    suspend fun fetchIdeStatus(): IdeStatusOverview =
        SymonTvJsonParser.parseIdeStatus(request("api/admin/ide/status"))

    suspend fun fetchIdeMessages(conversationId: String, limit: Int = 20): List<IdeMessage> {
        val encodedId = URLEncoder.encode(conversationId, "UTF-8")
        return SymonTvJsonParser.parseIdeMessages(
            request("api/admin/ide/conversations/$encodedId/messages?limit=$limit")
        )
    }

    suspend fun dispatchIdePrompt(prompt: String, conversationId: String): IdeJob {
        val body = JSONObject()
            .put("prompt", prompt)
            .put("conversation_id", conversationId)
            .put("mode", "accept-edits")
            .toString()
        return SymonTvJsonParser.parseIdeJob(
            request("api/admin/ide/dispatch", method = "POST", jsonBody = body)
        )
    }

    suspend fun fetchIdeJob(jobId: String): IdeJob {
        val encodedJob = URLEncoder.encode(jobId, "UTF-8")
        return SymonTvJsonParser.parseIdeJob(request("api/admin/ide/jobs/$encodedJob"))
    }

    suspend fun sendChat(history: List<Pair<String, String>>): String {
        val msgs = JSONArray()
        for ((role, text) in history) {
            msgs.put(JSONObject().put("role", role).put("content", text))
        }
        val body = JSONObject()
            .put("model", "symon")
            .put("messages", msgs)
            .put("max_tokens", 512)
            .put("stream", false)
            .toString()
        return SymonTvJsonParser.parseChatReply(
            request("v1/chat/completions", method = "POST", jsonBody = body, readTimeoutMs = 60_000)
        )
    }
}
