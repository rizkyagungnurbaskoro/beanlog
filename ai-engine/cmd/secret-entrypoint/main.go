// secret-entrypoint reads a mounted token file into the engine's existing
// ENGINE_SERVICE_TOKEN contract, then replaces itself with the engine process.
package main

import (
	"log/slog"
	"os"
	"strings"
	"syscall"
)

func readServiceToken(path string) (string, error) {
	content, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	token := strings.TrimSpace(string(content))
	if token == "" {
		return "", os.ErrInvalid
	}
	return token, nil
}

func loadServiceTokenFromFile() error {
	path := os.Getenv("ENGINE_SERVICE_TOKEN_FILE")
	if path == "" {
		return nil
	}
	token, err := readServiceToken(path)
	if err != nil {
		return err
	}
	if err := os.Setenv("ENGINE_SERVICE_TOKEN", token); err != nil {
		return err
	}
	return os.Unsetenv("ENGINE_SERVICE_TOKEN_FILE")
}

func main() {
	if err := loadServiceTokenFromFile(); err != nil {
		slog.Error("load service token file")
		os.Exit(1)
	}
	if len(os.Args) < 2 {
		slog.Error("engine command is missing")
		os.Exit(1)
	}
	if err := syscall.Exec(os.Args[1], os.Args[1:], os.Environ()); err != nil {
		slog.Error("start engine process")
		os.Exit(1)
	}
}
