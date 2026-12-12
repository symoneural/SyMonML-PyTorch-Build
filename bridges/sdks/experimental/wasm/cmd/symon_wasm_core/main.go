// Compiled via: GOOS=wasip1 GOARCH=wasm go build -buildmode=c-shared -o build/symon_core.wasm ./cmd/symon_wasm_core
// Exposes zero-overhead shared-linear-memory WASM reactor functions (`symon_alloc`, `symon_dispatch`,
// `symon_last_out_ptr`, `symon_last_out_len`) AND still runs standalone WASI CLI batch via main().
package main

import (
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"strings"
	"unsafe"
)

type WasmCommand struct {
	Op      string            `json:"op"`
	Id      string            `json:"id,omitempty"`
	Method  string            `json:"method,omitempty"`
	Path    string            `json:"path,omitempty"`
	Query   string            `json:"query_string,omitempty"`
	Headers [][]string        `json:"headers,omitempty"`
	Payload json.RawMessage   `json:"payload,omitempty"`
	RawLine string            `json:"raw_line,omitempty"`
	Text    string            `json:"text,omitempty"`
	Params  map[string]string `json:"params,omitempty"`
}

var (
	inBuf  []byte
	outBuf []byte
)

func handleCommandJSON(raw []byte) []byte {
	var cmd WasmCommand
	if err := json.Unmarshal(raw, &cmd); err != nil {
		b, _ := json.Marshal(map[string]any{"ok": false, "error": fmt.Sprintf("bad json: %v", err)})
		return b
	}
	var resp any
	switch cmd.Op {
	case "encode_asgi":
		bodyB64 := ""
		if len(cmd.Payload) > 0 && string(cmd.Payload) != "null" {
			bodyB64 = base64.StdEncoding.EncodeToString(cmd.Payload)
		}
		m := strings.ToUpper(strings.TrimSpace(cmd.Method))
		if m == "" {
			m = "GET"
		}
		p := cmd.Path
		if p == "" {
			p = "/health"
		}
		resp = map[string]any{
			"ok": true,
			"envelope": map[string]any{
				"id":           cmd.Id,
				"method":       m,
				"path":         p,
				"raw_path":     p,
				"query_string": cmd.Query,
				"headers":      cmd.Headers,
				"body_b64":     bodyB64,
				"client":       []any{"127.0.0.1", 0},
			},
		}
	case "encode_mcp_rpc":
		resp = map[string]any{
			"ok": true,
			"rpc": map[string]any{
				"jsonrpc": "2.0",
				"id":      cmd.Id,
				"method":  cmd.Method,
				"params":  cmd.Params,
			},
		}
	case "parse_sse_delta":
		rawLine := strings.TrimSpace(cmd.RawLine)
		if !strings.HasPrefix(rawLine, "data:") {
			resp = map[string]any{"ok": true, "kind": "ignore"}
		} else {
			pl := strings.TrimSpace(strings.TrimPrefix(rawLine, "data:"))
			if pl == "[DONE]" {
				resp = map[string]any{"ok": true, "kind": "done"}
			} else {
				var chunk struct {
					Choices []struct {
						Delta struct {
							Content          string `json:"content"`
							ReasoningContent string `json:"reasoning_content"`
						} `json:"delta"`
					} `json:"choices"`
				}
				if err := json.Unmarshal([]byte(pl), &chunk); err != nil || len(chunk.Choices) == 0 {
					resp = map[string]any{"ok": true, "kind": "meta"}
				} else {
					resp = map[string]any{
						"ok":        true,
						"kind":      "delta",
						"content":   chunk.Choices[0].Delta.Content,
						"reasoning": chunk.Choices[0].Delta.ReasoningContent,
					}
				}
			}
		}
	case "sha256_bench":
		sum := sha256.Sum256([]byte(cmd.Text))
		resp = map[string]any{
			"ok":     true,
			"sha256": hex.EncodeToString(sum[:]),
			"bytes":  len(cmd.Text),
		}
	default:
		resp = map[string]any{"ok": false, "error": "unknown op: " + cmd.Op}
	}
	b, _ := json.Marshal(resp)
	return b
}

//go:wasmexport symon_alloc
func symonAlloc(size uint32) uint32 {
	if cap(inBuf) < int(size) {
		inBuf = make([]byte, int(size))
	} else {
		inBuf = inBuf[:int(size)]
	}
	return uint32(uintptr(unsafe.Pointer(&inBuf[0])))
}

//go:wasmexport symon_dispatch
func symonDispatch(inPtr uint32, inLen uint32) uint32 {
	if inLen == 0 || int(inLen) > len(inBuf) {
		outBuf = []byte(`{"ok":false,"error":"empty input"}`)
	} else {
		outBuf = handleCommandJSON(inBuf[:int(inLen)])
	}
	return uint32(len(outBuf))
}

//go:wasmexport symon_out_ptr
func symonOutPtr() uint32 {
	if len(outBuf) == 0 {
		return 0
	}
	return uint32(uintptr(unsafe.Pointer(&outBuf[0])))
}

func main() {
	all, _ := io.ReadAll(os.Stdin)
	for _, line := range strings.Split(string(all), "\n") {
		clean := strings.TrimSpace(line)
		if clean == "" {
			continue
		}
		_, _ = os.Stdout.Write(append(handleCommandJSON([]byte(clean)), '\n'))
	}
}
