// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

import Foundation

public enum ReasoningEffort: String, CaseIterable, Codable, Sendable, Identifiable {
    case off
    case moderate
    case high
    case ultra

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .off: return "Off"
        case .moderate: return "Moderate"
        case .high: return "High"
        case .ultra: return "Ultra"
        }
    }
}

public enum StudioMode: String, CaseIterable, Codable, Sendable, Identifiable {
    case chat
    case code
    case sigil
    case image

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .chat: return "Chat"
        case .code: return "Code"
        case .sigil: return "Sigils"
        case .image: return "Image"
        }
    }
}

public enum McpPrivacyMode: String, CaseIterable, Codable, Sendable, Identifiable {
    case strictLocal = "strict_local"
    case anonymous
    case full

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .strictLocal: return "Strict Local"
        case .anonymous: return "Anonymous Web"
        case .full: return "Full"
        }
    }
}

public struct ChatUsageSummary: Codable, Sendable, Equatable {
    public let promptTokens: Int?
    public let completionTokens: Int?
    public let totalTokens: Int?
    public let tokPerSec: Double?
    public let billedTokens: Int?
    public let reasoningMultiplier: Double?
    public let remainingTokens: Int?

    enum CodingKeys: String, CodingKey {
        case promptTokens = "prompt_tokens"
        case completionTokens = "completion_tokens"
        case totalTokens = "total_tokens"
        case tokPerSec = "tok_per_sec"
        case billedTokens = "billed_tokens"
        case reasoningMultiplier = "reasoning_multiplier"
        case remainingTokens = "remaining_tokens"
    }
}

public struct CustomerKeyCreateResponse: Codable, Sendable {
    public struct CustomerTokenRecord: Codable, Sendable {
        public let id: Int
        public let label: String
        public let scope: String?
        public let tokenPrefix: String?
        public let token: String

        enum CodingKeys: String, CodingKey {
            case id, label, scope, token
            case tokenPrefix = "token_prefix"
        }
    }

    public let ok: Bool
    public let token: CustomerTokenRecord
}

public struct CustomerLedgerEntry: Codable, Sendable, Identifiable {
    public let id: Int
    public let deltaTokens: Int
    public let balanceAfter: Int
    public let kind: String
    public let packId: String?
    public let note: String?
    public let createdUtc: String

    enum CodingKeys: String, CodingKey {
        case id
        case deltaTokens = "delta_tokens"
        case balanceAfter = "balance_after"
        case kind
        case packId = "pack_id"
        case note
        case createdUtc = "created_utc"
    }
}

public struct BillingBalanceResponse: Codable, Sendable {
    public let ok: Bool
    public let unlimited: Bool?
    public let role: String?
    public let email: String?
    public let balanceTokens: Int
    public let lifetimePurchased: Int?
    public let lifetimeSpent: Int?
    public let ledger: [CustomerLedgerEntry]?

    enum CodingKeys: String, CodingKey {
        case ok, unlimited, role, email, ledger
        case balanceTokens = "balance_tokens"
        case lifetimePurchased = "lifetime_purchased"
        case lifetimeSpent = "lifetime_spent"
    }
}

public struct TokenPackSummary: Codable, Sendable, Identifiable {
    public let id: String
    public let name: String
    public let priceCents: Int
    public let priceDisplay: String
    public let tokens: Int
    public let rateDisplay: String?
    public let description: String

    enum CodingKeys: String, CodingKey {
        case id, name, tokens, description
        case priceCents = "price_cents"
        case priceDisplay = "price_display"
        case rateDisplay = "rate_display"
    }
}

public struct BillingPacksResponse: Codable, Sendable {
    public let ok: Bool
    public let packs: [TokenPackSummary]
}

public struct CheckoutSessionResponse: Codable, Sendable {
    public let ok: Bool?
    public let sessionId: String
    public let checkoutUrl: String
    public let tokens: Int?

    enum CodingKeys: String, CodingKey {
        case ok, tokens
        case sessionId = "session_id"
        case checkoutUrl = "checkout_url"
    }
}

public struct ImageGenerateResponse: Codable, Sendable {
    public let ok: Bool
    public let url: String
    public let filename: String?
    public let prompt: String?
    public let width: Int?
    public let height: Int?
    public let renderSeconds: Double?
    public let model: String?
    public let tokensCharged: Int?
    public let remainingTokens: Int?

    enum CodingKeys: String, CodingKey {
        case ok, url, filename, prompt, width, height, model
        case renderSeconds = "render_seconds"
        case tokensCharged = "tokens_charged"
        case remainingTokens = "remaining_tokens"
    }
}

public struct SigilCutoutResponse: Codable, Sendable {
    public let url: String
    public let width: Int?
    public let height: Int?
    public let mode: String?
    public let matte: String?
    public let matteSeconds: Double?

    enum CodingKeys: String, CodingKey {
        case url, width, height, mode, matte
        case matteSeconds = "matte_seconds"
    }
}

public struct OpenMcpServerSummary: Codable, Sendable, Identifiable {
    public let id: String
    public let name: String?
    public let label: String?
    public let enabled: Bool?
    public let transport: String?
    public let authRequired: Bool?
    public let categories: [String]?
    public let state: String?

    public var displayName: String { label ?? name ?? id }

    enum CodingKeys: String, CodingKey {
        case id, name, label, enabled, transport, categories, state
        case authRequired = "auth_required"
    }
}

public struct OpenMcpCatalogResponse: Codable, Sendable {
    public let ok: Bool?
    public let servers: [OpenMcpServerSummary]?
    public let catalog: [OpenMcpServerSummary]?

    public var resolvedServers: [OpenMcpServerSummary] {
        servers ?? catalog ?? []
    }
}

public struct FeedbackOrganizeDraft: Codable, Sendable {
    public let needsDetails: Bool?
    public let category: String
    public let categoryLabel: String?
    public let title: String
    public let description: String

    enum CodingKeys: String, CodingKey {
        case category, title, description
        case needsDetails = "needs_details"
        case categoryLabel = "category_label"
    }
}

public struct FeedbackOrganizeResponse: Codable, Sendable {
    public let ok: Bool
    public let zeroTokens: Bool?
    public let draft: FeedbackOrganizeDraft

    enum CodingKeys: String, CodingKey {
        case ok, draft
        case zeroTokens = "zero_tokens"
    }
}

public struct FeedbackItemSummary: Codable, Sendable, Identifiable {
    public let id: Int
    public let ticketRef: String
    public let category: String
    public let categoryLabel: String?
    public let title: String
    public let description: String
    public let status: String
    public let statusLabel: String?
    public let userEmail: String?
    public let adminNote: String?
    public let source: String?
    public let conversationConsent: Bool?
    public let createdUtc: String

    enum CodingKeys: String, CodingKey {
        case id, category, title, description, status, source
        case ticketRef = "ticket_ref"
        case categoryLabel = "category_label"
        case statusLabel = "status_label"
        case userEmail = "user_email"
        case adminNote = "admin_note"
        case conversationConsent = "conversation_consent"
        case createdUtc = "created_utc"
    }
}

public struct FeedbackSubmitResponse: Codable, Sendable {
    public let ok: Bool
    public let zeroTokens: Bool?
    public let feedback: FeedbackItemSummary

    enum CodingKeys: String, CodingKey {
        case ok, feedback
        case zeroTokens = "zero_tokens"
    }
}

public struct FeedbackMineResponse: Codable, Sendable {
    public let ok: Bool
    public let items: [FeedbackItemSummary]
}
