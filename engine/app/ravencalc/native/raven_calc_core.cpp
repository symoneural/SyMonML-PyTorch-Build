// SyMoNeuRaL RavenCalc Beta — Native C++ Zero-HTTP Stdio Quantitative Engine
// Compiled with: g++ -O3 -march=native -std=c++17 raven_calc_core.cpp -o raven-calc
// Zero HTTP, zero TCP sockets, zero third-party deps. Reads NDJSON requests on
// stdin and emits exact deterministic JSONL results on stdout.
//
// Supported ops:
//   - "kalshi_price": exact Kalshi taker fee (integer cent ceiling), implied-odds
//       spread math, break-even probability, EV cents/ROI, fractional Kelly sizing,
//       and EV gate verdict.
//   - "wilson_lb": exact 95% Wilson score lower bound.
//   - "pulse_qp": symon-pulse AV1 bitrate efficiency, VMAF/Mbps, and dynamic QP/ROI.
//   - "studio_vram": KV-cache + weights + mmproj VRAM headroom math for RTX 5070 Ti.
//   - "ping" / "shutdown"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>

namespace {

// Minimal strict flat-JSON number/string extractors (no external headers needed)
bool extract_double(const std::string & s, const std::string & key, double & out) {
    const std::string needle = "\"" + key + "\"";
    size_t pos = s.find(needle);
    if (pos == std::string::npos) return false;
    pos = s.find(':', pos + needle.size());
    if (pos == std::string::npos) return false;
    ++pos;
    while (pos < s.size() && (s[pos] == ' ' || s[pos] == '\t')) ++pos;
    if (pos >= s.size()) return false;
    char * endp = nullptr;
    out = std::strtod(s.c_str() + pos, &endp);
    return endp != (s.c_str() + pos);
}

bool extract_string(const std::string & s, const std::string & key, std::string & out) {
    const std::string needle = "\"" + key + "\"";
    size_t pos = s.find(needle);
    if (pos == std::string::npos) return false;
    pos = s.find(':', pos + needle.size());
    if (pos == std::string::npos) return false;
    pos = s.find('"', pos + 1);
    if (pos == std::string::npos) return false;
    size_t end = s.find('"', pos + 1);
    if (end == std::string::npos) return false;
    out = s.substr(pos + 1, end - pos - 1);
    return true;
}

// Exact Kalshi taker fee: ceil(0.07 * qty * p * (1 - p) * 100) cents
// Computed in integer arithmetic (ask_bps in hundredths of a cent) to avoid float drift.
long long kalshi_taker_fee_cents(double ask_cents, long long qty) {
    if (qty <= 0) return 0;
    double clamped = std::max(0.0, std::min(100.0, ask_cents));
    // Exact integer cents -> micro-units: ask_x100 in [0..10000]
    long long a = std::llround(clamped * 100.0);
    long long b = 10000 - a;
    // raw_cents = 0.07 * qty * (a/10000) * (b/10000) * 100 = (7 * qty * a * b) / 100000000
    __int128 num = static_cast<__int128>(7) * qty * a * b;
    const __int128 den = 100000000;
    if (num <= 0) return 0;
    return static_cast<long long>((num + den - 1) / den);
}

double r4(double v) { return std::round(v * 10000.0) / 10000.0; }
double r2(double v) { return std::round(v * 100.0) / 100.0; }

std::string handle_kalshi_price(const std::string & req, const std::string & id) {
    double win_prob = 0.55;
    double yes_ask = 50.0;
    double yes_bid = -1.0;
    double qty_d = 1.0;
    double bankroll_d = 50000.0;
    double kelly_frac = 0.25;
    double max_budget_pct = 0.25;
    double max_event_cap_d = 25000.0;
    double min_ev_cents = 1.0;

    extract_double(req, "win_prob", win_prob);
    extract_double(req, "ask_cents", yes_ask);
    extract_double(req, "bid_cents", yes_bid);
    extract_double(req, "qty", qty_d);
    extract_double(req, "bankroll_cents", bankroll_d);
    extract_double(req, "kelly_fraction", kelly_frac);
    extract_double(req, "max_budget_pct", max_budget_pct);
    extract_double(req, "max_event_cap_cents", max_event_cap_d);
    extract_double(req, "min_ev_cents", min_ev_cents);

    win_prob = std::max(0.0, std::min(1.0, win_prob));
    yes_ask = std::max(0.0, std::min(100.0, yes_ask));
    long long qty = std::max<long long>(1, std::llround(qty_d));
    long long bankroll = std::max<long long>(0, std::llround(bankroll_d));
    long long max_cap = std::max<long long>(0, std::llround(max_event_cap_d));

    long long fee_total = kalshi_taker_fee_cents(yes_ask, qty);
    double fee_per = static_cast<double>(fee_total) / static_cast<double>(qty);
    double unit_fee_1 = static_cast<double>(kalshi_taker_fee_cents(yes_ask, 1));
    double total_cost = yes_ask * static_cast<double>(qty) + static_cast<double>(fee_total);
    double expected_payout = 100.0 * static_cast<double>(qty) * win_prob;
    double ev_total = expected_payout - total_cost;
    double ev_per = ev_total / static_cast<double>(qty);
    double roi_pct = total_cost > 0.0 ? (100.0 * ev_total / total_cost) : 0.0;
    double break_even = std::max(0.0, std::min(1.0, (yes_ask + fee_per) / 100.0));

    double spread_cents = (yes_bid >= 0.0 && yes_ask >= yes_bid) ? (yes_ask - yes_bid) : 0.0;
    double mid_prob = (yes_bid >= 0.0) ? ((yes_bid + yes_ask) / 200.0) : (yes_ask / 100.0);
    double implied_ask_prob = yes_ask / 100.0;
    double edge_prob = win_prob - break_even;

    // Fractional Kelly sizing
    double unit_cost = yes_ask + unit_fee_1;
    double full_kelly = 0.0;
    double applied_kelly = 0.0;
    long long rec_qty = 0;
    long long rec_cost = 0;
    if (unit_cost > 0.0 && unit_cost < 100.0 && bankroll > 0) {
        double net_profit = 100.0 - unit_cost;
        double b = net_profit / unit_cost;
        if (b > 0.0) {
            full_kelly = (win_prob * b - (1.0 - win_prob)) / b;
        }
        if (full_kelly > 0.0) {
            applied_kelly = std::min(full_kelly * kelly_frac, max_budget_pct);
            double budget = std::min(
                static_cast<double>(bankroll) * applied_kelly,
                static_cast<double>(max_cap)
            );
            rec_qty = static_cast<long long>(std::floor(budget / unit_cost));
            if (rec_qty > 0) {
                long long rec_fee = kalshi_taker_fee_cents(yes_ask, rec_qty);
                rec_cost = std::llround(yes_ask * static_cast<double>(rec_qty)) + rec_fee;
                while (rec_qty > 0 && rec_cost > static_cast<long long>(budget)) {
                    --rec_qty;
                    rec_fee = kalshi_taker_fee_cents(yes_ask, rec_qty);
                    rec_cost = std::llround(yes_ask * static_cast<double>(rec_qty)) + rec_fee;
                }
            }
        }
    }

    bool ev_pass = (ev_per >= min_ev_cents) && (edge_prob > 0.0) && (rec_qty > 0);
    std::string verdict = ev_pass ? "PASS" : "REJECT";
    std::string reason = ev_pass
        ? "positive_fee_adjusted_ev"
        : (ev_per < min_ev_cents ? "ev_below_threshold" : "zero_kelly_allocation");

    std::ostringstream os;
    os << std::fixed << std::setprecision(4)
       << "{\"id\":\"" << id << "\",\"ok\":true,\"engine\":\"raven-calc-cpp-beta\",\"op\":\"kalshi_price\","
       << "\"implied_ask_prob\":" << r4(implied_ask_prob) << ","
       << "\"mid_prob\":" << r4(mid_prob) << ","
       << "\"spread_cents\":" << r2(spread_cents) << ","
       << "\"break_even_prob\":" << r4(break_even) << ","
       << "\"edge_prob\":" << r4(edge_prob) << ","
       << "\"fee_cents_total\":" << fee_total << ","
       << "\"fee_cents_per_contract\":" << r4(fee_per) << ","
       << "\"total_cost_cents\":" << r2(total_cost) << ","
       << "\"ev_cents_per_contract\":" << r2(ev_per) << ","
       << "\"ev_cents_total\":" << r2(ev_total) << ","
       << "\"expected_roi_pct\":" << r2(roi_pct) << ","
       << "\"full_kelly_pct\":" << r2(full_kelly * 100.0) << ","
       << "\"applied_kelly_pct\":" << r2(applied_kelly * 100.0) << ","
       << "\"recommended_qty\":" << rec_qty << ","
       << "\"recommended_cost_cents\":" << rec_cost << ","
       << "\"ev_filter_verdict\":\"" << verdict << "\","
       << "\"ev_filter_reason\":\"" << reason << "\"}";
    return os.str();
}

std::string handle_wilson_lb(const std::string & req, const std::string & id) {
    double wins_d = 0.0, total_d = 0.0, z = 1.959963984540054;
    extract_double(req, "wins", wins_d);
    extract_double(req, "total", total_d);
    extract_double(req, "z", z);
    double lb = 0.0;
    if (total_d > 0.0) {
        double p = std::max(0.0, std::min(1.0, wins_d / total_d));
        double z2 = z * z;
        double denom = 1.0 + z2 / total_d;
        double center = p + z2 / (2.0 * total_d);
        double margin = z * std::sqrt((p * (1.0 - p) + z2 / (4.0 * total_d)) / total_d);
        lb = std::max(0.0, (center - margin) / denom);
    }
    std::ostringstream os;
    os << std::fixed << std::setprecision(4)
       << "{\"id\":\"" << id << "\",\"ok\":true,\"engine\":\"raven-calc-cpp-beta\",\"op\":\"wilson_lb\","
       << "\"wilson_lower_bound\":" << r4(lb) << "}";
    return os.str();
}

std::string handle_pulse_qp(const std::string & req, const std::string & id) {
    double base_qp = 32.0, spatial = 12.0, motion = 4.0, vision_delta = 0.0;
    double vmaf = 0.0, bitrate_kbps = 0.0, ref_bitrate_kbps = 0.0;
    extract_double(req, "base_qp", base_qp);
    extract_double(req, "spatial", spatial);
    extract_double(req, "motion", motion);
    extract_double(req, "vision_delta", vision_delta);
    extract_double(req, "vmaf", vmaf);
    extract_double(req, "bitrate_kbps", bitrate_kbps);
    extract_double(req, "ref_bitrate_kbps", ref_bitrate_kbps);

    double delta = vision_delta;
    if (spatial > 18.0) delta += std::min(8.0, std::log1p(spatial - 18.0) * 2.4);
    else if (spatial < 6.0) delta -= std::min(6.0, (6.0 - spatial) * 0.9);
    if (motion > 12.0) delta += std::min(5.0, (motion - 12.0) * 0.25);
    int qp = std::max(18, std::min(50, static_cast<int>(std::llround(base_qp + delta))));
    int bg_delta = std::max(0, std::min(12, static_cast<int>(qp - std::llround(base_qp) + 4)));
    int roi_delta = std::max(-10, std::min(0, static_cast<int>(std::llround(vision_delta) - 4)));
    double vmaf_per_mbps = (bitrate_kbps > 0.0) ? (vmaf / (bitrate_kbps / 1000.0)) : 0.0;
    double bitrate_savings_pct = (ref_bitrate_kbps > 0.0)
        ? (100.0 * (1.0 - bitrate_kbps / ref_bitrate_kbps))
        : 0.0;

    std::ostringstream os;
    os << std::fixed << std::setprecision(4)
       << "{\"id\":\"" << id << "\",\"ok\":true,\"engine\":\"raven-calc-cpp-beta\",\"op\":\"pulse_qp\","
       << "\"qp\":" << qp << ",\"bg_delta\":" << bg_delta << ",\"roi_delta\":" << roi_delta << ","
       << "\"vmaf_per_mbps\":" << r2(vmaf_per_mbps) << ","
       << "\"bitrate_savings_pct\":" << r2(bitrate_savings_pct) << "}";
    return os.str();
}

std::string handle_studio_vram(const std::string & req, const std::string & id) {
    double weights_mib = 9100.0, mmproj_mib = 876.0, ctx_len = 2048.0;
    double n_layers = 32.0, n_kv_heads = 4.0, head_dim = 128.0;
    double kv_bytes_per_elem = 2.0, overhead_mib = 550.0, gpu_total_mib = 16303.0;
    extract_double(req, "weights_mib", weights_mib);
    extract_double(req, "mmproj_mib", mmproj_mib);
    extract_double(req, "ctx_len", ctx_len);
    extract_double(req, "n_layers", n_layers);
    extract_double(req, "n_kv_heads", n_kv_heads);
    extract_double(req, "head_dim", head_dim);
    extract_double(req, "kv_bytes_per_elem", kv_bytes_per_elem);
    extract_double(req, "overhead_mib", overhead_mib);
    extract_double(req, "gpu_total_mib", gpu_total_mib);

    // 2 (K+V) * layers * kv_heads * head_dim * ctx_len * bytes / 1024^2
    double kv_mib = (2.0 * n_layers * n_kv_heads * head_dim * ctx_len * kv_bytes_per_elem) / (1024.0 * 1024.0);
    double total_est = weights_mib + mmproj_mib + kv_mib + overhead_mib;
    double headroom = gpu_total_mib - total_est;
    bool fits = headroom >= 512.0;

    std::ostringstream os;
    os << std::fixed << std::setprecision(2)
       << "{\"id\":\"" << id << "\",\"ok\":true,\"engine\":\"raven-calc-cpp-beta\",\"op\":\"studio_vram\","
       << "\"kv_cache_mib\":" << r2(kv_mib) << ","
       << "\"estimated_vram_mib\":" << r2(total_est) << ","
       << "\"headroom_mib\":" << r2(headroom) << ","
       << "\"fits\":" << (fits ? "true" : "false") << "}";
    return os.str();
}

} // namespace

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) continue;
        std::string id = "0", op;
        extract_string(line, "id", id);
        extract_string(line, "op", op);

        if (op == "shutdown") {
            std::cout << "{\"id\":\"" << id << "\",\"ok\":true,\"op\":\"shutdown\"}\n" << std::flush;
            break;
        } else if (op == "ping") {
            std::cout << "{\"id\":\"" << id << "\",\"ok\":true,\"engine\":\"raven-calc-cpp-beta\",\"transport\":\"stdio\"}\n" << std::flush;
        } else if (op == "kalshi_price") {
            std::cout << handle_kalshi_price(line, id) << "\n" << std::flush;
        } else if (op == "wilson_lb") {
            std::cout << handle_wilson_lb(line, id) << "\n" << std::flush;
        } else if (op == "pulse_qp") {
            std::cout << handle_pulse_qp(line, id) << "\n" << std::flush;
        } else if (op == "studio_vram") {
            std::cout << handle_studio_vram(line, id) << "\n" << std::flush;
        } else {
            std::cout << "{\"id\":\"" << id << "\",\"ok\":false,\"error\":\"unknown op: " << op << "\"}\n" << std::flush;
        }
    }
    return 0;
}
