package symongo

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestStdioProfileAndHttpSwitch(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"ok":true,"via":"go_http"}`))
	}))
	defer srv.Close()

	c := NewClient(TransportStdio, srv.URL, "")
	defer c.Close()

	res, err := c.Request("GET", "/api/context/profile", nil)
	if err != nil {
		t.Fatalf("stdio request failed: %v", err)
	}
	if res.Status != 200 || !strings.Contains(string(res.Body), "SyMoNeuRaL") {
		t.Fatalf("unexpected stdio body: status=%d body=%s", res.Status, string(res.Body))
	}

	c.SetTransport(TransportHttp)
	hres, err := c.Request("GET", "/health", nil)
	if err != nil {
		t.Fatalf("http switch request failed: %v", err)
	}
	var doc map[string]any
	if err := json.Unmarshal(hres.Body, &doc); err != nil || doc["via"] != "go_http" {
		t.Fatalf("unexpected http response: %s", string(hres.Body))
	}
}
