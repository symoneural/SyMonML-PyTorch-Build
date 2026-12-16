// SymonStack Native C++ Resident Stdio Inference & Vision Engine
// Links llama.cpp server-context & mtmd directly over stdin/stdout NDJSON pipes.
// Zero HTTP servers, zero TCP ports, zero loopback sockets.

#include "server-context.h"
#include "server-common.h"
#include "server-http.h"
#include "server-stream.h"
#include "arg.h"
#include "common.h"
#include "llama.h"
#include "log.h"

#include <nlohmann/json.hpp>

#include <atomic>
#include <clocale>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <exception>
#include <iostream>
#include <map>
#include <memory>
#include <mutex>
#include <signal.h>
#include <string>
#include <thread>
#include <unistd.h>
#include <vector>

#if defined(__has_include)
#  if __has_include(<nvtx3/nvToolsExt.h>)
#    include <nvtx3/nvToolsExt.h>
#    define SYMON_HAS_NVTX3 1
#  else
#    define SYMON_HAS_NVTX3 0
#  endif
#else
#  define SYMON_HAS_NVTX3 0
#endif

using njson = nlohmann::json;

namespace {

bool g_nvtx_enabled = false;

inline void symon_nvtx_push(const char * label) noexcept {
#if SYMON_HAS_NVTX3
    if (__builtin_expect(g_nvtx_enabled, 0)) {
        nvtxRangePushA(label);
    }
#else
    (void)label;
#endif
}

inline void symon_nvtx_pop() noexcept {
#if SYMON_HAS_NVTX3
    if (__builtin_expect(g_nvtx_enabled, 0)) {
        nvtxRangePop();
    }
#endif
}

inline void symon_nvtx_mark(const char * label) noexcept {
#if SYMON_HAS_NVTX3
    if (__builtin_expect(g_nvtx_enabled, 0)) {
        nvtxMarkA(label);
    }
#else
    (void)label;
#endif
}

struct SymonNvtxPhaseGuard {
    bool active = false;

    void enter(const char * label) noexcept {
        if (__builtin_expect(g_nvtx_enabled, 0)) {
            if (active) {
                symon_nvtx_pop();
            }
            symon_nvtx_push(label);
            active = true;
        }
    }

    void exit() noexcept {
        if (__builtin_expect(active, 0)) {
            symon_nvtx_pop();
            active = false;
        }
    }

    ~SymonNvtxPhaseGuard() {
        exit();
    }
};

// Returns true for the first SSE chunk that carries generated token content (not [DONE] or keepalive).
bool is_stream_token_chunk(const std::string & chunk) noexcept {
    if (chunk.find("data:") == std::string::npos) {
        return false;
    }
    if (chunk.find("[DONE]") != std::string::npos &&
        chunk.find("\"delta\"") == std::string::npos &&
        chunk.find("\"text\"") == std::string::npos) {
        return false;
    }
    return chunk.find("\"content\"") != std::string::npos ||
           chunk.find("\"reasoning_content\"") != std::string::npos ||
           chunk.find("\"text\"") != std::string::npos;
}

} // namespace

int main(int argc, char ** argv) {
    // Isolate protocol stdout from any accidental C/CUDA library printf() output
    const int proto_fd = dup(STDOUT_FILENO);
    if (proto_fd < 0) {
        fprintf(stderr, "symon-stdio: dup(STDOUT_FILENO) failed\n");
        return 1;
    }
    FILE * proto_out = fdopen(proto_fd, "w");
    if (!proto_out) {
        fprintf(stderr, "symon-stdio: fdopen failed\n");
        return 1;
    }
    dup2(STDERR_FILENO, STDOUT_FILENO);

    std::setlocale(LC_NUMERIC, "C");
    {
        const char * nvtx_env = std::getenv("SYMON_NVTX");
        g_nvtx_enabled = (nvtx_env != nullptr && std::strcmp(nvtx_env, "1") == 0);
    }
#ifndef _WIN32
    signal(SIGPIPE, SIG_IGN);
#endif

    std::mutex out_mtx;
    auto emit = [&](const njson & obj) {
        std::string line = obj.dump(-1, ' ', false, njson::error_handler_t::replace) + "\n";
        std::lock_guard<std::mutex> lk(out_mtx);
        fwrite(line.data(), 1, line.size(), proto_out);
        fflush(proto_out);
    };

    common_params params;
    common_init();
    server_stream_session_manager_start();

    if (!common_params_parse(argc, argv, params, LLAMA_EXAMPLE_SERVER)) {
        emit({{"event", "error"}, {"error", "invalid arguments"}});
        return 1;
    }

    llama_backend_init();
    llama_numa_init(params.numa);

    server_context ctx_server;
    server_routes routes(params, ctx_server);
    routes.init_routes();

    if (!ctx_server.load_model(params)) {
        emit({{"event", "error"}, {"error", "failed to load GGUF model"}});
        server_stream_session_manager_stop();
        llama_backend_free();
        return 1;
    }

    routes.update_meta(ctx_server);
    const auto meta = ctx_server.get_meta();

    std::atomic<bool> stopping{false};
    std::atomic<int> active_jobs{0};
    std::mutex jobs_mtx;
    std::condition_variable jobs_cv;

    std::thread loop_th([&]() {
        ctx_server.start_loop();
    });

    emit({
        {"event", "ready"},
        {"status", "ok"},
        {"transport", "stdio"},
        {"model", meta.model_name},
        {"model_path", meta.model_path},
        {"has_mtmd", meta.has_mtmd},
        {"has_inp_image", meta.has_inp_image},
        {"slot_n_ctx", meta.slot_n_ctx},
    });

    auto handle_request = [&](njson req_j) {
        struct Guard {
            std::atomic<int> & c;
            std::mutex & m;
            std::condition_variable & cv;
            ~Guard() {
                if (c.fetch_sub(1) == 1) {
                    std::lock_guard<std::mutex> lk(m);
                    cv.notify_all();
                }
            }
        } guard{active_jobs, jobs_mtx, jobs_cv};

        const std::string id = req_j.contains("id") && req_j["id"].is_string()
            ? req_j["id"].get<std::string>()
            : std::to_string(req_j.value("id", 0));
        const std::string op = req_j.value("op", "");

        try {
            std::map<std::string, std::string> qparams;
            if (req_j.contains("params") && req_j["params"].is_object()) {
                for (auto & [k, v] : req_j["params"].items()) {
                    qparams[k] = v.is_string() ? v.get<std::string>() : v.dump();
                }
            }
            std::map<std::string, std::string> headers;
            if (req_j.contains("headers") && req_j["headers"].is_object()) {
                for (auto & [k, v] : req_j["headers"].items()) {
                    headers[k] = v.is_string() ? v.get<std::string>() : v.dump();
                }
            }
            std::string body_str;
            if (req_j.contains("body")) {
                body_str = req_j["body"].is_string() ? req_j["body"].get<std::string>() : req_j["body"].dump();
            }

            std::function<bool()> should_stop = [&stopping]() {
                return stopping.load(std::memory_order_relaxed);
            };
            server_http_req hreq{
                std::move(qparams),
                std::move(headers),
                "/" + op,
                "",
                std::move(body_str),
                {},
                should_stop,
            };

            const bool is_infer_op =
                (op == "chat_completions" || op == "completions" || op == "legacy_completions");
            const bool req_stream =
                req_j.contains("body") && req_j["body"].is_object() && req_j["body"].value("stream", false);

            SymonNvtxPhaseGuard nvtx_phase;
            if (is_infer_op) {
                nvtx_phase.enter(req_stream ? "symon_stdio.prefill" : "symon_stdio.prefill_decode");
            }

            server_http_res_ptr res;
            if (op == "health") {
                res = routes.get_health(hreq);
                emit({
                    {"id", id},
                    {"event", "result"},
                    {"status", 200},
                    {"body", {
                        {"status", "ok"},
                        {"transport", "stdio"},
                        {"model", meta.model_name},
                        {"has_mtmd", meta.has_mtmd},
                        {"has_inp_image", meta.has_inp_image},
                        {"slot_n_ctx", meta.slot_n_ctx},
                    }},
                });
                return;
            } else if (op == "models") {
                res = routes.get_models(hreq);
            } else if (op == "metrics") {
                res = routes.get_metrics(hreq);
            } else if (op == "props") {
                res = routes.get_props(hreq);
            } else if (op == "slots") {
                res = routes.get_slots(hreq);
            } else if (op == "chat_completions") {
                res = routes.post_chat_completions(hreq);
            } else if (op == "completions") {
                res = routes.post_completions_oai(hreq);
            } else if (op == "legacy_completions") {
                res = routes.post_completions(hreq);
            } else if (op == "embeddings") {
                res = routes.post_embeddings_oai(hreq);
            } else {
                emit({{"id", id}, {"event", "error"}, {"status", 404}, {"error", "unknown op: " + op}});
                return;
            }

            if (!res) {
                emit({{"id", id}, {"event", "error"}, {"status", 500}, {"error", "null response from handler"}});
                return;
            }

            if (res->is_stream()) {
                bool saw_first_token = false;
                std::string chunk;
                while (!stopping.load(std::memory_order_relaxed) && res->next(chunk)) {
                    if (!chunk.empty()) {
                        if (__builtin_expect(g_nvtx_enabled, 0) && is_infer_op && !saw_first_token &&
                            is_stream_token_chunk(chunk)) {
                            saw_first_token = true;
                            nvtx_phase.exit();
                            symon_nvtx_mark("symon_stdio.first_token");
                            symon_nvtx_push("symon_stdio.first_token");
                            emit({
                                {"id", id},
                                {"event", "chunk"},
                                {"status", res->status},
                                {"chunk", chunk},
                            });
                            symon_nvtx_pop();
                            nvtx_phase.enter("symon_stdio.decode");
                        } else {
                            emit({
                                {"id", id},
                                {"event", "chunk"},
                                {"status", res->status},
                                {"chunk", chunk},
                            });
                        }
                    }
                    chunk.clear();
                }
                res->on_complete();
                nvtx_phase.exit();
                emit({{"id", id}, {"event", "done"}, {"status", res->status}});
            } else {
                res->on_complete();
                nvtx_phase.exit();
                njson body_val = nullptr;
                try {
                    body_val = njson::parse(res->data);
                } catch (...) {
                    body_val = res->data;
                }
                emit({
                    {"id", id},
                    {"event", "result"},
                    {"status", res->status},
                    {"body", body_val},
                });
            }
        } catch (const std::exception & e) {
            emit({{"id", id}, {"event", "error"}, {"status", 500}, {"error", e.what()}});
        }
    };

    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) {
            continue;
        }
        njson req_j;
        try {
            req_j = njson::parse(line);
        } catch (const std::exception & e) {
            emit({{"event", "error"}, {"error", std::string("bad json: ") + e.what()}});
            continue;
        }
        const std::string op = req_j.value("op", "");
        if (op == "shutdown") {
            const std::string id = req_j.contains("id") && req_j["id"].is_string()
                ? req_j["id"].get<std::string>()
                : "";
            emit({{"id", id}, {"event", "shutdown"}, {"status", 200}});
            break;
        }
        active_jobs.fetch_add(1);
        std::thread(handle_request, std::move(req_j)).detach();
    }

    stopping.store(true);
    ctx_server.terminate();
    {
        std::unique_lock<std::mutex> lk(jobs_mtx);
        jobs_cv.wait_for(lk, std::chrono::seconds(5), [&]() { return active_jobs.load() == 0; });
    }
    if (loop_th.joinable()) {
        loop_th.join();
    }
    server_stream_session_manager_stop();
    llama_backend_free();
    common_log_flush(common_log_main());
    fclose(proto_out);
    return 0;
}
