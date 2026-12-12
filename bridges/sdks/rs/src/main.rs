use symon_rust_sdk::{detect_local_transport, SymonRustClient, TransportMode};

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut mode = detect_local_transport();
    let mut host = std::env::var("SYMON_API_ADDR").unwrap_or_else(|_| "127.0.0.1:8000".to_string());
    let mut endpoint = "/health".to_string();
    let mut bench_iters: usize = 0;

    let mut i = 1;
    while i < args.len() {
        match args[i].as_str() {
            "--transport" if i + 1 < args.len() => {
                mode = TransportMode::from_str_lossy(&args[i + 1]).expect("valid transport");
                i += 2;
            }
            "--host" if i + 1 < args.len() => {
                host = args[i + 1].clone();
                i += 2;
            }
            "--path" if i + 1 < args.len() => {
                endpoint = args[i + 1].clone();
                i += 2;
            }
            "--bench" if i + 1 < args.len() => {
                bench_iters = args[i + 1].parse().unwrap_or(20);
                i += 2;
            }
            _ => i += 1,
        }
    }

    let token = std::env::var("SYMON_ADMIN_TOKEN").ok();
    let mut client = SymonRustClient::new(mode, &host, token);
    if bench_iters > 0 {
        // Warmup request (spawns stdio bridge once if mode == Stdio)
        let _ = client.request_raw("GET", &endpoint, None).expect("warmup failed");
        let mut samples = Vec::with_capacity(bench_iters);
        let mut last_status = 0u16;
        for _ in 0..bench_iters {
            let r = client.request_raw("GET", &endpoint, None).expect("bench call failed");
            last_status = r.status;
            samples.push(r.elapsed_ms);
        }
        samples.sort_by(|a, b| a.partial_cmp(b).unwrap());
        let mean: f64 = samples.iter().sum::<f64>() / (samples.len() as f64);
        let p50 = samples[samples.len() / 2];
        let p95 = samples[((samples.len() * 95) / 100).min(samples.len() - 1)];
        println!(
            "{{\"runtime\":\"rust\",\"transport\":{},\"path\":{},\"status\":{},\"iters\":{},\"mean_ms\":{:.3},\"p50_ms\":{:.3},\"p95_ms\":{:.3}}}",
            symon_rust_sdk::json_escape(client.transport().as_str()),
            symon_rust_sdk::json_escape(&endpoint),
            last_status,
            bench_iters,
            mean,
            p50,
            p95
        );
    } else {
        let r = client.request_raw("GET", &endpoint, None).expect("request failed");
        println!(
            "{{\"runtime\":\"rust\",\"transport\":{},\"status\":{},\"elapsed_ms\":{:.3},\"body\":{}}}",
            symon_rust_sdk::json_escape(client.transport().as_str()),
            r.status,
            r.elapsed_ms,
            String::from_utf8_lossy(&r.body)
        );
    }
}
