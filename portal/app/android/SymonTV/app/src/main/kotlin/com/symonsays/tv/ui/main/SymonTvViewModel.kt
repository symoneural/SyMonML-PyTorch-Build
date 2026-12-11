// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).
package com.symonsays.tv.ui.main

import android.app.Application
import android.content.Context
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.symonsays.tv.data.SymonTvClient
import com.symonsays.tv.model.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class SymonTvUiState(
    val tab: TvTab = TvTab.OPS,
    val host: String = "https://symoneural.com",
    val bearerToken: String = "",
    val authUser: AuthUser? = null,
    val showSettings: Boolean = false,
    val busy: Boolean = false,
    val statusBanner: String = "",
    val errorBanner: String = "",
    val ops: OpsOverview? = null,
    val dot: DotOverview? = null,
    val ide: IdeStatusOverview? = null,
    val selectedConversationId: String = "",
    val ideMessages: List<IdeMessage> = emptyList(),
    val activeIdeJob: IdeJob? = null,
    val chatLines: List<TvChatLine> = emptyList(),
    val chatBusy: Boolean = false
)

class SymonTvViewModel(app: Application) : AndroidViewModel(app) {

    private val prefs = app.getSharedPreferences("symon_tv_prefs", Context.MODE_PRIVATE)

    private val _state = MutableStateFlow(
        SymonTvUiState(
            host = prefs.getString("host", "https://symoneural.com") ?: "https://symoneural.com",
            bearerToken = prefs.getString("token", "") ?: "",
            selectedConversationId = prefs.getString("conv_id", "") ?: ""
        )
    )
    val state: StateFlow<SymonTvUiState> = _state.asStateFlow()

    init {
        refreshAll()
    }

    private fun makeClient(): SymonTvClient =
        SymonTvClient(_state.value.host, _state.value.bearerToken)

    fun selectTab(tab: TvTab) {
        _state.update { it.copy(tab = tab) }
    }

    fun setShowSettings(show: Boolean) {
        _state.update { it.copy(showSettings = show) }
    }

    fun updateConnectionConfig(newHost: String, newToken: String) {
        val cleanHost = newHost.trim().ifEmpty { "https://symoneural.com" }
        val cleanToken = newToken.trim()
        prefs.edit().putString("host", cleanHost).putString("token", cleanToken).apply()
        _state.update { it.copy(host = cleanHost, bearerToken = cleanToken) }
    }

    fun signIn(email: String, password: String, onDone: (Boolean) -> Unit = {}) {
        viewModelScope.launch {
            _state.update { it.copy(busy = true, errorBanner = "", statusBanner = "Signing in...") }
            try {
                val client = makeClient()
                val minted = client.loginAndMintToken(email.trim(), password)
                if (minted.isNotEmpty()) {
                    prefs.edit().putString("token", minted).apply()
                    _state.update { it.copy(bearerToken = minted) }
                }
                refreshAll()
                _state.update { it.copy(busy = false, statusBanner = "Connected", showSettings = false) }
                onDone(true)
            } catch (e: Exception) {
                _state.update {
                    it.copy(busy = false, errorBanner = e.message ?: "Sign-in failed", statusBanner = "")
                }
                onDone(false)
            }
        }
    }

    fun refreshAll() {
        viewModelScope.launch {
            _state.update { it.copy(busy = true, errorBanner = "") }
            val client = makeClient()
            try {
                val auth = client.fetchAuthStatus()
                if (!auth.authorized && _state.value.bearerToken.isBlank()) {
                    _state.update {
                        it.copy(
                            busy = false,
                            authUser = null,
                            ops = null,
                            showSettings = true,
                            statusBanner = "Sign in to connect TV to SymonStack"
                        )
                    }
                    return@launch
                }
                val ops = try { client.fetchOpsOverview() } catch (_: Exception) { null }
                val dot = try { client.fetchDotOverview() } catch (_: Exception) { null }
                val ide = try { client.fetchIdeStatus() } catch (_: Exception) { null }
                val convId = _state.value.selectedConversationId.ifBlank {
                    ide?.conversations?.firstOrNull()?.id ?: ""
                }
                if (convId.isNotBlank()) {
                    prefs.edit().putString("conv_id", convId).apply()
                }
                val msgs = if (convId.isNotBlank()) {
                    try { client.fetchIdeMessages(convId, 16) } catch (_: Exception) { emptyList() }
                } else emptyList()

                _state.update {
                    it.copy(
                        busy = false,
                        authUser = auth.user ?: AuthUser(0, "token@symoneural", "owner"),
                        ops = ops,
                        dot = dot,
                        ide = ide,
                        selectedConversationId = convId,
                        ideMessages = msgs,
                        statusBanner = if (ops != null) "Synced ${ops.activeChatModel?.label ?: "Symon"}" else "Connected"
                    )
                }
            } catch (e: Exception) {
                _state.update {
                    it.copy(
                        busy = false,
                        errorBanner = e.message ?: "Connection error",
                        showSettings = it.ops == null
                    )
                }
            }
        }
    }

    fun toggleCustomerChat(enabled: Boolean) {
        viewModelScope.launch {
            _state.update { it.copy(busy = true, errorBanner = "") }
            try {
                makeClient().setCustomerChatEnabled(enabled)
                refreshAll()
            } catch (e: Exception) {
                _state.update { it.copy(busy = false, errorBanner = e.message ?: "Toggle failed") }
            }
        }
    }

    fun sendSymonPrompt(prompt: String) {
        val clean = prompt.trim()
        if (clean.isEmpty() || _state.value.chatBusy) return
        val baseId = System.currentTimeMillis()
        val updated = _state.value.chatLines + TvChatLine(baseId, "user", clean)
        _state.update { it.copy(chatLines = updated, chatBusy = true, errorBanner = "") }

        viewModelScope.launch {
            try {
                val history = updated.takeLast(12).map { it.role to it.text }
                val reply = makeClient().sendChat(history)
                _state.update {
                    it.copy(
                        chatBusy = false,
                        chatLines = it.chatLines + TvChatLine(baseId + 1, "assistant", reply.ifBlank { "(empty reply)" })
                    )
                }
            } catch (e: Exception) {
                _state.update {
                    it.copy(
                        chatBusy = false,
                        errorBanner = e.message ?: "Chat failed"
                    )
                }
            }
        }
    }

    fun clearChat() {
        _state.update { it.copy(chatLines = emptyList()) }
    }

    fun runDotTick(prompt: String = "") {
        viewModelScope.launch {
            _state.update { it.copy(busy = true, errorBanner = "", statusBanner = "Running Dot check...") }
            try {
                val detail = makeClient().runDotTick(prompt)
                val dot = makeClient().fetchDotOverview()
                _state.update { it.copy(busy = false, dot = dot, statusBanner = detail) }
            } catch (e: Exception) {
                _state.update { it.copy(busy = false, errorBanner = e.message ?: "Dot tick failed") }
            }
        }
    }

    fun decideApproval(id: Int, approve: Boolean) {
        viewModelScope.launch {
            try {
                makeClient().decideDotApproval(id, approve)
                val dot = makeClient().fetchDotOverview()
                _state.update { it.copy(dot = dot, statusBanner = if (approve) "Approved #$id" else "Denied #$id") }
            } catch (e: Exception) {
                _state.update { it.copy(errorBanner = e.message ?: "Approval update failed") }
            }
        }
    }

    fun selectIdeConversation(convId: String) {
        prefs.edit().putString("conv_id", convId).apply()
        _state.update { it.copy(selectedConversationId = convId) }
        viewModelScope.launch {
            try {
                val msgs = makeClient().fetchIdeMessages(convId, 16)
                _state.update { it.copy(ideMessages = msgs) }
            } catch (e: Exception) {
                _state.update { it.copy(errorBanner = e.message ?: "Transcript load failed") }
            }
        }
    }

    fun sendIdePrompt(prompt: String) {
        val clean = prompt.trim()
        if (clean.isEmpty()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true, errorBanner = "", statusBanner = "Dispatching to Antigravity IDE...") }
            try {
                val client = makeClient()
                var job = client.dispatchIdePrompt(clean, _state.value.selectedConversationId)
                _state.update { it.copy(activeIdeJob = job) }
                for (attempt in 0 until 60) {
                    delay(2_000)
                    job = client.fetchIdeJob(job.id)
                    _state.update { it.copy(activeIdeJob = job) }
                    if (job.status != "running" && job.status != "queued") {
                        if (job.conversationId.isNotBlank()) {
                            prefs.edit().putString("conv_id", job.conversationId).apply()
                            _state.update { it.copy(selectedConversationId = job.conversationId) }
                        }
                        break
                    }
                }
                refreshAll()
            } catch (e: Exception) {
                _state.update { it.copy(busy = false, errorBanner = e.message ?: "IDE dispatch failed") }
            }
        }
    }
}
