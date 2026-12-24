package engine

import (
	"context"
	"encoding/json"
	"fmt"
	"math/rand"
	"sync/atomic"
	"time"
)

type SourceRef struct {
	Kind  string `json:"kind"`
	Ref   string `json:"ref"`
	Label string `json:"label,omitempty"`
}

type Generation struct {
	Answer       string      `json:"answer"`
	Uncertain    bool        `json:"uncertain"`
	Sources      []SourceRef `json:"sources"`
	OutputTokens int         `json:"-"` // Adapter-reported usage for the complete answer.
}

type ToolInvoker func(context.Context, string, json.RawMessage) (json.RawMessage, error)

// Provider is the engine boundary for text generation. Implementations receive
// only a validated request and a restricted read-tool callback.
type Provider interface {
	// Generate must honor ctx, enforce its own output-token ceiling, and return
	// usage for the exact answer it returns.
	Generate(context.Context, TurnRequest, func(string) error, ToolInvoker) (Generation, error)
}

type ToolCallSpec struct {
	Name      string
	Arguments json.RawMessage
}

// MockFixture is test/development input for the deterministic mock adapter.
type MockFixture struct {
	Chunks        []string
	Tool          *ToolCallSpec
	Delay         time.Duration
	WaitForCancel bool
	Uncertain     bool
}

type MockProvider struct {
	seed     int64
	fixtures map[int64]MockFixture
	runs     atomic.Int64
}

func NewMockProvider(seed int64, fixtures map[int64]MockFixture) *MockProvider {
	copyFixtures := make(map[int64]MockFixture, len(fixtures))
	for id, fixture := range fixtures {
		copyFixtures[id] = cloneFixture(fixture)
	}
	return &MockProvider{seed: seed, fixtures: copyFixtures}
}

func cloneFixture(f MockFixture) MockFixture {
	f.Chunks = append([]string(nil), f.Chunks...)
	if f.Tool != nil {
		call := *f.Tool
		call.Arguments = append(json.RawMessage(nil), f.Tool.Arguments...)
		f.Tool = &call
	}
	return f
}

func (p *MockProvider) Runs() int64 { return p.runs.Load() }

func (p *MockProvider) Generate(ctx context.Context, req TurnRequest, emit func(string) error, callTool ToolInvoker) (Generation, error) {
	p.runs.Add(1)
	fixture, ok := p.fixtures[req.CoffeeID]
	if !ok {
		fixture = p.defaultFixture(req)
	}
	if fixture.WaitForCancel {
		<-ctx.Done()
		return Generation{}, ctx.Err()
	}
	if fixture.Delay > 0 {
		t := time.NewTimer(fixture.Delay)
		defer t.Stop()
		select {
		case <-ctx.Done():
			return Generation{}, ctx.Err()
		case <-t.C:
		}
	}
	if fixture.Tool != nil {
		if _, err := callTool(ctx, fixture.Tool.Name, fixture.Tool.Arguments); err != nil {
			return Generation{}, err
		}
	}
	answer := ""
	for _, chunk := range fixture.Chunks {
		if err := ctx.Err(); err != nil {
			return Generation{}, err
		}
		if chunk == "" {
			continue
		}
		if err := emit(chunk); err != nil {
			return Generation{}, err
		}
		answer += chunk
	}
	sources := make([]SourceRef, 0, len(req.ContextRefs))
	for _, ref := range req.ContextRefs {
		sources = append(sources, SourceRef{Kind: ref.Kind, Ref: ref.Ref})
	}
	// The mock's word count is deterministic fixture usage, not a tokenizer for
	// future provider adapters.
	return Generation{Answer: answer, Uncertain: fixture.Uncertain, Sources: sources, OutputTokens: countWords(answer)}, nil
}

func (p *MockProvider) defaultFixture(req TurnRequest) MockFixture {
	// The seed and coffee identifier select one of two fixed, non-personal
	// fixtures. No provider or other network is contacted.
	choices := [][]string{
		{fmt.Sprintf("Mock explanation for coffee %d. ", req.CoffeeID), "Taste-fit evidence is uncertain until context is evaluated."},
		{fmt.Sprintf("Mock taste match for coffee %d. ", req.CoffeeID), "Compare it with the referenced profile before drawing a conclusion."},
	}
	rng := rand.New(rand.NewSource(p.seed + req.CoffeeID))
	return MockFixture{Chunks: choices[rng.Intn(len(choices))], Uncertain: true}
}
