// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).
package com.symonsays.tv

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.symonsays.tv.model.TvTab
import com.symonsays.tv.ui.main.*
import com.symonsays.tv.ui.theme.*
import java.util.Locale

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            SymonTVTheme(darkTheme = true, dynamicColor = false) {
                SymonTvRootScreen()
            }
        }
    }
}

@Composable
fun SymonTvRootScreen(vm: SymonTvViewModel = viewModel()) {
    val s by vm.state.collectAsStateWithLifecycle()

    Surface(modifier = Modifier.fillMaxSize(), color = TvBg) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(horizontal = 28.dp, vertical = 20.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            // TV Top Bar (10-foot overscan-safe + full D-pad nav)
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    Text(
                        text = "SYMON",
                        color = TvText,
                        fontSize = 22.sp,
                        fontWeight = FontWeight.ExtraBold,
                        letterSpacing = 1.sp
                    )
                    Text(
                        text = "TV",
                        color = TvEmerald,
                        fontSize = 22.sp,
                        fontWeight = FontWeight.ExtraBold
                    )
                    Spacer(Modifier.width(8.dp))
                    TvTab.entries.forEach { tab ->
                        TvActionButton(
                            label = tab.label,
                            active = s.tab == tab,
                            onClick = { vm.selectTab(tab) }
                        )
                    }
                }

                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    if (s.authUser != null) {
                        TvBadge(text = s.authUser!!.email, color = TvEmerald)
                    } else {
                        TvBadge(text = "Not Signed In", color = TvAmber)
                    }
                    TvActionButton(
                        label = if (s.busy) "Syncing..." else "Refresh",
                        enabled = !s.busy,
                        onClick = { vm.refreshAll() }
                    )
                    TvActionButton(
                        label = "Connect",
                        active = s.showSettings,
                        onClick = { vm.setShowSettings(true) }
                    )
                }
            }

            if (s.errorBanner.isNotBlank() || s.statusBanner.isNotBlank()) {
                val isErr = s.errorBanner.isNotBlank()
                Surface(
                    shape = RoundedCornerShape(10.dp),
                    color = if (isErr) TvRed.copy(alpha = 0.16f) else TvSurfaceAlt,
                    border = BorderStroke(1.dp, if (isErr) TvRed else TvBorder),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(
                        text = if (isErr) s.errorBanner else s.statusBanner,
                        color = if (isErr) TvRed else TvMuted,
                        fontSize = 13.sp,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 8.dp)
                    )
                }
            }

            Box(modifier = Modifier.weight(1f).fillMaxWidth()) {
                when (s.tab) {
                    TvTab.OPS -> OpsTvScreen(s, vm)
                    TvTab.SYMON -> SymonChatTvScreen(s, vm)
                    TvTab.DOT -> DotTvScreen(s, vm)
                    TvTab.IDE -> IdeTvScreen(s, vm)
                }
            }
        }

        if (s.showSettings) {
            SettingsOverlayDialog(s = s, vm = vm)
        }
    }
}

@Composable
private fun OpsTvScreen(s: SymonTvUiState, vm: SymonTvViewModel) {
    val ops = s.ops
    if (ops == null) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            TvCard(title = "SymonStack Ops") {
                Text("Connect with your Owner email + password or Bearer token to stream live GPU, training, storage, and billing metrics.", color = TvMuted)
                Spacer(Modifier.height(6.dp))
                TvActionButton(label = "Open Connection Settings", active = true, onClick = { vm.setShowSettings(true) })
            }
        }
        return
    }

    LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxSize()) {
        item {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                TvCard(title = "Customer Billing Chat", modifier = Modifier.weight(1f)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column {
                            Text(
                                text = if (ops.customerChatEnabled) "LIVE ON" else "PAUSED",
                                color = if (ops.customerChatEnabled) TvEmerald else TvAmber,
                                fontSize = 22.sp,
                                fontWeight = FontWeight.Bold
                            )
                            Text("Paid API + Portal switch", color = TvMuted, fontSize = 12.sp)
                        }
                        TvActionButton(
                            label = if (ops.customerChatEnabled) "Pause Chat" else "Enable Chat",
                            active = ops.customerChatEnabled,
                            onClick = { vm.toggleCustomerChat(!ops.customerChatEnabled) }
                        )
                    }
                }

                TvCard(title = "Active Serving Model", modifier = Modifier.weight(1f)) {
                    Text(
                        text = ops.activeChatModel?.label ?: "Symon 27B",
                        color = TvText,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    Text(
                        text = ops.activeChatModel?.buildNote ?: "RTX 5070 Ti :9200 (IQ4_XS GPU)",
                        color = TvMuted,
                        fontSize = 12.sp,
                        maxLines = 2
                    )
                }

                TvCard(title = "GPU · ${ops.gpu?.name ?: "RTX"}", modifier = Modifier.weight(1f)) {
                    val gpu = ops.gpu
                    if (gpu != null) {
                        Text(
                            text = "${gpu.utilizationPct.toInt()}% Util · ${gpu.temperatureC.toInt()}°C · ${gpu.powerDrawW.toInt()}W",
                            color = TvEmerald,
                            fontSize = 18.sp,
                            fontWeight = FontWeight.Bold
                        )
                        val frac = if (gpu.memoryTotalMb > 0) (gpu.memoryUsedMb / gpu.memoryTotalMb).toFloat() else 0f
                        TvProgressRow(
                            label = "VRAM",
                            rightText = "${gpu.memoryUsedMb.toInt()} / ${gpu.memoryTotalMb.toInt()} MiB",
                            fraction = frac
                        )
                    }
                }
            }
        }

        item {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                TvCard(title = "Training Watchdog", modifier = Modifier.weight(1.2f)) {
                    val wd = ops.watchdog
                    if (wd != null) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Text(wd.currentStage.ifBlank { wd.pipeline }, color = TvText, fontSize = 17.sp, fontWeight = FontWeight.Bold)
                            TvBadge(wd.status.uppercase(), if (wd.status == "running") TvEmerald else TvAmber)
                        }
                        val step = wd.latestStep ?: 0
                        val target = wd.targetStep ?: 30000
                        val frac = if (target > 0) step.toFloat() / target.toFloat() else 0f
                        TvProgressRow("Step", "$step / $target", frac)
                        Text(
                            text = "Loss ${wd.latestLoss?.let { String.format(Locale.US, "%.4f", it) } ?: "-"} · Val ${wd.latestValLoss?.let { String.format(Locale.US, "%.4f", it) } ?: "-"}",
                            color = TvMuted,
                            fontSize = 13.sp
                        )
                    } else {
                        Text("No active watchdog stage reported", color = TvMuted)
                    }
                }

                TvCard(title = "Hardware Revenue Goal", modifier = Modifier.weight(1f)) {
                    val b = ops.billing
                    if (b != null) {
                        Text(
                            text = "$${String.format(Locale.US, "%.2f", b.revenueUsd)} / $${String.format(Locale.US, "%.0f", b.goalTargetUsd)}",
                            color = TvEmerald,
                            fontSize = 20.sp,
                            fontWeight = FontWeight.Bold
                        )
                        TvProgressRow("Fund Progress", "${String.format(Locale.US, "%.1f", b.goalProgressPct)}%", (b.goalProgressPct / 100.0).toFloat())
                        Text(
                            text = "Stripe: ${b.stripeMode.uppercase()} · Inquiries: ${b.inquiriesCount} · Sold: ${b.tokensSold}",
                            color = TvMuted,
                            fontSize = 12.sp
                        )
                    }
                }
            }
        }

        item {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                TvCard(title = "System RAM & Storage Drives", modifier = Modifier.weight(1.4f)) {
                    ops.host?.let { h ->
                        val frac = if (h.ramTotalGb > 0) (h.ramUsedGb / h.ramTotalGb).toFloat() else 0f
                        TvProgressRow(
                            label = "Host DDR4 RAM (CPU ${h.cpuPercent.toInt()}%)",
                            rightText = "${String.format(Locale.US, "%.1f", h.ramAvailableGb)} GB free / ${String.format(Locale.US, "%.0f", h.ramTotalGb)} GB",
                            fraction = frac
                        )
                    }
                    Spacer(Modifier.height(4.dp))
                    ops.drives.forEach { d ->
                        val labelWithRole = if (d.role.isNotBlank()) "${d.label} (${d.role})" else d.label
                        TvProgressRow(
                            label = labelWithRole,
                            rightText = "${String.format(Locale.US, "%.1f", d.freeGb)} GB free (${d.pctUsed.toInt()}%)",
                            fraction = (d.pctUsed / 100.0).toFloat(),
                            color = if (d.pctUsed > 85) TvAmber else TvEmerald
                        )
                    }
                    ops.storage?.let { st ->
                        Spacer(Modifier.height(6.dp))
                        Text(
                            text = "MinIO Live: ${st.minioLiveObjects} objs (${String.format(Locale.US, "%.2f", st.minioLiveGib)} GiB) · Unsynced Weights: ${st.unsyncedWeightCount}/${st.totalWeightCount} · WAL Backups: ${st.backupSnapshotCount} · SymonCloud: ${st.symoncloudCatalogCount}",
                            color = TvMuted,
                            fontSize = 12.sp
                        )
                        if (st.strandedExists) {
                            Text(
                                text = "Pre-Cutover MinIO Backup: ${st.strandedObjects} objs (${String.format(Locale.US, "%.2f", st.strandedGib)} GiB) awaiting recovery",
                                color = TvAmber,
                                fontSize = 12.sp
                            )
                        }
                    }
                }

                TvCard(title = "Antigravity IDE Remote", modifier = Modifier.weight(1f)) {
                    val rc = ops.remoteControl
                    Text(
                        text = if (rc?.active == true) "ACTIVE · ${rc.instance}" else "STANDBY",
                        color = if (rc?.active == true) TvEmerald else TvAmber,
                        fontSize = 17.sp,
                        fontWeight = FontWeight.Bold
                    )
                    Text(rc?.url ?: "https://antigravity.google.com", color = TvMuted, fontSize = 13.sp)
                    Spacer(Modifier.height(6.dp))
                    TvActionButton(label = "Open IDE Control Tab", onClick = { vm.selectTab(TvTab.IDE) })
                }
            }
        }
    }
}

@Composable
private fun SymonChatTvScreen(s: SymonTvUiState, vm: SymonTvViewModel) {
    var input by remember { mutableStateOf("") }

    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        TvCard(title = "Quick TV Prompts · ${s.ops?.activeChatModel?.label ?: "Symon 27B"}") {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf(
                    "Summarize system status and training",
                    "Write a 3-bullet commercial API pitch",
                    "Draft customer onboarding checklist"
                ).forEach { q ->
                    TvActionButton(
                        label = q,
                        enabled = !s.chatBusy,
                        onClick = { vm.sendSymonPrompt(q) }
                    )
                }
                TvActionButton(label = "Clear", onClick = { vm.clearChat() })
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                OutlinedTextField(
                    value = input,
                    onValueChange = { input = it },
                    label = { Text("Ask Symon anything") },
                    singleLine = true,
                    modifier = Modifier.weight(1f)
                )
                TvActionButton(
                    label = if (s.chatBusy) "Thinking..." else "Send",
                    enabled = input.isNotBlank() && !s.chatBusy,
                    active = true,
                    onClick = {
                        val text = input
                        input = ""
                        vm.sendSymonPrompt(text)
                    }
                )
            }
        }

        LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(s.chatLines, key = { it.id }) { line ->
                TvCard(
                    title = if (line.role == "user") "You" else "Symon",
                    accent = if (line.role == "user") TvAmber else TvEmerald,
                    onClick = {}
                ) {
                    Text(line.text, color = TvText, fontSize = 15.sp)
                }
            }
        }
    }
}

@Composable
private fun DotTvScreen(s: SymonTvUiState, vm: SymonTvViewModel) {
    val dot = s.dot
    if (dot == null) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            TvCard(title = "Meet Your Dot") {
                Text("Sign in first or tap Refresh to load your Symon Dot companion.", color = TvMuted)
            }
        }
        return
    }

    Row(modifier = Modifier.fillMaxSize(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            TvCard(title = dot.name) {
                Text(dot.persona.ifBlank { "Proactive companion" }, color = TvText, fontSize = 14.sp)
                Text("Tokens: ${dot.balanceTokens} · Every ${dot.intervalMinutes} min", color = TvMuted, fontSize = 13.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TvActionButton(
                        label = "Run Check Now",
                        active = true,
                        onClick = { vm.runDotTick("") }
                    )
                    TvActionButton(
                        label = "Brief Update",
                        onClick = { vm.runDotTick("Summarize training and storage status concisely.") }
                    )
                }
            }

            TvCard(title = "Pending External Approvals (${dot.approvals.size})") {
                if (dot.approvals.isEmpty()) {
                    Text("No actions waiting for approval.", color = TvMuted, fontSize = 13.sp)
                } else {
                    dot.approvals.take(4).forEach { app ->
                        Row(
                            Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(app.actionSummary, color = TvText, fontSize = 13.sp, modifier = Modifier.weight(1f))
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                TvActionButton("Approve", onClick = { vm.decideApproval(app.id, true) }, active = true)
                                TvActionButton("Deny", onClick = { vm.decideApproval(app.id, false) })
                            }
                        }
                    }
                }
            }
        }

        LazyColumn(modifier = Modifier.weight(1.3f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(dot.notes, key = { it.id }) { n ->
                TvCard(title = "${n.title} · ${n.createdUtc}", onClick = {}) {
                    Text(n.content, color = TvText, fontSize = 14.sp)
                }
            }
        }
    }
}

@Composable
private fun IdeTvScreen(s: SymonTvUiState, vm: SymonTvViewModel) {
    var prompt by remember { mutableStateOf("") }
    val ide = s.ide

    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        TvCard(title = "Antigravity IDE Bridge · ${ide?.remoteControl?.instance ?: "symon-fiery-sky"}") {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf(
                    "Report training step, VRAM, and drives",
                    "Check live endpoints and errors",
                    "Summarize recent session progress"
                ).forEach { q ->
                    TvActionButton(label = q, enabled = !s.busy, onClick = { vm.sendIdePrompt(q) })
                }
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                OutlinedTextField(
                    value = prompt,
                    onValueChange = { prompt = it },
                    label = { Text("Send command to Antigravity IDE (agy)") },
                    singleLine = true,
                    modifier = Modifier.weight(1f)
                )
                TvActionButton(
                    label = if (s.activeIdeJob?.status == "running") "Running..." else "Dispatch",
                    enabled = prompt.isNotBlank() && !s.busy,
                    active = true,
                    onClick = {
                        val text = prompt
                        prompt = ""
                        vm.sendIdePrompt(text)
                    }
                )
            }
        }

        Row(modifier = Modifier.weight(1f).fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(ide?.conversations ?: emptyList(), key = { it.id }) { c ->
                    TvCard(
                        title = c.id.take(12),
                        accent = if (c.id == s.selectedConversationId) TvEmerald else TvMuted,
                        onClick = { vm.selectIdeConversation(c.id) }
                    ) {
                        Text(c.preview.ifBlank { "(conversation)" }, color = TvText, fontSize = 13.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    }
                }
            }

            LazyColumn(modifier = Modifier.weight(1.8f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                val activeJob = s.activeIdeJob
                if (activeJob != null) {
                    item {
                        TvCard(title = "Active Job · ${activeJob.status.uppercase()}", accent = TvAmber, onClick = {}) {
                            Text(activeJob.prompt, color = TvMuted, fontSize = 12.sp)
                            Text(activeJob.responseText.ifBlank { activeJob.errorText.ifBlank { "Working..." } }, color = TvText, fontSize = 14.sp)
                        }
                    }
                }
                itemsIndexed(s.ideMessages, key = { idx, m -> "$idx-${m.stepIndex}-${m.role}" }) { _, m ->
                    TvCard(title = m.role.uppercase(), onClick = {}) {
                        Text(m.text, color = TvText, fontSize = 13.sp, maxLines = 6, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
        }
    }
}

@Composable
private fun SettingsOverlayDialog(s: SymonTvUiState, vm: SymonTvViewModel) {
    var host by remember(s.host) { mutableStateOf(s.host) }
    var email by remember { mutableStateOf("gmcdonald@symoneural.com") }
    var password by remember { mutableStateOf("") }
    var token by remember(s.bearerToken) { mutableStateOf(s.bearerToken) }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(TvBg.copy(alpha = 0.88f)),
        contentAlignment = Alignment.Center
    ) {
        TvCard(title = "SymonTV Connection · Sony BRAVIA & Fire TV", modifier = Modifier.widthIn(max = 640.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TvActionButton("https://symoneural.com", onClick = { host = "https://symoneural.com" }, active = host.contains("symoneural.com"))
                TvActionButton("Clear Host", onClick = { host = "" })
            }
            OutlinedTextField(value = host, onValueChange = { host = it }, label = { Text("Server Host") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            OutlinedTextField(value = email, onValueChange = { email = it }, label = { Text("Owner Email") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            OutlinedTextField(
                value = password,
                onValueChange = { password = it },
                label = { Text("Password (auto-mints persistent TV key)") },
                singleLine = true,
                visualTransformation = PasswordVisualTransformation(),
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(value = token, onValueChange = { token = it }, label = { Text("Or Paste Bearer Token (Optional)") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                TvActionButton(
                    label = "Sign In & Connect",
                    active = true,
                    enabled = email.isNotBlank() && password.isNotBlank() && !s.busy,
                    onClick = {
                        vm.updateConnectionConfig(host, token)
                        vm.signIn(email, password)
                    }
                )
                TvActionButton(
                    label = "Save & Refresh",
                    onClick = {
                        vm.updateConnectionConfig(host, token)
                        vm.setShowSettings(false)
                        vm.refreshAll()
                    }
                )
                TvActionButton(label = "Close", onClick = { vm.setShowSettings(false) })
            }
        }
    }
}
