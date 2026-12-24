package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestReadServiceToken(t *testing.T) {
	path := filepath.Join(t.TempDir(), "token")
	if err := os.WriteFile(path, []byte(" synthetic-test-token \n"), 0o600); err != nil {
		t.Fatal(err)
	}
	got, err := readServiceToken(path)
	if err != nil || got != "synthetic-test-token" {
		t.Fatalf("readServiceToken() = %q, %v", got, err)
	}
}

func TestLoadServiceTokenFromFileUsesEngineEnvironmentContract(t *testing.T) {
	path := filepath.Join(t.TempDir(), "token")
	if err := os.WriteFile(path, []byte("synthetic-test-token\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("ENGINE_SERVICE_TOKEN_FILE", path)
	t.Setenv("ENGINE_SERVICE_TOKEN", "old-token")
	if err := loadServiceTokenFromFile(); err != nil {
		t.Fatal("loadServiceTokenFromFile() returned an error")
	}
	if got := os.Getenv("ENGINE_SERVICE_TOKEN"); got != "synthetic-test-token" {
		t.Fatalf("engine token environment was not populated: got %q", got)
	}
	if _, ok := os.LookupEnv("ENGINE_SERVICE_TOKEN_FILE"); ok {
		t.Fatal("secret file path remains in the engine environment")
	}
}

func TestReadServiceTokenRejectsEmptyAndMissingFiles(t *testing.T) {
	empty := filepath.Join(t.TempDir(), "empty")
	if err := os.WriteFile(empty, []byte(" \n\t"), 0o600); err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{empty, filepath.Join(t.TempDir(), "missing")} {
		if got, err := readServiceToken(path); err == nil || got != "" {
			t.Fatalf("readServiceToken(%q) = %q, %v; want an error and no token", path, got, err)
		}
	}
}
