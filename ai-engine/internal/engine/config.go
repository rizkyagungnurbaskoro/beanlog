package engine

import (
	"errors"
	"fmt"
	"io"
	"net/url"
	"os"
	"path/filepath"
	"strings"

	"gopkg.in/yaml.v3"
)

type Config struct {
	Provider ProviderConfig `yaml:"provider"`
	Limits   LimitsConfig   `yaml:"limits"`
	Server   ServerConfig   `yaml:"server"`
}

type ProviderConfig struct {
	ID               string `yaml:"id"`
	Model            string `yaml:"model"`
	Endpoint         string `yaml:"endpoint,omitempty"`
	CredentialFile   string `yaml:"credential_file,omitempty"`
	RequestTimeoutMS int    `yaml:"request_timeout_ms"`
}

type LimitsConfig struct {
	MaxConcurrentTurns int `yaml:"max_concurrent_turns"`
	MaxOutputTokens    int `yaml:"max_output_tokens"`
}

type ServerConfig struct {
	ListenAddr string `yaml:"listen_addr"`
}

func DefaultConfig() Config {
	return Config{
		Provider: ProviderConfig{ID: "mock", Model: "deterministic-fixture", RequestTimeoutMS: 20_000},
		Limits:   LimitsConfig{MaxConcurrentTurns: 8, MaxOutputTokens: 600},
		Server:   ServerConfig{ListenAddr: "127.0.0.1:8090"},
	}
}

func LoadConfig(r io.Reader) (Config, error) {
	cfg := DefaultConfig()
	dec := yaml.NewDecoder(r)
	dec.KnownFields(true)
	if err := dec.Decode(&cfg); err != nil {
		return Config{}, fmt.Errorf("decode configuration: %w", err)
	}
	var extra any
	if err := dec.Decode(&extra); !errors.Is(err, io.EOF) {
		if err == nil {
			return Config{}, errors.New("configuration must contain one YAML document")
		}
		return Config{}, fmt.Errorf("decode trailing configuration: %w", err)
	}
	if err := cfg.Validate(); err != nil {
		return Config{}, err
	}
	return cfg, nil
}

func LoadConfigFile(path string) (Config, error) {
	f, err := os.Open(path)
	if err != nil {
		return Config{}, fmt.Errorf("open configuration: %w", err)
	}
	defer f.Close()
	return LoadConfig(f)
}

func (c Config) Validate() error {
	if strings.TrimSpace(c.Provider.ID) == "" || strings.TrimSpace(c.Provider.Model) == "" {
		return errors.New("provider.id and provider.model are required")
	}
	if strings.TrimSpace(c.Server.ListenAddr) == "" {
		return errors.New("server.listen_addr is required")
	}
	if c.Provider.RequestTimeoutMS < 1 || c.Provider.RequestTimeoutMS > 60_000 {
		return errors.New("provider.request_timeout_ms must be between 1 and 60000")
	}
	if c.Limits.MaxConcurrentTurns < 1 || c.Limits.MaxConcurrentTurns > 256 {
		return errors.New("limits.max_concurrent_turns must be between 1 and 256")
	}
	if c.Limits.MaxOutputTokens < 64 || c.Limits.MaxOutputTokens > 600 {
		return errors.New("limits.max_output_tokens must be between 64 and 600")
	}
	if c.Provider.CredentialFile != "" && !filepath.IsAbs(c.Provider.CredentialFile) {
		return errors.New("provider.credential_file must be an absolute path")
	}
	if c.Provider.Endpoint != "" {
		u, err := url.ParseRequestURI(c.Provider.Endpoint)
		if err != nil || u.Scheme != "https" || u.Host == "" {
			return errors.New("provider.endpoint must be an absolute HTTPS URL")
		}
	}
	return nil
}
