package main

import (
	"flag"
	"fmt"
	"os"
	"sort"

	symongo "symoneural.com/symon-go-sdk"
)

func main() {
	transport := flag.String("transport", "stdio", "stdio | http")
	host := flag.String("host", "http://127.0.0.1:8000", "API base URL for http transport")
	reqPath := flag.String("path", "/health", "Request path")
	bench := flag.Int("bench", 0, "Benchmark iterations")
	flag.Parse()

	mode := symongo.TransportMode(*transport)
	c := symongo.NewClient(mode, *host, os.Getenv("SYMON_ADMIN_TOKEN"))
	defer c.Close()

	if *bench > 0 {
		if _, err := c.Request("GET", *reqPath, nil); err != nil {
			fmt.Fprintf(os.Stderr, "warmup failed: %v\n", err)
			os.Exit(1)
		}
		samples := make([]float64, 0, *bench)
		status := 0
		var sum float64
		for i := 0; i < *bench; i++ {
			r, err := c.Request("GET", *reqPath, nil)
			if err != nil {
				fmt.Fprintf(os.Stderr, "bench err: %v\n", err)
				os.Exit(1)
			}
			status = r.Status
			samples = append(samples, r.ElapsedMs)
			sum += r.ElapsedMs
		}
		sort.Float64s(samples)
		p50 := samples[len(samples)/2]
		p95idx := (len(samples) * 95) / 100
		if p95idx >= len(samples) {
			p95idx = len(samples) - 1
		}
		fmt.Printf(`{"runtime":"go","transport":%q,"path":%q,"status":%d,"iters":%d,"mean_ms":%.3f,"p50_ms":%.3f,"p95_ms":%.3f}`+"\n",
			string(c.Transport()), *reqPath, status, *bench, sum/float64(len(samples)), p50, samples[p95idx])
		return
	}

	r, err := c.Request("GET", *reqPath, nil)
	if err != nil {
		fmt.Fprintf(os.Stderr, "request failed: %v\n", err)
		os.Exit(1)
	}
	fmt.Printf(`{"runtime":"go","transport":%q,"status":%d,"elapsed_ms":%.3f,"body":%s}`+"\n",
		string(c.Transport()), r.Status, r.ElapsedMs, string(r.Body))
}
