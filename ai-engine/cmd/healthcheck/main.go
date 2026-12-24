// healthcheck probes readiness through the container's loopback interface.
package main

import (
	"io"
	"net/http"
	"os"
	"time"
)

func main() {
	client := http.Client{Timeout: 2 * time.Second}
	response, err := client.Get("http://127.0.0.1:8090/health/ready")
	if err != nil {
		os.Exit(1)
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, 256))
	if err != nil || response.StatusCode != http.StatusOK || string(body) != "{\"status\":\"ready\"}\n" {
		os.Exit(1)
	}
}
