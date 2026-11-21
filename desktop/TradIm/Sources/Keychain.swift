import Foundation
import Security

/// API keys live only in the macOS Keychain, never in files or UserDefaults.
/// They reach the backend as environment variables of its process.
enum Keychain {
    private static let service = "com.imtiyaz.tradim"

    static func get(_ account: String) -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    /// An empty value deletes the item.
    @discardableResult
    static func set(_ value: String, for account: String) -> Bool {
        let base: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        let value = value.trimmingCharacters(in: .whitespacesAndNewlines)
        if value.isEmpty {
            let status = SecItemDelete(base as CFDictionary)
            return status == errSecSuccess || status == errSecItemNotFound
        }
        let data = Data(value.utf8)
        let status = SecItemUpdate(base as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if status == errSecItemNotFound {
            var add = base
            add[kSecValueData as String] = data
            add[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
            return SecItemAdd(add as CFDictionary, nil) == errSecSuccess
        }
        return status == errSecSuccess
    }
}

/// Keys shared by both profiles. Raw values are the backend's env var names.
enum SharedSecret: String, CaseIterable, Identifiable {
    case anthropic = "ANTHROPIC_API_KEY"
    case zoya = "ZOYA_API_KEY"
    case finnhub = "FINNHUB_API_KEY"
    case polygon = "POLYGON_API_KEY"
    case telegramToken = "TELEGRAM_BOT_TOKEN"
    case telegramChat = "TELEGRAM_CHAT_ID"

    var id: String { rawValue }

    var label: String {
        switch self {
        case .anthropic: return "Anthropic API key"
        case .zoya: return "Zoya API key"
        case .finnhub: return "Finnhub API key"
        case .polygon: return "Polygon API key (optional)"
        case .telegramToken: return "Telegram bot token (optional)"
        case .telegramChat: return "Telegram chat ID (optional)"
        }
    }

    var isSecret: Bool { self != .telegramChat }
}

/// Alpaca keys, one pair per profile.
enum AlpacaSecret: String, CaseIterable {
    case key = "ALPACA_KEY"
    case secret = "ALPACA_SECRET"

    func account(_ profile: Profile) -> String { "\(profile.rawValue).\(rawValue)" }
}
