//! SyMoNeuRaL First-Party Rust SDK (`stdio` default + `http` router/benchmark switch).
//! Zero external crate dependencies: builds offline with standard `rustc` / `cargo`.

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};

static REQ_SEQ: AtomicU64 = AtomicU64::new(1);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TransportMode {
    Stdio,
    Http,
}

impl TransportMode {
    pub fn as_str(&self) -> &'static str {
        match self {
            TransportMode::Stdio => "stdio",
            TransportMode::Http => "http",
        }
    }

    pub fn from_str_lossy(raw: &str) -> Result<Self, String> {
        match raw.trim().to_ascii_lowercase().as_str() {
            "stdio" => Ok(TransportMode::Stdio),
            "http" => Ok(TransportMode::Http),
            other => Err(format!("Unsupported transport mode '{other}' (expected stdio|http)")),
        }
    }
}

pub fn stack_root() -> PathBuf {
    if let Ok(env_root) = std::env::var("SYMON_STACK_ROOT") {
        return PathBuf::from(env_root);
    }
    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    manifest_dir
        .parent()
        .and_then(|p| p.parent())
        .and_then(|p| p.parent())
        .unwrap_or_else(|| Path::new("/home/google/SymonStack"))
        .to_path_buf()
}

pub fn detect_local_transport() -> TransportMode {
    if let Ok(v) = std::env::var("SYMON_LOCAL_TRANSPORT") {
        if let Ok(m) = TransportMode::from_str_lossy(&v) {
            return m;
        }
    }
    let state_file = stack_root().join("engine/api/data/local_transport.json");
    if let Ok(txt) = std::fs::read_to_string(state_file) {
        if txt.contains("\"http\"") {
            return TransportMode::Http;
        }
    }
    TransportMode::Stdio
}

pub fn json_escape(input: &str) -> String {
    let mut out = String::with_capacity(input.len() + 2);
    out.push('"');
    for ch in input.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

pub fn base64_encode(bytes: &[u8]) -> String {
    const TBL: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(((bytes.len() + 2) / 3) * 4);
    for chunk in bytes.chunks(3) {
        let b0 = chunk[0] as u32;
        let b1 = *chunk.get(1).unwrap_or(&0) as u32;
        let b2 = *chunk.get(2).unwrap_or(&0) as u32;
        let n = (b0 << 16) | (b1 << 8) | b2;
        out.push(TBL[((n >> 18) & 63) as usize] as char);
        out.push(TBL[((n >> 12) & 63) as usize] as char);
        out.push(if chunk.len() > 1 { TBL[((n >> 6) & 63) as usize] as char } else { '=' });
        out.push(if chunk.len() > 2 { TBL[(n & 63) as usize] as char } else { '=' });
    }
    out
}

pub fn base64_decode(s: &str) -> Result<Vec<u8>, String> {
    fn val(b: u8) -> Result<u32, String> {
        match b {
            b'A'..=b'Z' => Ok((b - b'A') as u32),
            b'a'..=b'z' => Ok((b - b'a' + 26) as u32),
            b'0'..=b'9' => Ok((b - b'0' + 52) as u32),
            b'+' => Ok(62),
            b'/' => Ok(63),
            _ => Err(format!("invalid base64 byte {b}")),
        }
    }
    let clean: Vec<u8> = s.bytes().filter(|b| !b.is_ascii_whitespace()).collect();
    if clean.len() % 4 != 0 {
        return Err("invalid base64 length".to_string());
    }
    let mut out = Vec::with_capacity((clean.len() / 4) * 3);
    for chunk in clean.chunks_exact(4) {
        let a = val(chunk[0])?;
        let b = val(chunk[1])?;
        let c = if chunk[2] == b'=' { 0 } else { val(chunk[2])? };
        let d = if chunk[3] == b'=' { 0 } else { val(chunk[3])? };
        let n = (a << 18) | (b << 12) | (c << 6) | d;
        out.push(((n >> 16) & 0xff) as u8);
        if chunk[2] != b'=' {
            out.push(((n >> 8) & 0xff) as u8);
        }
        if chunk[3] != b'=' {
            out.push((n & 0xff) as u8);
        }
    }
    Ok(out)
}

/// Minimal strict JSON string field extractor for NDJSON events & HTTP bodies.
pub fn extract_json_str(line: &str, key: &str) -> Option<String> {
    let needle = format!("\"{key}\":");
    let start = line.find(&needle)? + needle.len();
    let rest = line[start..].trim_start();
    if !rest.starts_with('"') {
        return None;
    }
    let mut out = String::new();
    let mut chars = rest[1..].chars();
    while let Some(c) = chars.next() {
        match c {
            '"' => return Some(out),
            '\\' => match chars.next()? {
                'n' => out.push('\n'),
                'r' => out.push('\r'),
                't' => out.push('\t'),
                '"' => out.push('"'),
                '\\' => out.push('\\'),
                other => out.push(other),
            },
            other => out.push(other),
        }
    }
    None
}

pub fn extract_json_u16(line: &str, key: &str) -> Option<u16> {
    let needle = format!("\"{key}\":");
    let start = line.find(&needle)? + needle.len();
    let rest = line[start..].trim_start();
    let end = rest
        .find(|c: char| !c.is_ascii_digit())
        .unwrap_or(rest.len());
    rest[..end].parse::<u16>().ok()
}

pub struct RawHttpResponse {
    pub status: u16,
    pub body: Vec<u8>,
    pub elapsed_ms: f64,
}

pub fn resolve_python(root: &Path) -> PathBuf {
    if let Ok(env_py) = std::env::var("SYMON_PYTHON") {
        let trimmed = env_py.trim();
        if !trimmed.is_empty() {
            let candidate = PathBuf::from(trimmed);
            if candidate.is_file() {
                return candidate;
            }
        }
    }
    for ancestor in root.ancestors() {
        let candidate = ancestor.join(".venv/bin/python");
        if candidate.is_file() {
            return candidate;
        }
    }
    let fallback = PathBuf::from("/home/google/SymonStack/.venv/bin/python");
    if fallback.is_file() {
        return fallback;
    }
    PathBuf::from("python3")
}

struct StdioAsgiProc {
    child: Child,
    stdin: ChildStdin,
    reader: BufReader<ChildStdout>,
}

impl StdioAsgiProc {
    fn spawn(root: &Path) -> Result<Self, String> {
        let py = resolve_python(root);
        let script = root.join("engine/api/stdio_server.py");
        let mut child = Command::new(py)
            .arg("-u")
            .arg(script)
            .current_dir(root.join("engine/api"))
            .env("PYTHONUNBUFFERED", "1")
            .env("SYMON_LOCAL_TRANSPORT", "stdio")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| format!("failed to spawn engine/api stdio_server.py: {e}"))?;

        let stdin = child.stdin.take().ok_or("missing child stdin")?;
        let stdout = child.stdout.take().ok_or("missing child stdout")?;
        let mut reader = BufReader::new(stdout);
        let mut line = String::new();
        loop {
            line.clear();
            let n = reader.read_line(&mut line).map_err(|e| format!("read ready error: {e}"))?;
            if n == 0 {
                return Err("engine/api stdio exited before ready".to_string());
            }
            if line.contains("\"ready\"") {
                break;
            }
        }
        Ok(Self { child, stdin, reader })
    }

    fn request(
        &mut self,
        method: &str,
        path_and_query: &str,
        headers: &[(&str, &str)],
        body: Option<&[u8]>,
    ) -> Result<RawHttpResponse, String> {
        let t0 = Instant::now();
        let req_id = format!("rs_{}", REQ_SEQ.fetch_add(1, Ordering::Relaxed));
        let (path, qs) = match path_and_query.split_once('?') {
            Some((p, q)) => (p, q),
            None => (path_and_query, ""),
        };
        let hdrs_json = headers
            .iter()
            .map(|(k, v)| format!("[{},{}]", json_escape(k), json_escape(v)))
            .collect::<Vec<_>>()
            .join(",");
        let b64 = body.map(base64_encode).unwrap_or_default();
        let envelope = format!(
            "{{\"id\":{},\"method\":{},\"path\":{},\"raw_path\":{},\"query_string\":{},\"headers\":[{}],\"body_b64\":{},\"client\":[\"127.0.0.1\",0]}}\n",
            json_escape(&req_id),
            json_escape(method),
            json_escape(path),
            json_escape(path),
            json_escape(qs),
            hdrs_json,
            json_escape(&b64),
        );
        self.stdin
            .write_all(envelope.as_bytes())
            .and_then(|_| self.stdin.flush())
            .map_err(|e| format!("stdio write failed: {e}"))?;

        let mut status: u16 = 500;
        let mut out = Vec::new();
        let mut line = String::new();
        loop {
            line.clear();
            let n = self.reader.read_line(&mut line).map_err(|e| format!("stdio read failed: {e}"))?;
            if n == 0 {
                return Err("stdio pipe closed unexpectedly".to_string());
            }
            if extract_json_str(&line, "id").as_deref() != Some(req_id.as_str()) {
                continue;
            }
            match extract_json_str(&line, "event").as_deref() {
                Some("start") => status = extract_json_u16(&line, "status").unwrap_or(500),
                Some("chunk") => {
                    if let Some(b64_chunk) = extract_json_str(&line, "data_b64") {
                        out.extend_from_slice(&base64_decode(&b64_chunk)?);
                    }
                }
                Some("end") => break,
                _ => {}
            }
        }
        Ok(RawHttpResponse {
            status,
            body: out,
            elapsed_ms: t0.elapsed().as_secs_f64() * 1000.0,
        })
    }
}

impl Drop for StdioAsgiProc {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

pub struct SymonRustClient {
    mode: TransportMode,
    api_host_port: String,
    bearer_token: Option<String>,
    root: PathBuf,
    stdio_proc: Option<StdioAsgiProc>,
}

impl SymonRustClient {
    pub fn new(mode: TransportMode, api_host_port: &str, bearer_token: Option<String>) -> Self {
        Self {
            mode,
            api_host_port: api_host_port.to_string(),
            bearer_token,
            root: stack_root(),
            stdio_proc: None,
        }
    }

    pub fn transport(&self) -> TransportMode {
        self.mode
    }

    pub fn set_transport(&mut self, next: TransportMode) {
        self.mode = next;
    }

    pub fn request_raw(
        &mut self,
        method: &str,
        path_and_query: &str,
        body: Option<&[u8]>,
    ) -> Result<RawHttpResponse, String> {
        let mut hdrs: Vec<(&str, &str)> = vec![("Accept", "application/json")];
        if body.is_some() {
            hdrs.push(("Content-Type", "application/json"));
        }
        let auth_val = self.bearer_token.as_ref().map(|t| format!("Bearer {t}"));
        if let Some(ref a) = auth_val {
            hdrs.push(("Authorization", a.as_str()));
        }

        match self.mode {
            TransportMode::Stdio => {
                if self.stdio_proc.is_none() {
                    self.stdio_proc = Some(StdioAsgiProc::spawn(&self.root)?);
                }
                self.stdio_proc
                    .as_mut()
                    .unwrap()
                    .request(method, path_and_query, &hdrs, body)
            }
            TransportMode::Http => http_request_tcp(&self.api_host_port, method, path_and_query, &hdrs, body),
        }
    }

    pub fn mcp_tools_stdio(&mut self) -> Result<String, String> {
        let py = resolve_python(&self.root);
        let script = self.root.join("bridges/mcp-outputs/symon-mcp/stdio_server.py");
        let mut child = Command::new(py)
            .arg("-u")
            .arg(script)
            .env("PYTHONUNBUFFERED", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| format!("spawn mcp stdio failed: {e}"))?;

        let mut sin = child.stdin.take().ok_or("no stdin")?;
        let mut sout = BufReader::new(child.stdout.take().ok_or("no stdout")?);
        writeln!(sin, "{{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\",\"params\":{{}}}}").map_err(|e| e.to_string())?;
        let mut l1 = String::new();
        sout.read_line(&mut l1).map_err(|e| e.to_string())?;
        writeln!(sin, "{{\"jsonrpc\":\"2.0\",\"method\":\"notifications/initialized\",\"params\":{{}}}}").map_err(|e| e.to_string())?;
        writeln!(sin, "{{\"jsonrpc\":\"2.0\",\"id\":2,\"method\":\"tools/list\",\"params\":{{}}}}").map_err(|e| e.to_string())?;
        let mut l2 = String::new();
        sout.read_line(&mut l2).map_err(|e| e.to_string())?;
        let _ = child.kill();
        let _ = child.wait();
        Ok(l2)
    }
}

fn http_request_tcp(
    host_port: &str,
    method: &str,
    path: &str,
    headers: &[(&str, &str)],
    body: Option<&[u8]>,
) -> Result<RawHttpResponse, String> {
    let t0 = Instant::now();
    let clean_host = host_port
        .trim_start_matches("http://")
        .trim_end_matches('/')
        .to_string();
    let mut stream = TcpStream::connect(&clean_host).map_err(|e| format!("TCP connect {clean_host}: {e}"))?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(30)));

    let mut req = format!("{method} {path} HTTP/1.1\r\nHost: {clean_host}\r\nConnection: close\r\n");
    for (k, v) in headers {
        req.push_str(&format!("{k}: {v}\r\n"));
    }
    if let Some(b) = body {
        req.push_str(&format!("Content-Length: {}\r\n", b.len()));
    }
    req.push_str("\r\n");
    stream.write_all(req.as_bytes()).map_err(|e| e.to_string())?;
    if let Some(b) = body {
        stream.write_all(b).map_err(|e| e.to_string())?;
    }
    stream.flush().map_err(|e| e.to_string())?;

    let mut raw = Vec::new();
    stream.read_to_end(&mut raw).map_err(|e| e.to_string())?;
    let split_pos = raw
        .windows(4)
        .position(|w| w == b"\r\n\r\n")
        .ok_or("malformed HTTP response")?;
    let hdr_txt = String::from_utf8_lossy(&raw[..split_pos]);
    let mut lines = hdr_txt.lines();
    let status_line = lines.next().unwrap_or("HTTP/1.1 500");
    let status = status_line
        .split_whitespace()
        .nth(1)
        .and_then(|s| s.parse::<u16>().ok())
        .unwrap_or(500);

    let mut hdr_map: HashMap<String, String> = HashMap::new();
    for ln in lines {
        if let Some((k, v)) = ln.split_once(':') {
            hdr_map.insert(k.trim().to_ascii_lowercase(), v.trim().to_string());
        }
    }
    let body_raw = &raw[split_pos + 4..];
    let body = if hdr_map
        .get("transfer-encoding")
        .map(|s| s.to_ascii_lowercase().contains("chunked"))
        .unwrap_or(false)
    {
        decode_chunked(body_raw)
    } else {
        body_raw.to_vec()
    };

    Ok(RawHttpResponse {
        status,
        body,
        elapsed_ms: t0.elapsed().as_secs_f64() * 1000.0,
    })
}

fn decode_chunked(data: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    let mut pos = 0;
    while pos < data.len() {
        let Some(crlf) = data[pos..].windows(2).position(|w| w == b"\r\n") else {
            break;
        };
        let sz_str = String::from_utf8_lossy(&data[pos..pos + crlf]);
        let sz_hex = sz_str.split(';').next().unwrap_or("").trim();
        let Ok(sz) = usize::from_str_radix(sz_hex, 16) else {
            break;
        };
        pos += crlf + 2;
        if sz == 0 || pos + sz > data.len() {
            break;
        }
        out.extend_from_slice(&data[pos..pos + sz]);
        pos += sz + 2;
    }
    out
}
