use symon_rust_sdk::{base64_decode, base64_encode, extract_json_str, extract_json_u16, SymonRustClient, TransportMode};

#[test]
fn test_base64_roundtrip() {
    let sample = b"SyMoNeuRaL stdio JSON-RPC payload \x00\xff";
    let enc = base64_encode(sample);
    let dec = base64_decode(&enc).unwrap();
    assert_eq!(dec, sample);
}

#[test]
fn test_ndjson_field_extraction_and_transport_switch() {
    let line = r#"{"id":"rs_1","event":"start","status":200,"headers":[["content-type","application/json"]]}"#;
    assert_eq!(extract_json_str(line, "id").as_deref(), Some("rs_1"));
    assert_eq!(extract_json_str(line, "event").as_deref(), Some("start"));
    assert_eq!(extract_json_u16(line, "status"), Some(200));

    let mut client = SymonRustClient::new(TransportMode::Stdio, "127.0.0.1:8000", None);
    assert_eq!(client.transport(), TransportMode::Stdio);
    client.set_transport(TransportMode::Http);
    assert_eq!(client.transport(), TransportMode::Http);
    client.set_transport(TransportMode::Stdio);

    let r = client.request_raw("GET", "/api/context/profile", None).unwrap();
    assert_eq!(r.status, 200);
    let body = String::from_utf8_lossy(&r.body);
    assert!(body.contains("SyMoNeuRaL"));

    let mcp_tools = client.mcp_tools_stdio().unwrap();
    assert!(mcp_tools.contains("generate_sigil"));
}
