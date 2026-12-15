import Foundation
import Hummingbird

/// Minimal request logger middleware.
struct LogRequestsMiddleware<Context: RequestContext>: RouterMiddleware {
    func handle(
        _ request: Request,
        context: Context,
        next: (Request, Context) async throws -> Response
    ) async throws -> Response {
        let start = Date()
        do {
            let res = try await next(request, context)
            let ms = Int(Date().timeIntervalSince(start) * 1000)
            print("[\(res.status.code)] \(request.method) \(request.uri.path) (\(ms)ms)")
            return res
        } catch {
            let ms = Int(Date().timeIntervalSince(start) * 1000)
            print("[500] \(request.method) \(request.uri.path) (\(ms)ms) error=\(error)")
            throw error
        }
    }
}
