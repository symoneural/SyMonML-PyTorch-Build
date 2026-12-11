// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public struct AuthUserSummary: Codable, Sendable, Equatable {
    public let id: Int
    public let email: String
    public let role: String
    public let active: Bool?
}

public struct LoginPayload: Codable, Sendable {
    public let email: String
    public let password: String
}

public struct LoginResponse: Codable, Sendable {
    public let ok: Bool
    public let user: AuthUserSummary?
    public let redirect: String?
}

public struct AuthStatusResponse: Codable, Sendable {
    public let authorized: Bool?
    public let authenticated: Bool?
    public let user: AuthUserSummary?
}

public struct AdminTokenMintResponse: Codable, Sendable {
    public struct TokenItem: Codable, Sendable {
        public let id: Int
        public let label: String
        public let scope: String?
        public let token: String
    }

    public let ok: Bool
    public let token: TokenItem
}

public struct GpuTelemetrySummary: Codable, Sendable {
    public let available: Bool?
    public let name: String?
    public let utilizationPct: Double?
    public let memoryUsedMb: Double?
    public let memoryTotalMb: Double?
    public let temperatureC: Double?
    public let powerDrawW: Double?

    enum CodingKeys: String, CodingKey {
        case available
        case name
        case utilizationPct = "utilization_pct"
        case memoryUsedMb = "memory_used_mb"
        case memoryTotalMb = "memory_total_mb"
        case temperatureC = "temperature_c"
        case powerDrawW = "power_draw_w"
    }
}

public struct HostTelemetrySummary: Codable, Sendable {
    public let ramUsedGb: Double?
    public let ramTotalGb: Double?
    public let ramAvailableGb: Double?
    public let cpuPercent: Double?

    enum CodingKeys: String, CodingKey {
        case ramUsedGb = "ram_used_gb"
        case ramTotalGb = "ram_total_gb"
        case ramAvailableGb = "ram_available_gb"
        case cpuPercent = "cpu_percent"
    }
}

public struct DriveUsageSummary: Codable, Sendable, Identifiable {
    public var id: String { label }
    public let label: String
    public let totalGb: Double
    public let usedGb: Double
    public let freeGb: Double
    public let pctUsed: Double

    enum CodingKeys: String, CodingKey {
        case label
        case totalGb = "total_gb"
        case usedGb = "used_gb"
        case freeGb = "free_gb"
        case pctUsed = "pct_used"
    }
}

public struct WatchdogStageSummary: Codable, Sendable, Identifiable {
    public var id: String { name }
    public let name: String
    public let kind: String?
    public let status: String
    public let restarts: Int?
}

public struct WatchdogStatusSummary: Codable, Sendable {
    public let pipeline: String?
    public let status: String?
    public let currentStage: String?
    public let latestStep: Int?
    public let targetStep: Int?
    public let latestLoss: Double?
    public let latestValLoss: Double?
    public let updatedUtc: String?
    public let stages: [WatchdogStageSummary]?

    enum CodingKeys: String, CodingKey {
        case pipeline
        case status
        case currentStage = "current_stage"
        case latestStep = "latest_step"
        case targetStep = "target_step"
        case latestLoss = "latest_loss"
        case latestValLoss = "latest_val_loss"
        case updatedUtc = "updated_utc"
        case stages
    }
}

public struct BillingGoalSummary: Codable, Sendable {
    public let targetUsd: Double?
    public let progressPct: Double?
    public let label: String?

    enum CodingKeys: String, CodingKey {
        case targetUsd = "target_usd"
        case progressPct = "progress_pct"
        case label
    }
}

public struct StripeStatusSummary: Codable, Sendable {
    public let configured: Bool?
    public let mode: String?
}

public struct AdminBillingSummary: Codable, Sendable {
    public let stripe: StripeStatusSummary?
    public let revenueUsd: Double?
    public let tokensSold: Int?
    public let tokensConsumed: Int?
    public let inquiriesCount: Int?
    public let hardwareGoal: BillingGoalSummary?

    enum CodingKeys: String, CodingKey {
        case stripe
        case revenueUsd = "revenue_usd"
        case tokensSold = "tokens_sold"
        case tokensConsumed = "tokens_consumed"
        case inquiriesCount = "inquiries_count"
        case hardwareGoal = "hardware_goal"
    }
}

public struct ActiveModelMetaSummary: Codable, Sendable {
    public let backend: String?
    public let label: String?
    public let buildNote: String?

    enum CodingKeys: String, CodingKey {
        case backend
        case label
        case buildNote = "build_note"
    }
}

public struct IdeRemoteControlSummary: Codable, Sendable {
    public let active: Bool?
    public let instance: String?
    public let url: String?
}

public struct IdeConversationSummary: Codable, Sendable, Identifiable {
    public let id: String
    public let source: String?
    public let resumable: Bool?
    public let updatedUtc: String?
    public let transcriptBytes: Int?
    public let preview: String?

    enum CodingKeys: String, CodingKey {
        case id
        case source
        case resumable
        case updatedUtc = "updated_utc"
        case transcriptBytes = "transcript_bytes"
        case preview
    }
}

public struct IdeWorkspaceLockSummary: Codable, Sendable {
    public let locked: Bool
    public let activeJobId: String?
    public let mode: String?
    public let conversationId: String?
    public let requestedBy: String?
    public let startedUtc: String?

    enum CodingKeys: String, CodingKey {
        case locked
        case activeJobId = "active_job_id"
        case mode
        case conversationId = "conversation_id"
        case requestedBy = "requested_by"
        case startedUtc = "started_utc"
    }
}

public struct IdeTranscriptMessage: Codable, Sendable, Identifiable {
    public var id: String { "\(stepIndex ?? -1)-\(createdAt ?? "")-\(role)" }
    public let stepIndex: Int?
    public let role: String
    public let type: String?
    public let text: String
    public let createdAt: String?

    enum CodingKeys: String, CodingKey {
        case stepIndex = "step_index"
        case role
        case type
        case text
        case createdAt = "created_at"
    }
}

public struct IdeTranscriptResponse: Codable, Sendable {
    public let ok: Bool
    public let conversationId: String
    public let messages: [IdeTranscriptMessage]

    enum CodingKeys: String, CodingKey {
        case ok
        case conversationId = "conversation_id"
        case messages
    }
}

public struct IdeAttachmentSummary: Codable, Sendable, Identifiable, Equatable {
    public let id: String
    public let filename: String
    public let mimeType: String
    public let sizeBytes: Int
    public let relPath: String?
    public let absPath: String?
    public let createdUtc: String?

    enum CodingKeys: String, CodingKey {
        case id
        case filename
        case mimeType = "mime_type"
        case sizeBytes = "size_bytes"
        case relPath = "rel_path"
        case absPath = "abs_path"
        case createdUtc = "created_utc"
    }
}

public struct IdeAttachmentUploadResponse: Codable, Sendable {
    public let ok: Bool
    public let attachment: IdeAttachmentSummary
}

public struct IdeAttachmentsListResponse: Codable, Sendable {
    public let ok: Bool
    public let attachments: [IdeAttachmentSummary]
}

public struct IdeJobSummary: Codable, Sendable, Identifiable {
    public let id: String
    public let prompt: String
    public let conversationId: String?
    public let mode: String?
    public let status: String
    public let responseText: String?
    public let errorText: String?
    public let durationSeconds: Double?
    public let attachments: [IdeAttachmentSummary]?
    public let createdUtc: String?
    public let finishedUtc: String?

    enum CodingKeys: String, CodingKey {
        case id
        case prompt
        case conversationId = "conversation_id"
        case mode
        case status
        case responseText = "response_text"
        case errorText = "error_text"
        case durationSeconds = "duration_seconds"
        case attachments
        case createdUtc = "created_utc"
        case finishedUtc = "finished_utc"
    }
}

public struct IdeOverviewSummary: Codable, Sendable {
    public let remoteControl: IdeRemoteControlSummary?
    public let workspaceLock: IdeWorkspaceLockSummary?
    public let conversations: [IdeConversationSummary]?
    public let jobs: [IdeJobSummary]?
    public let attachments: [IdeAttachmentSummary]?

    enum CodingKeys: String, CodingKey {
        case remoteControl = "remote_control"
        case workspaceLock = "workspace_lock"
        case conversations
        case jobs
        case attachments
    }
}

public struct IdeStatusResponse: Codable, Sendable {
    public let ok: Bool
    public let remoteControl: IdeRemoteControlSummary?
    public let workspaceLock: IdeWorkspaceLockSummary?
    public let conversations: [IdeConversationSummary]
    public let jobs: [IdeJobSummary]
    public let attachments: [IdeAttachmentSummary]?

    enum CodingKeys: String, CodingKey {
        case ok
        case remoteControl = "remote_control"
        case workspaceLock = "workspace_lock"
        case conversations
        case jobs
        case attachments
    }
}

public struct IdeDispatchResponse: Codable, Sendable {
    public let ok: Bool
    public let job: IdeJobSummary
}

public struct AdminOpsOverviewResponse: Codable, Sendable {
    public let ok: Bool
    public let customerChatEnabled: Bool
    public let gpu: GpuTelemetrySummary?
    public let host: HostTelemetrySummary?
    public let activeChatModel: ActiveModelMetaSummary?
    public let watchdog: WatchdogStatusSummary?
    public let drives: [DriveUsageSummary]?
    public let rcloneTail: String?
    public let billing: AdminBillingSummary?
    public let ide: IdeOverviewSummary?

    enum CodingKeys: String, CodingKey {
        case ok
        case customerChatEnabled = "customer_chat_enabled"
        case gpu
        case host
        case activeChatModel = "active_chat_model"
        case watchdog
        case drives
        case rcloneTail = "rclone_tail"
        case billing
        case ide
    }
}

public struct DotProfileSummary: Codable, Sendable {
    public let userId: Int
    public let name: String
    public let color: String
    public let persona: String
    public let proactiveEnabled: Bool
    public let intervalMinutes: Int
    public let lastTickUtc: String?

    enum CodingKeys: String, CodingKey {
        case userId = "user_id"
        case name
        case color
        case persona
        case proactiveEnabled = "proactive_enabled"
        case intervalMinutes = "interval_minutes"
        case lastTickUtc = "last_tick_utc"
    }
}

public struct DotTaskSummary: Codable, Sendable, Identifiable {
    public let id: Int
    public let title: String
    public let instructions: String
    public let targetUrl: String?
    public let status: String
    public let cadenceMinutes: Int
    public let lastRunUtc: String?

    enum CodingKeys: String, CodingKey {
        case id
        case title
        case instructions
        case targetUrl = "target_url"
        case status
        case cadenceMinutes = "cadence_minutes"
        case lastRunUtc = "last_run_utc"
    }
}

public struct DotNoteSummary: Codable, Sendable, Identifiable {
    public let id: Int
    public let title: String
    public let content: String
    public let kind: String?
    public let tokensUsed: Int?
    public let createdUtc: String

    enum CodingKeys: String, CodingKey {
        case id
        case title
        case content
        case kind
        case tokensUsed = "tokens_used"
        case createdUtc = "created_utc"
    }
}

public struct DotApprovalSummary: Codable, Sendable, Identifiable {
    public let id: Int
    public let actionSummary: String
    public let actionPayload: String?
    public let status: String
    public let createdUtc: String

    enum CodingKeys: String, CodingKey {
        case id
        case actionSummary = "action_summary"
        case actionPayload = "action_payload"
        case status
        case createdUtc = "created_utc"
    }
}

public struct DotOverviewResponse: Codable, Sendable {
    public let ok: Bool
    public let balanceTokens: Int
    public let customerChatEnabled: Bool
    public let dot: DotProfileSummary
    public let tasks: [DotTaskSummary]
    public let notes: [DotNoteSummary]
    public let approvals: [DotApprovalSummary]

    enum CodingKeys: String, CodingKey {
        case ok
        case balanceTokens = "balance_tokens"
        case customerChatEnabled = "customer_chat_enabled"
        case dot
        case tasks
        case notes
        case approvals
    }
}

public struct DotTickResponse: Codable, Sendable {
    public let ok: Bool
    public let status: String?
    public let detail: String?
    public let note: DotNoteSummary?
    public let tokensUsed: Int?

    enum CodingKeys: String, CodingKey {
        case ok
        case status
        case detail
        case note
        case tokensUsed = "tokens_used"
    }
}

public struct SimpleOkResponse: Codable, Sendable {
    public let ok: Bool
}
