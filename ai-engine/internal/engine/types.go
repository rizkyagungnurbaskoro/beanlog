package engine

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"regexp"
	"strings"
)

const contractVersion = "1"

var turnIDPattern = regexp.MustCompile(`^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$`)
var contextRefPattern = regexp.MustCompile(`^ctx_[A-Za-z0-9_-]{1,252}$`)

type ContextRef struct {
	Kind string `json:"kind"`
	Ref  string `json:"ref"`
}

type TurnRequest struct {
	ContractVersion string       `json:"contract_version"`
	TurnID          string       `json:"turn_id"`
	Task            string       `json:"task"`
	CoffeeID        int64        `json:"coffee_id"`
	ContextRefs     []ContextRef `json:"context_refs"`
	DeadlineMS      int          `json:"deadline_ms,omitempty"`
	MaxOutputTokens int          `json:"max_output_tokens,omitempty"`
}

func decodeTurnRequest(body io.Reader) (TurnRequest, error) {
	var req TurnRequest
	dec := json.NewDecoder(body)
	dec.DisallowUnknownFields()
	if err := dec.Decode(&req); err != nil {
		return TurnRequest{}, fmt.Errorf("invalid JSON request: %w", err)
	}
	var extra any
	if err := dec.Decode(&extra); !errors.Is(err, io.EOF) {
		if err == nil {
			return TurnRequest{}, errors.New("request must contain one JSON object")
		}
		return TurnRequest{}, fmt.Errorf("invalid trailing JSON: %w", err)
	}
	if err := req.normalize(); err != nil {
		return TurnRequest{}, err
	}
	return req, nil
}

func (r *TurnRequest) normalize() error {
	if r.ContractVersion != contractVersion {
		return fmt.Errorf("unsupported contract_version")
	}
	if !turnIDPattern.MatchString(r.TurnID) {
		return errors.New("turn_id must be a UUID")
	}
	if r.Task != "explain_taste_match" {
		return errors.New("task is not supported")
	}
	if r.CoffeeID < 1 {
		return errors.New("coffee_id must be positive")
	}
	if len(r.ContextRefs) > 16 {
		return errors.New("context_refs cannot contain more than 16 references")
	}
	seen := make(map[string]struct{}, len(r.ContextRefs))
	for _, ref := range r.ContextRefs {
		if !contextRefPattern.MatchString(ref.Ref) || (ref.Kind != "taste_profile" && ref.Kind != "brew_observations") {
			return errors.New("context reference is invalid")
		}
		if strings.ContainsAny(ref.Ref, "\r\n\x00") {
			return errors.New("context reference is invalid")
		}
		key := ref.Kind + "\x00" + ref.Ref
		if _, ok := seen[key]; ok {
			return errors.New("context references must be unique")
		}
		seen[key] = struct{}{}
	}
	if r.DeadlineMS == 0 {
		r.DeadlineMS = 25_000
	}
	if r.DeadlineMS < 1_000 {
		r.DeadlineMS = 1_000
	}
	if r.DeadlineMS > 45_000 {
		r.DeadlineMS = 45_000
	}
	if r.MaxOutputTokens == 0 {
		r.MaxOutputTokens = 500
	}
	if r.MaxOutputTokens < 64 {
		r.MaxOutputTokens = 64
	}
	if r.MaxOutputTokens > 600 {
		r.MaxOutputTokens = 600
	}
	return nil
}

func requestFingerprint(req TurnRequest) [32]byte {
	b, _ := json.Marshal(req)
	return sha256Sum(b)
}

func decodeToolResult(body io.Reader) (ToolResultRequest, error) {
	var req ToolResultRequest
	dec := json.NewDecoder(body)
	dec.DisallowUnknownFields()
	if err := dec.Decode(&req); err != nil {
		return ToolResultRequest{}, fmt.Errorf("invalid JSON tool result: %w", err)
	}
	var extra any
	if err := dec.Decode(&extra); !errors.Is(err, io.EOF) {
		return ToolResultRequest{}, errors.New("tool result must contain one JSON object")
	}
	trimmedResult := bytes.TrimSpace(req.Result)
	if req.ContractVersion != contractVersion || req.CallID == "" || len(req.CallID) > 128 || len(trimmedResult) == 0 || trimmedResult[0] != '{' || !json.Valid(trimmedResult) {
		return ToolResultRequest{}, errors.New("tool result fields are invalid")
	}
	return req, nil
}

type ToolResultRequest struct {
	ContractVersion string          `json:"contract_version"`
	CallID          string          `json:"call_id"`
	Result          json.RawMessage `json:"result"`
}

func decodeStrict(raw json.RawMessage, dst any) error {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(dst); err != nil {
		return err
	}
	var extra any
	if err := dec.Decode(&extra); !errors.Is(err, io.EOF) {
		return errors.New("trailing JSON data")
	}
	return nil
}
