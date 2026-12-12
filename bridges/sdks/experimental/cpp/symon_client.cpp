// bridges/sdks/cpp/symon_client.cpp — Native C++20 SyMoNeuRaL SDK (POSIX pipe stdio vs POSIX TCP http).
// Build: g++ -O3 -std=c++20 -pthread symon_client.cpp -o build/symon-cpp-client
#include <arpa/inet.h>
#include <netdb.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <numeric>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

std::string json_escape(const std::string& s) {
    std::string out = "\"";
    for (unsigned char c : s) {
        if (c == '"') out += "\\\"";
        else if (c == '\\') out += "\\\\";
        else if (c == '\n') out += "\\n";
        else if (c == '\r') out += "\\r";
        else if (c == '\t') out += "\\t";
        else out.push_back(static_cast<char>(c));
    }
    out.push_back('"');
    return out;
}

std::vector<unsigned char> base64_decode(const std::string& in) {
    static const int T[256] = {
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,62,-1,-1,-1,63,52,53,54,55,56,57,58,59,60,61,-1,-1,-1,-1,-1,-1,
        -1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,-1,-1,-1,-1,-1,
        -1,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46,47,48,49,50,51,-1,-1,-1,-1,-1
    };
    std::vector<unsigned char> out;
    int val = 0, valb = -8;
    for (unsigned char c : in) {
        if (c > 127 || T[c] == -1) continue;
        val = (val << 6) + T[c];
        valb += 6;
        if (valb >= 0) {
            out.push_back(static_cast<unsigned char>((val >> valb) & 0xFF));
            valb -= 8;
        }
    }
    return out;
}

std::string extract_str(const std::string& json, const std::string& key) {
    std::string needle = "\"" + key + "\":";
    auto pos = json.find(needle);
    if (pos == std::string::npos) return "";
    pos += needle.size();
    while (pos < json.size() && (json[pos] == ' ' || json[pos] == '\t')) ++pos;
    if (pos >= json.size() || json[pos] != '"') return "";
    ++pos;
    std::string res;
    for (size_t i = pos; i < json.size(); ++i) {
        if (json[i] == '"' && (i == pos || json[i - 1] != '\\')) break;
        res.push_back(json[i]);
    }
    return res;
}

int extract_status(const std::string& json) {
    auto pos = json.find("\"status\":");
    if (pos == std::string::npos) return 500;
    pos += 9;
    while (pos < json.size() && json[pos] == ' ') ++pos;
    return std::atoi(json.c_str() + pos);
}

class StdioEnginePipe {
public:
    StdioEnginePipe(const std::string& stack_root) {
        int in_pipe[2], out_pipe[2];
        if (pipe(in_pipe) != 0 || pipe(out_pipe) != 0) throw std::runtime_error("pipe() failed");
        pid_ = fork();
        if (pid_ < 0) throw std::runtime_error("fork() failed");
        if (pid_ == 0) {
            dup2(in_pipe[0], STDIN_FILENO);
            dup2(out_pipe[1], STDOUT_FILENO);
            close(in_pipe[0]); close(in_pipe[1]);
            close(out_pipe[0]); close(out_pipe[1]);
            std::string py = stack_root + "/.venv/bin/python";
            std::string script = stack_root + "/engine/api/stdio_server.py";
            std::string api_dir = stack_root + "/engine/api";
            chdir(api_dir.c_str());
            setenv("PYTHONUNBUFFERED", "1", 1);
            setenv("SYMON_LOCAL_TRANSPORT", "stdio", 1);
            execl(py.c_str(), py.c_str(), "-u", script.c_str(), nullptr);
            _exit(127);
        }
        close(in_pipe[0]);
        close(out_pipe[1]);
        wfd_ = in_pipe[1];
        rf_ = fdopen(out_pipe[0], "r");
        char buf[65536];
        while (fgets(buf, sizeof(buf), rf_)) {
            if (std::string(buf).find("\"ready\"") != std::string::npos) break;
        }
    }

    ~StdioEnginePipe() {
        if (rf_) fclose(rf_);
        if (wfd_ >= 0) close(wfd_);
        if (pid_ > 0) {
            kill(pid_, SIGTERM);
            waitpid(pid_, nullptr, 0);
        }
    }

    std::pair<int, std::string> get_json(const std::string& path, const std::string& req_id) {
        std::string env = "{\"id\":" + json_escape(req_id) +
                          ",\"method\":\"GET\",\"path\":" + json_escape(path) +
                          ",\"raw_path\":" + json_escape(path) +
                          ",\"query_string\":\"\",\"headers\":[[\"Accept\",\"application/json\"]],\"body_b64\":\"\",\"client\":[\"127.0.0.1\",0]}\n";
        ssize_t n = write(wfd_, env.data(), env.size());
        (void)n;
        int status = 500;
        std::string body;
        std::vector<char> linebuf(4 * 1024 * 1024);
        while (fgets(linebuf.data(), static_cast<int>(linebuf.size()), rf_)) {
            std::string line(linebuf.data());
            if (extract_str(line, "id") != req_id) continue;
            std::string ev = extract_str(line, "event");
            if (ev == "start") status = extract_status(line);
            else if (ev == "chunk") {
                auto raw = base64_decode(extract_str(line, "data_b64"));
                body.append(reinterpret_cast<const char*>(raw.data()), raw.size());
            } else if (ev == "end") {
                break;
            }
        }
        return {status, body};
    }

private:
    pid_t pid_{-1};
    int wfd_{-1};
    FILE* rf_{nullptr};
};

std::pair<int, std::string> http_get_tcp(const std::string& host, int port, const std::string& path) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) throw std::runtime_error("socket failed");
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(static_cast<uint16_t>(port));
    inet_pton(AF_INET, host.c_str(), &addr.sin_addr);
    if (connect(fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) != 0) {
        close(fd);
        throw std::runtime_error("TCP connect failed");
    }
    std::ostringstream req;
    req << "GET " << path << " HTTP/1.1\r\nHost: " << host << ":" << port << "\r\nConnection: close\r\n\r\n";
    std::string rstr = req.str();
    ssize_t w = write(fd, rstr.data(), rstr.size());
    (void)w;
    std::string resp;
    char buf[8192];
    ssize_t r;
    while ((r = read(fd, buf, sizeof(buf))) > 0) resp.append(buf, static_cast<size_t>(r));
    close(fd);
    auto sep = resp.find("\r\n\r\n");
    if (sep == std::string::npos) return {500, ""};
    int status = 500;
    auto sp = resp.find(' ');
    if (sp != std::string::npos) status = std::atoi(resp.c_str() + sp + 1);
    return {status, resp.substr(sep + 4)};
}

}  // namespace

int main(int argc, char** argv) {
    std::string transport = "stdio";
    std::string host = "127.0.0.1";
    int port = 8000;
    std::string path = "/health";
    int bench = 0;

    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "--transport" && i + 1 < argc) transport = argv[++i];
        else if (a == "--port" && i + 1 < argc) port = std::atoi(argv[++i]);
        else if (a == "--path" && i + 1 < argc) path = argv[++i];
        else if (a == "--bench" && i + 1 < argc) bench = std::atoi(argv[++i]);
    }

    const char* env_root = std::getenv("SYMON_STACK_ROOT");
    std::string root = env_root ? env_root : "/home/google/SymonStack";

    if (transport == "stdio") {
        StdioEnginePipe pipe(root);
        if (bench > 0) {
            pipe.get_json(path, "cpp_warm");
            std::vector<double> samples;
            int status = 0;
            for (int i = 0; i < bench; ++i) {
                auto t0 = std::chrono::steady_clock::now();
                auto [st, _body] = pipe.get_json(path, "cpp_" + std::to_string(i));
                double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
                status = st;
                samples.push_back(ms);
            }
            std::sort(samples.begin(), samples.end());
            double mean = std::accumulate(samples.begin(), samples.end(), 0.0) / samples.size();
            double p50 = samples[samples.size() / 2];
            double p95 = samples[std::min(samples.size() - 1, (samples.size() * 95) / 100)];
            std::printf("{\"runtime\":\"cpp\",\"transport\":\"stdio\",\"path\":\"%s\",\"status\":%d,\"iters\":%d,\"mean_ms\":%.3f,\"p50_ms\":%.3f,\"p95_ms\":%.3f}\n",
                        path.c_str(), status, bench, mean, p50, p95);
        } else {
            auto t0 = std::chrono::steady_clock::now();
            auto [st, body] = pipe.get_json(path, "cpp_one");
            double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
            std::printf("{\"runtime\":\"cpp\",\"transport\":\"stdio\",\"status\":%d,\"elapsed_ms\":%.3f,\"body\":%s}\n",
                        st, ms, body.c_str());
        }
        return 0;
    }

    if (bench > 0) {
        http_get_tcp(host, port, path);
        std::vector<double> samples;
        int status = 0;
        for (int i = 0; i < bench; ++i) {
            auto t0 = std::chrono::steady_clock::now();
            auto [st, _body] = http_get_tcp(host, port, path);
            double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
            status = st;
            samples.push_back(ms);
        }
        std::sort(samples.begin(), samples.end());
        double mean = std::accumulate(samples.begin(), samples.end(), 0.0) / samples.size();
        double p50 = samples[samples.size() / 2];
        double p95 = samples[std::min(samples.size() - 1, (samples.size() * 95) / 100)];
        std::printf("{\"runtime\":\"cpp\",\"transport\":\"http\",\"path\":\"%s\",\"status\":%d,\"iters\":%d,\"mean_ms\":%.3f,\"p50_ms\":%.3f,\"p95_ms\":%.3f}\n",
                    path.c_str(), status, bench, mean, p50, p95);
    } else {
        auto t0 = std::chrono::steady_clock::now();
        auto [st, body] = http_get_tcp(host, port, path);
        double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
        std::printf("{\"runtime\":\"cpp\",\"transport\":\"http\",\"status\":%d,\"elapsed_ms\":%.3f,\"body\":%s}\n",
                    st, ms, body.c_str());
    }
    return 0;
}
