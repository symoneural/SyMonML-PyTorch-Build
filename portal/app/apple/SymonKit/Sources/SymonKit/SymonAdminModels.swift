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

public struct OAuthExchangePayload: Codable, Sendable {
    public let code: String
}

public struct OAuthProviderInfo: Codable, Sendable, Equatable {
    public let enabled: Bool
    public let label: String?
    public let startUrl: String?
    public let callbackPath: String?

    enum CodingKeys: String, CodingKey {
        case enabled, label
        case startUrl = "start_url"
        case callbackPath = "callback_path"
    }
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
    public let oauthProviders: [String: OAuthProviderInfo]?

    enum CodingKeys: String, CodingKey {
        case authorized, authenticated, user
        case oauthProviders = "oauth_providers"
    }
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
    public let powerLimitW: Double?
    public let driverVersion: String?
    public let cudaVersion: String?
    public let pciBusId: String?
    public let computeCapability: String?
    public let smCount: Int?
    public let smClockMhz: Int?
    public let memClockMhz: Int?
    public let fanPct: Int?
    public let pcieGen: Int?
    public let pcieWidth: Int?
    public let vramFreeMb: Double?
    public let vramUsedPct: Double?
    public let memUtilPct: Double?
    public let graphicsClockMhz: Int?
    public let nvidiaSmiRaw: String?

    enum CodingKeys: String, CodingKey {
        case available
        case name
        case utilizationPct = "utilization_pct"
        case memoryUsedMb = "memory_used_mb"
        case memoryTotalMb = "memory_total_mb"
        case temperatureC = "temperature_c"
        case powerDrawW = "power_draw_w"
        case powerLimitW = "power_limit_w"
        case driverVersion = "driver_version"
        case cudaVersion = "cuda_version"
        case pciBusId = "pci_bus_id"
        case computeCapability = "compute_capability"
        case smCount = "sm_count"
        case smClockMhz = "sm_clock_mhz"
        case memClockMhz = "mem_clock_mhz"
        case fanPct = "fan_pct"
        case pcieGen = "pcie_gen"
        case pcieWidth = "pcie_width"
        case vramFreeMb = "vram_free_mb"
        case vramUsedPct = "vram_used_pct"
        case memUtilPct = "mem_util_pct"
        case graphicsClockMhz = "graphics_clock_mhz"
        case nvidiaSmiRaw = "nvidia_smi_raw"
    }
}

public struct HostTelemetrySummary: Codable, Sendable {
    public let ramUsedGb: Double?
    public let ramTotalGb: Double?
    public let ramAvailableGb: Double?
    public let ramUsedPct: Double?
    public let cpuPercent: Double?
    public let cpuModel: String?
    public let cpuCores: Int?
    public let load1m: Double?
    public let load5m: Double?
    public let load15m: Double?
    public let kernel: String?
    public let uptimeHr: Double?

    enum CodingKeys: String, CodingKey {
        case ramUsedGb = "ram_used_gb"
        case ramTotalGb = "ram_total_gb"
        case ramAvailableGb = "ram_available_gb"
        case ramUsedPct = "ram_used_pct"
        case cpuPercent = "cpu_percent"
        case cpuModel = "cpu_model"
        case cpuCores = "cpu_cores"
        case load1m = "load_1m"
        case load5m = "load_5m"
        case load15m = "load_15m"
        case kernel
        case uptimeHr = "uptime_hr"
    }
}

public struct GpuComputeModeSummary: Codable, Sendable {
    public let available: Bool?
    public let ok: Bool?
    public let summary: String?
}

public struct DriveUsageSummary: Codable, Sendable, Identifiable {
    public var id: String { label }
    public let label: String
    public let role: String?
    public let totalGb: Double
    public let usedGb: Double
    public let freeGb: Double
    public let pctUsed: Double

    enum CodingKeys: String, CodingKey {
        case label
        case role
        case totalGb = "total_gb"
        case usedGb = "used_gb"
        case freeGb = "free_gb"
        case pctUsed = "pct_used"
    }
}

public struct StrandedStoreSummary: Codable, Sendable {
    public let exists: Bool
    public let storeId: String?
    public let bucket: String?
    public let xlMetaObjects: Int
    public let totalBytes: Int64
    public let totalGib: Double
    public let status: String

    enum CodingKeys: String, CodingKey {
        case exists
        case storeId = "store_id"
        case bucket
        case xlMetaObjects = "xl_meta_objects"
        case totalBytes = "total_bytes"
        case totalGib = "total_gib"
        case status
    }
}

public struct MinioBucketStorageSummary: Codable, Sendable {
    public let ok: Bool
    public let alias: String?
    public let bucket: String
    public let mountpoint: String?
    public let objectCount: Int
    public let totalBytes: Int64
    public let totalGib: Double
    public let error: String?
    public let strandedPrecutoverStore: StrandedStoreSummary?

    enum CodingKeys: String, CodingKey {
        case ok
        case alias
        case bucket
        case mountpoint
        case objectCount = "object_count"
        case totalBytes = "total_bytes"
        case totalGib = "total_gib"
        case error
        case strandedPrecutoverStore = "stranded_precutover_store"
    }
}

public struct UnsyncedWeightsSummary: Codable, Sendable {
    public let totalCount: Int
    public let totalGib: Double
    public let notInLiveMinioCount: Int
    public let notInLiveMinioGib: Double

    enum CodingKeys: String, CodingKey {
        case totalCount = "total_count"
        case totalGib = "total_gib"
        case notInLiveMinioCount = "not_in_live_minio_count"
        case notInLiveMinioGib = "not_in_live_minio_gib"
    }
}

public struct UnsynchronizedArtifactsSummary: Codable, Sendable {
    public let trainingWeights: UnsyncedWeightsSummary?

    enum CodingKeys: String, CodingKey {
        case trainingWeights = "training_weights"
    }
}

public struct StorageBackupSummary: Codable, Sendable {
    public let snapshotCount: Int
    public let latestSnapshotId: String?
    public let latestCreatedUtc: String?
    public let liveDatabaseCount: Int?
    public let schedulerRunning: Bool?

    enum CodingKeys: String, CodingKey {
        case snapshotCount = "snapshot_count"
        case latestSnapshotId = "latest_snapshot_id"
        case latestCreatedUtc = "latest_created_utc"
        case liveDatabaseCount = "live_database_count"
        case schedulerRunning = "scheduler_running"
    }
}

public struct SymonCloudDevStorageSummary: Codable, Sendable {
    public let remote: String?
    public let catalogCount: Int
    public let totalGib: Double?
    public let updatedUtc: String?

    enum CodingKeys: String, CodingKey {
        case remote
        case catalogCount = "catalog_count"
        case totalGib = "total_gib"
        case updatedUtc = "updated_utc"
    }
}

public struct PersonalBisyncSummary: Codable, Sendable {
    public let mountpoint: String?
    public let separateFromMinioAndDev: Bool?
    public let freeGb: Double?
    public let pctUsed: Double?
    public let logTail: String?

    enum CodingKeys: String, CodingKey {
        case mountpoint
        case separateFromMinioAndDev = "separate_from_minio_and_dev"
        case freeGb = "free_gb"
        case pctUsed = "pct_used"
        case logTail = "log_tail"
    }
}

public struct SymonCloudStorageSummary: Codable, Sendable {
    public let devStorage: SymonCloudDevStorageSummary?
    public let personalGdriveBisync: PersonalBisyncSummary?

    enum CodingKeys: String, CodingKey {
        case devStorage = "dev_storage"
        case personalGdriveBisync = "personal_gdrive_bisync"
    }
}

public struct StorageOverviewSummary: Codable, Sendable {
    public let minioBucket: MinioBucketStorageSummary?
    public let unsynchronizedArtifacts: UnsynchronizedArtifactsSummary?
    public let backups: StorageBackupSummary?
    public let symoncloud: SymonCloudStorageSummary?

    enum CodingKeys: String, CodingKey {
        case minioBucket = "minio_bucket"
        case unsynchronizedArtifacts = "unsynchronized_artifacts"
        case backups
        case symoncloud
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
    public let activeTrainingModelId: String?
    public let training: TrainingActiveSnapshot?
    public let gpuComputeMode: GpuComputeModeSummary?
    public let activeChatModel: ActiveModelMetaSummary?
    public let watchdog: WatchdogStatusSummary?
    public let drives: [DriveUsageSummary]?
    public let storage: StorageOverviewSummary?
    public let rcloneTail: String?
    public let billing: AdminBillingSummary?
    public let ide: IdeOverviewSummary?

    enum CodingKeys: String, CodingKey {
        case ok
        case customerChatEnabled = "customer_chat_enabled"
        case gpu
        case host
        case activeTrainingModelId = "active_training_model_id"
        case training
        case gpuComputeMode = "gpu_compute_mode"
        case activeChatModel = "active_chat_model"
        case watchdog
        case drives
        case storage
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

public struct TrainingLossPoint: Codable, Sendable, Identifiable {
    public var id: Int { step }
    public let step: Int
    public let loss: Double
}

public struct TrainingEvalPoint: Codable, Sendable, Identifiable {
    public var id: Int { step }
    public let step: Int
    public let valLoss: Double
    public let ppl: Double?
    public let tokensSeenM: Double?

    enum CodingKeys: String, CodingKey {
        case step
        case valLoss = "val_loss"
        case ppl
        case tokensSeenM = "tokens_seen_m"
    }
}

public struct TrainingLiveMetricsSummary: Codable, Sendable {
    public let stage: String?
    public let step: Int?
    public let maxSteps: Int?
    public let progressPct: Double?
    public let loss: Double?
    public let reward: Double?
    public let lr: String?
    public let gnorm: Double?
    public let tokPerSec: Int?
    public let secPerStep: Double?
    public let vramPeakGb: Double?
    public let vramReservedGb: Double?
    public let eta: String?
    public let valLoss: Double?
    public let ppl: Double?
    public let tokensSeenM: Double?
    public let adaptive: String?
    public let lossHistory: [TrainingLossPoint]?
    public let evalHistory: [TrainingEvalPoint]?

    enum CodingKeys: String, CodingKey {
        case stage
        case step
        case maxSteps = "max_steps"
        case progressPct = "progress_pct"
        case loss
        case reward
        case lr
        case gnorm
        case tokPerSec = "tok_per_sec"
        case secPerStep = "sec_per_step"
        case vramPeakGb = "vram_peak_gb"
        case vramReservedGb = "vram_reserved_gb"
        case eta
        case valLoss = "val_loss"
        case ppl
        case tokensSeenM = "tokens_seen_m"
        case adaptive
        case lossHistory = "loss_history"
        case evalHistory = "eval_history"
    }
}

public struct TrainingLiveProcessSummary: Codable, Sendable, Identifiable {
    public var id: Int { pid }
    public let pid: Int
    public let ppid: Int?
    public let elapsedSec: Int?
    public let cpuPct: Double?
    public let memPct: Double?
    public let stat: String?
    public let modelId: String?
    public let isWatchdog: Bool?
    public let cmd: String?

    enum CodingKeys: String, CodingKey {
        case pid
        case ppid
        case elapsedSec = "elapsed_sec"
        case cpuPct = "cpu_pct"
        case memPct = "mem_pct"
        case stat
        case modelId = "model_id"
        case isWatchdog = "is_watchdog"
        case cmd
    }
}

public struct TrainingActiveJobSummary: Codable, Sendable {
    public let runId: String?
    public let jobId: String?
    public let modelId: String?
    public let modelName: String?
    public let name: String?
    public let status: String?
    public let logFile: String?
    public let elapsedSec: Int?

    enum CodingKeys: String, CodingKey {
        case runId = "run_id"
        case jobId = "job_id"
        case modelId = "model_id"
        case modelName = "model_name"
        case name
        case status
        case logFile = "log_file"
        case elapsedSec = "elapsed_sec"
    }
}

public struct TrainingActiveSnapshot: Codable, Sendable {
    public let activeTrainingModelId: String?
    public let job: TrainingActiveJobSummary?
    public let metrics: TrainingLiveMetricsSummary?
    public let logTail: String?
    public let watchdog: WatchdogStatusSummary?

    enum CodingKeys: String, CodingKey {
        case activeTrainingModelId = "active_training_model_id"
        case job
        case metrics
        case logTail = "log_tail"
        case watchdog
    }
}

public struct TrainingMonitorModelSummary: Codable, Sendable {
    public let id: String
    public let name: String?
    public let family: String?
    public let status: String?
    public let enabled: Bool?
}

public struct TrainingMonitorResponse: Codable, Sendable {
    public let ok: Bool
    public let gpu: GpuTelemetrySummary?
    public let host: HostTelemetrySummary?
    public let gpuComputeMode: GpuComputeModeSummary?
    public let model: TrainingMonitorModelSummary?
    public let isTraining: Bool?
    public let activeTrainingModelId: String?
    public let activeTrainingModels: [String]?
    public let watchdog: WatchdogStatusSummary?
    public let liveProcesses: [TrainingLiveProcessSummary]?
    public let metrics: TrainingLiveMetricsSummary?
    public let logFile: String?
    public let logTotalLines: Int?
    public let logText: String?

    enum CodingKeys: String, CodingKey {
        case ok
        case gpu
        case host
        case gpuComputeMode = "gpu_compute_mode"
        case model
        case isTraining = "is_training"
        case activeTrainingModelId = "active_training_model_id"
        case activeTrainingModels = "active_training_models"
        case watchdog
        case liveProcesses = "live_processes"
        case metrics
        case logFile = "log_file"
        case logTotalLines = "log_total_lines"
        case logText = "log_text"
    }
}

public struct AdminFeedbackInboxResponse: Codable, Sendable {
    public let ok: Bool
    public let items: [FeedbackItemSummary]
    public let countsByStatus: [String: Int]?
    public let total: Int?

    enum CodingKeys: String, CodingKey {
        case ok, items, total
        case countsByStatus = "counts_by_status"
    }
}

public struct AdminUserListResponse: Codable, Sendable {
    public struct UserEntry: Codable, Sendable, Identifiable {
        public let id: Int
        public let email: String
        public let role: String
        public let active: Bool
        public let createdUtc: String?

        enum CodingKeys: String, CodingKey {
            case id, email, role, active
            case createdUtc = "created_utc"
        }
    }

    public let ok: Bool
    public let users: [UserEntry]
}

public struct AdminModelsResponse: Codable, Sendable {
    public let ok: Bool
    public let models: [TrainingMonitorModelSummary]
}

public struct AdminBillingGrantResponse: Codable, Sendable {
    public struct WalletSummary: Codable, Sendable {
        public let userId: Int?
        public let email: String?
        public let balanceTokens: Int

        enum CodingKeys: String, CodingKey {
            case email
            case userId = "user_id"
            case balanceTokens = "balance_tokens"
        }
    }

    public let ok: Bool
    public let wallet: WalletSummary
}
