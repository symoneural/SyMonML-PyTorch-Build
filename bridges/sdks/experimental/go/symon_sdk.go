package symongo

import (
	"bufio"
	"bytes"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

type TransportMode string

const (
	TransportStdio TransportMode = "stdio"
	TransportHttp  TransportMode = "http"
)

type Response struct {
	Status    int
	Body      []byte
	ElapsedMs float64
}

type asgiEvent struct {
	ID      string          `json:"id"`
	Event   string          `json:"event"`
	Status  json.RawMessage `json:"status"`
	Headers [][]string      `json:"headers"`
	DataB64 string          `json:"data_b64"`
}

type Client struct {
	mu          sync.Mutex
	mode        TransportMode
	apiBaseURL  string
	bearerToken string
	stackRoot   string
	httpClient  *http.Client

	cmd     *exec.Cmd
	stdin   io.WriteCloser
	pending sync.Map
	seq     atomic.Uint64
}

func DetectStackRoot() string {
	if r := strings.TrimSpace(os.Getenv("SYMON_STACK_ROOT")); r != "" {
		return r
	}
	wd, _ := os.Getwd()
	p := wd
	for i := 0; i < 6; i++ {
		if _, err := os.Stat(filepath.Join(p, "engine", "api", "stdio_server.py")); err == nil {
			return p
		}
		parent := filepath.Dir(p)
		if parent == p {
			break
		}
		p = parent
	}
	return "/home/google/SymonStack"
}

func DetectLocalTransport(root string) TransportMode {
	if v := strings.ToLower(strings.TrimSpace(os.Getenv("SYMON_LOCAL_TRANSPORT"))); v == "http" || v == "stdio" {
		return TransportMode(v)
	}
	b, err := os.ReadFile(filepath.Join(root, "engine", "api", "data", "local_transport.json"))
	if err == nil && strings.Contains(string(b), `"http"`) {
		return TransportHttp
	}
	return TransportStdio
}

func NewClient(mode TransportMode, apiBaseURL, bearerToken string) *Client {
	root := DetectStackRoot()
	if mode == "" {
		mode = DetectLocalTransport(root)
	}
	if apiBaseURL == "" {
		apiBaseURL = "http://127.0.0.1:8000"
	}
	return &Client{
		mode:        mode,
		apiBaseURL:  strings.TrimRight(apiBaseURL, "/"),
		bearerToken: bearerToken,
		stackRoot:   root,
		httpClient: &http.Client{
			Timeout: 30 * time.Second,
			Transport: &http.Transport{
				MaxIdleConns:        16,
				MaxIdleConnsPerHost: 16,
				IdleConnTimeout:     60 * time.Second,
			},
		},
	}
}

func (c *Client) Transport() TransportMode {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.mode
}

func (c *Client) SetTransport(mode TransportMode) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.mode = mode
}

func (c *Client) ensureStdio() error {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.cmd != nil && c.cmd.ProcessState == nil {
		return nil
	}
	py := filepath.Join(c.stackRoot, ".venv", "bin", "python")
	if _, err := os.Stat(py); err != nil {
		py = "python3"
	}
	script := filepath.Join(c.stackRoot, "engine", "api", "stdio_server.py")
	cmd := exec.Command(py, "-u", script)
	cmd.Dir = filepath.Join(c.stackRoot, "engine", "api")
	cmd.Env = append(os.Environ(), "PYTHONUNBUFFERED=1", "SYMON_LOCAL_TRANSPORT=stdio")
	stdin, err := cmd.StdinPipe()
	if err != nil {
		return err
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	var stderrBuf bytes.Buffer
	cmd.Stderr = &stderrBuf
	if err := cmd.Start(); err != nil {
		return err
	}

	readyCh := make(chan error, 1)
	go func() {
		sc := bufio.NewScanner(stdout)
		sc.Buffer(make([]byte, 64*1024), 16*1024*1024)
		sentReady := false
		for sc.Scan() {
			ln := strings.TrimSpace(sc.Text())
			if ln == "" {
				continue
			}
			var ev asgiEvent
			if err := json.Unmarshal([]byte(ln), &ev); err != nil {
				continue
			}
			if ev.Event == "ready" && !sentReady {
				sentReady = true
				readyCh <- nil
				continue
			}
			if chAny, ok := c.pending.Load(ev.ID); ok {
				ch := chAny.(chan asgiEvent)
				ch <- ev
			}
		}
		if !sentReady {
			readyCh <- fmt.Errorf("go stdio exited early (py=%s root=%s scan=%v stderr=%s)", py, c.stackRoot, sc.Err(), strings.TrimSpace(stderrBuf.String()))
		}
	}()

	select {
	case err := <-readyCh:
		if err != nil {
			_ = cmd.Process.Kill()
			return err
		}
	case <-time.After(15 * time.Second):
		_ = cmd.Process.Kill()
		return fmt.Errorf("go stdio startup timeout (py=%s root=%s stderr=%s)", py, c.stackRoot, strings.TrimSpace(stderrBuf.String()))
	}
	c.cmd = cmd
	c.stdin = stdin
	return nil
}

func (c *Client) Request(method, pathAndQuery string, body []byte) (Response, error) {
	t0 := time.Now()
	if c.Transport() == TransportHttp {
		var bodyReader io.Reader
		if body != nil {
			bodyReader = bytes.NewReader(body)
		}
		req, err := http.NewRequest(strings.ToUpper(method), c.apiBaseURL+pathAndQuery, bodyReader)
		if err != nil {
			return Response{}, err
		}
		req.Header.Set("Accept", "application/json")
		if body != nil {
			req.Header.Set("Content-Type", "application/json")
		}
		if c.bearerToken != "" {
			req.Header.Set("Authorization", "Bearer "+c.bearerToken)
		}
		resp, err := c.httpClient.Do(req)
		if err != nil {
			return Response{}, err
		}
		defer resp.Body.Close()
		b, err := io.ReadAll(resp.Body)
		return Response{Status: resp.StatusCode, Body: b, ElapsedMs: float64(time.Since(t0).Microseconds()) / 1000.0}, err
	}

	if err := c.ensureStdio(); err != nil {
		return Response{}, err
	}
	id := fmt.Sprintf("go_%d", c.seq.Add(1))
	ch := make(chan asgiEvent, 16)
	c.pending.Store(id, ch)
	defer c.pending.Delete(id)

	p, qs, _ := strings.Cut(pathAndQuery, "?")
	hdrs := [][]string{{"Accept", "application/json"}}
	if body != nil {
		hdrs = append(hdrs, []string{"Content-Type", "application/json"})
	}
	if c.bearerToken != "" {
		hdrs = append(hdrs, []string{"Authorization", "Bearer " + c.bearerToken})
	}
	envObj := map[string]any{
		"id":           id,
		"method":       strings.ToUpper(method),
		"path":         p,
		"raw_path":     p,
		"query_string": qs,
		"headers":      hdrs,
		"body_b64":     base64.StdEncoding.EncodeToString(body),
		"client":       []any{"127.0.0.1", 0},
	}
	lineBytes, _ := json.Marshal(envObj)
	c.mu.Lock()
	_, werr := c.stdin.Write(append(lineBytes, '\n'))
	c.mu.Unlock()
	if werr != nil {
		return Response{}, werr
	}

	status := 500
	var out bytes.Buffer
	timer := time.NewTimer(30 * time.Second)
	defer timer.Stop()
	for {
		select {
		case ev := <-ch:
			switch ev.Event {
			case "start":
				var code int
				if err := json.Unmarshal(ev.Status, &code); err == nil && code > 0 {
					status = code
				}
			case "chunk":
				if ev.DataB64 != "" {
					dec, err := base64.StdEncoding.DecodeString(ev.DataB64)
					if err != nil {
						return Response{}, err
					}
					out.Write(dec)
				}
			case "end":
				return Response{
					Status:    status,
					Body:      out.Bytes(),
					ElapsedMs: float64(time.Since(t0).Microseconds()) / 1000.0,
				}, nil
			}
		case <-timer.C:
			return Response{}, errors.New("go stdio request timeout")
		}
	}
}

func (c *Client) Close() {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.cmd != nil && c.cmd.Process != nil {
		_ = c.cmd.Process.Kill()
		_, _ = c.cmd.Process.Wait()
	}
	c.cmd = nil
	c.stdin = nil
}
