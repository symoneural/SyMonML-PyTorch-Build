// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).
package com.symonsays.tv.model

enum class TvTab(val label: String) {
    OPS("Ops"),
    SYMON("Symon"),
    DOT("Dot"),
    IDE("IDE")
}

data class AuthUser(
    val id: Int,
    val email: String,
    val role: String
)

data class AuthStatus(
    val authorized: Boolean,
    val user: AuthUser?
)

data class GpuSummary(
    val available: Boolean,
    val name: String,
    val utilizationPct: Double,
    val memoryUsedMb: Double,
    val memoryTotalMb: Double,
    val temperatureC: Double,
    val powerDrawW: Double
)

data class HostSummary(
    val ramUsedGb: Double,
    val ramTotalGb: Double,
    val ramAvailableGb: Double,
    val cpuPercent: Double
)

data class DriveSummary(
    val label: String,
    val totalGb: Double,
    val usedGb: Double,
    val freeGb: Double,
    val pctUsed: Double,
    val role: String = ""
)

data class StorageBreakdownSummary(
    val minioBucketOk: Boolean,
    val minioBucketName: String,
    val minioLiveObjects: Int,
    val minioLiveGib: Double,
    val strandedExists: Boolean,
    val strandedObjects: Int,
    val strandedGib: Double,
    val unsyncedWeightCount: Int,
    val totalWeightCount: Int,
    val unsyncedWeightGib: Double,
    val backupSnapshotCount: Int,
    val symoncloudCatalogCount: Int
)

data class WatchdogSummary(
    val pipeline: String,
    val status: String,
    val currentStage: String,
    val latestStep: Int?,
    val targetStep: Int?,
    val latestLoss: Double?,
    val latestValLoss: Double?,
    val updatedUtc: String
)

data class BillingSummary(
    val stripeMode: String,
    val revenueUsd: Double,
    val tokensSold: Int,
    val tokensConsumed: Int,
    val inquiriesCount: Int,
    val goalTargetUsd: Double,
    val goalProgressPct: Double
)

data class ActiveChatModelSummary(
    val backend: String,
    val label: String,
    val buildNote: String
)

data class IdeRemoteControl(
    val active: Boolean,
    val instance: String,
    val url: String
)

data class IdeConversation(
    val id: String,
    val updatedUtc: String,
    val transcriptBytes: Int,
    val preview: String
)

data class IdeMessage(
    val stepIndex: Int,
    val role: String,
    val text: String,
    val createdAt: String
)

data class IdeJob(
    val id: String,
    val prompt: String,
    val conversationId: String,
    val status: String,
    val responseText: String,
    val errorText: String
)

data class OpsOverview(
    val customerChatEnabled: Boolean,
    val gpu: GpuSummary?,
    val host: HostSummary?,
    val activeChatModel: ActiveChatModelSummary?,
    val watchdog: WatchdogSummary?,
    val drives: List<DriveSummary>,
    val storage: StorageBreakdownSummary? = null,
    val billing: BillingSummary?,
    val remoteControl: IdeRemoteControl?
)

data class DotNote(
    val id: Int,
    val title: String,
    val content: String,
    val createdUtc: String
)

data class DotApproval(
    val id: Int,
    val actionSummary: String,
    val status: String,
    val createdUtc: String
)

data class DotOverview(
    val name: String,
    val persona: String,
    val proactiveEnabled: Boolean,
    val intervalMinutes: Int,
    val balanceTokens: Int,
    val notes: List<DotNote>,
    val approvals: List<DotApproval>
)

data class IdeStatusOverview(
    val remoteControl: IdeRemoteControl?,
    val conversations: List<IdeConversation>,
    val jobs: List<IdeJob>
)

data class TvChatLine(
    val id: Long,
    val role: String,
    val text: String
)
