package engine

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestLoadConfigDefaultsAndRejectsInlineSecrets(t *testing.T) {
	cfg, err := LoadConfig(strings.NewReader("provider:\n  id: mock\n  model: test\n"))
	if err != nil {
		t.Fatal(err)
	}
	if cfg.Limits.MaxConcurrentTurns != 8 || cfg.Limits.MaxOutputTokens != 600 || cfg.Server.ListenAddr != "127.0.0.1:8090" {
		t.Fatalf("unexpected defaults: %+v", cfg)
	}
	_, err = LoadConfig(strings.NewReader("provider:\n  id: mock\n  model: test\n  api_key: inline-secret\n"))
	if err == nil {
		t.Fatal("unknown inline credential field accepted")
	}
	if strings.Contains(err.Error(), "inline-secret") {
		t.Fatal("configuration error exposed the submitted secret")
	}
	_, err = LoadConfig(strings.NewReader("provider:\n  id: mock\n  model: test\n  credential_file: relative/token\n"))
	if err == nil {
		t.Fatal("relative credential path accepted")
	}
}

func TestTurnRequestValidationAndClamps(t *testing.T) {
	tests := []struct {
		name       string
		deadline   int
		maxTokens  int
		wantLimit  int
		wantTokens int
	}{
		{name: "defaults", wantLimit: 25_000, wantTokens: 500},
		{name: "lower clamp", deadline: 200, maxTokens: 1, wantLimit: 1_000, wantTokens: 64},
		{name: "upper clamp", deadline: 99_000, maxTokens: 900, wantLimit: 45_000, wantTokens: 600},
		{name: "in range", deadline: 12_345, maxTokens: 240, wantLimit: 12_345, wantTokens: 240},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			req := TurnRequest{ContractVersion: "1", TurnID: "0194d2c6-7f8b-7a1a-8d07-6e20d4b9db11", Task: "explain_taste_match", CoffeeID: 4, DeadlineMS: tt.deadline, MaxOutputTokens: tt.maxTokens}
			if err := req.normalize(); err != nil {
				t.Fatal(err)
			}
			if req.DeadlineMS != tt.wantLimit || req.MaxOutputTokens != tt.wantTokens {
				t.Fatalf("got deadline=%d tokens=%d", req.DeadlineMS, req.MaxOutputTokens)
			}
		})
	}
	bad := TurnRequest{ContractVersion: "2", TurnID: "0194d2c6-7f8b-7a1a-8d07-6e20d4b9db11", Task: "explain_taste_match", CoffeeID: 4}
	if err := bad.normalize(); err == nil {
		t.Fatal("unsupported contract version accepted")
	}
	bad = TurnRequest{ContractVersion: "1", TurnID: "0194d2c6-7f8b-7a1a-8d07-6e20d4b9db11", Task: "explain_taste_match", CoffeeID: 4, ContextRefs: []ContextRef{{Kind: "taste_profile", Ref: "person@example.test"}}}
	if err := bad.normalize(); err == nil {
		t.Fatal("non-opaque context reference accepted")
	}
	if _, err := decodeToolResult(strings.NewReader(`{"contract_version":"1","call_id":"call_test","result":[]}`)); err == nil {
		t.Fatal("non-object tool result accepted")
	}
	if err := decodeStrict(json.RawMessage(`{"context_ref":"ctx_ok"}{"second":true}`), &struct {
		ContextRef string `json:"context_ref"`
	}{}); err == nil {
		t.Fatal("trailing tool-argument JSON accepted")
	}
}

func TestStructuredErrorCodeTable(t *testing.T) {
	tests := []struct {
		name      string
		err       *apiError
		code      string
		status    int
		retryable bool
	}{
		{"invalid_request", errInvalidRequest(), "invalid_request", 400, false},
		{"unauthorized", errUnauthorized(), "unauthorized", 401, false},
		{"turn_id_conflict", errTurnIDConflict(), "turn_id_conflict", 409, false},
		{"context_unavailable", errContextUnavailable(), "context_unavailable", 422, false},
		{"tool_not_allowed", errToolNotAllowed(), "tool_not_allowed", 422, false},
		{"overloaded", errOverloaded(), "overloaded", 429, true},
		{"provider_unavailable", errProviderUnavailable(), "provider_unavailable", 503, true},
		{"deadline_exceeded", errDeadline(), "deadline_exceeded", 504, true},
		{"internal_error", errInternal(), "internal_error", 500, false},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if tt.err.Code != tt.code || tt.err.Status != tt.status || tt.err.Retryable != tt.retryable {
				t.Fatalf("got %+v", tt.err)
			}
			body := errorEnvelope(tt.err, "request-123")
			if body.RequestID != "request-123" || body.Code != tt.code || body.Retryable != tt.retryable || body.Message == "" {
				t.Fatalf("bad envelope: %+v", body)
			}
		})
	}
}

func TestProviderSourcesMustBeRequestReferences(t *testing.T) {
	req := TurnRequest{ContextRefs: []ContextRef{{Kind: "taste_profile", Ref: "ctx_known"}}}
	if !validSources(req, []SourceRef{{Kind: "taste_profile", Ref: "ctx_known"}}) {
		t.Fatal("valid source reference rejected")
	}
	for _, sources := range [][]SourceRef{
		{{Kind: "taste_profile", Ref: "ctx_invented"}},
		{{Kind: "taste_profile", Ref: "ctx_known"}, {Kind: "taste_profile", Ref: "ctx_known"}},
		{{Kind: "taste_profile", Ref: "ctx_known", Label: strings.Repeat("x", 121)}},
	} {
		if validSources(req, sources) {
			t.Fatalf("invalid sources accepted: %+v", sources)
		}
	}
}
