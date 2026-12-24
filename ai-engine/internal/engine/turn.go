package engine

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"
)

const (
	maxToolsPerTurn  = 3
	toolBudget       = 5 * time.Second
	absoluteLimit    = 60 * time.Second
	queueWaitLimit   = 5 * time.Second
	turnRetention    = 10 * time.Minute
	maxRemembered    = 1024
	maxEventsPerTurn = 2048
	maxBytesPerToken = 64
	heartbeatPeriod  = 15 * time.Second
)

type streamEvent struct {
	Sequence uint64
	Name     string
	Data     map[string]any
}

type pendingTool struct {
	result chan json.RawMessage
}

type turn struct {
	id          string
	fingerprint [32]byte
	request     TurnRequest
	ctx         context.Context

	mu           sync.Mutex
	events       []streamEvent
	notify       chan struct{}
	terminal     bool
	expiresAt    time.Time
	cancel       context.CancelFunc
	cancelReason string
	cancelled    bool
	pending      map[string]pendingTool
	toolCount    int
	deltaBytes   int
	deltaText    strings.Builder

	manager *manager
}

type manager struct {
	mu            sync.Mutex
	turns         map[string]*turn
	active        int
	maxActive     int
	maxOutput     int
	providerLimit time.Duration
	provider      Provider
	serverClosing bool
}

func newManager(cfg Config, provider Provider) *manager {
	return &manager{
		turns:         make(map[string]*turn),
		maxActive:     cfg.Limits.MaxConcurrentTurns,
		maxOutput:     cfg.Limits.MaxOutputTokens,
		providerLimit: time.Duration(cfg.Provider.RequestTimeoutMS) * time.Millisecond,
		provider:      provider,
	}
}

func (m *manager) start(req TurnRequest) (*turn, bool, *apiError) {
	req.MaxOutputTokens = min(req.MaxOutputTokens, m.maxOutput)
	fingerprint := requestFingerprint(req)
	now := time.Now()
	m.mu.Lock()
	defer m.mu.Unlock()
	m.pruneLocked(now)
	if existing, ok := m.turns[req.TurnID]; ok {
		if existing.fingerprint != fingerprint {
			return nil, false, errTurnIDConflict()
		}
		return existing, true, nil
	}
	// Admission is non-blocking, so queue wait is zero and stays below the
	// contract's five-second queue-wait ceiling.
	if m.serverClosing || m.active >= m.maxActive {
		return nil, false, errOverloaded()
	}
	if len(m.turns) >= maxRemembered && !m.evictOldestTerminalLocked() {
		return nil, false, errOverloaded()
	}
	ctx, cancel := context.WithTimeout(context.Background(), min(time.Duration(req.DeadlineMS)*time.Millisecond, absoluteLimit))
	t := &turn{
		id:          req.TurnID,
		fingerprint: fingerprint,
		request:     req,
		ctx:         ctx,
		notify:      make(chan struct{}),
		cancel:      cancel,
		pending:     make(map[string]pendingTool),
		manager:     m,
	}
	m.turns[t.id] = t
	m.active++
	t.append("turn.started", map[string]any{"started_at": time.Now().UTC().Format(time.RFC3339Nano)})
	go m.run(ctx, t)
	return t, false, nil
}

func (m *manager) pruneLocked(now time.Time) {
	for id, t := range m.turns {
		t.mu.Lock()
		expired := t.terminal && !t.expiresAt.IsZero() && !now.Before(t.expiresAt)
		t.mu.Unlock()
		if expired {
			delete(m.turns, id)
		}
	}
}

// evictOldestTerminalLocked makes retention a replay window, not an admission
// limit. The caller holds m.mu; running turns are never eligible for eviction.
func (m *manager) evictOldestTerminalLocked() bool {
	var oldestID string
	var oldestExpiry time.Time
	for id, t := range m.turns {
		t.mu.Lock()
		terminal, expiresAt := t.terminal, t.expiresAt
		t.mu.Unlock()
		if terminal && (oldestID == "" || expiresAt.Before(oldestExpiry)) {
			oldestID, oldestExpiry = id, expiresAt
		}
	}
	if oldestID == "" {
		return false
	}
	delete(m.turns, oldestID)
	return true
}

func (m *manager) run(ctx context.Context, t *turn) {
	defer func() {
		if p := recover(); p != nil {
			t.finish("turn.error", map[string]any{"error": errorEnvelope(errInternal(), t.id)})
		}
	}()
	providerCtx, providerCancel := context.WithTimeout(ctx, m.providerLimit)
	defer providerCancel()
	gen, err := m.provider.Generate(providerCtx, t.request,
		func(delta string) error {
			if err := providerCtx.Err(); err != nil {
				return err
			}
			if len(delta) == 0 || len(delta) > 8*1024 {
				return errors.New("provider delta is empty or too large")
			}
			return t.appendDelta(delta, min(t.request.MaxOutputTokens, m.maxOutput))
		},
		func(callCtx context.Context, name string, args json.RawMessage) (json.RawMessage, error) {
			return t.callTool(callCtx, name, args)
		},
	)
	if err != nil {
		if errors.Is(ctx.Err(), context.DeadlineExceeded) || errors.Is(providerCtx.Err(), context.DeadlineExceeded) || errors.Is(err, context.DeadlineExceeded) {
			t.finish("turn.error", map[string]any{"error": errorEnvelope(errDeadline(), t.id)})
			return
		}
		if errors.Is(ctx.Err(), context.Canceled) {
			t.finish("turn.cancelled", map[string]any{"reason": t.reason()})
			return
		}
		var apiErr *apiError
		if errors.As(err, &apiErr) {
			t.finish("turn.error", map[string]any{"error": errorEnvelope(apiErr, t.id)})
			return
		}
		t.finish("turn.error", map[string]any{"error": errorEnvelope(errInternal(), t.id)})
		return
	}
	if err := providerCtx.Err(); err != nil {
		if errors.Is(err, context.DeadlineExceeded) {
			t.finish("turn.error", map[string]any{"error": errorEnvelope(errDeadline(), t.id)})
		} else {
			t.finish("turn.cancelled", map[string]any{"reason": t.reason()})
		}
		return
	}
	if strings.TrimSpace(gen.Answer) == "" || gen.OutputTokens < 1 || gen.OutputTokens > min(t.request.MaxOutputTokens, m.maxOutput) {
		t.finish("turn.error", map[string]any{"error": errorEnvelope(errInternal(), t.id)})
		return
	}
	if !validSources(t.request, gen.Sources) {
		t.finish("turn.error", map[string]any{"error": errorEnvelope(errInternal(), t.id)})
		return
	}
	streamed := t.answerDeltas()
	if streamed != "" && streamed != gen.Answer {
		t.finish("turn.error", map[string]any{"error": errorEnvelope(errInternal(), t.id)})
		return
	}
	t.finish("turn.completed", map[string]any{
		"answer": gen.Answer, "uncertain": gen.Uncertain, "sources": gen.Sources,
	})
}

func countWords(text string) int { return len(strings.Fields(text)) }

func validSources(req TurnRequest, sources []SourceRef) bool {
	if len(sources) > len(req.ContextRefs) {
		return false
	}
	allowed := make(map[string]struct{}, len(req.ContextRefs))
	for _, ref := range req.ContextRefs {
		allowed[ref.Kind+"\x00"+ref.Ref] = struct{}{}
	}
	seen := make(map[string]struct{}, len(sources))
	for _, source := range sources {
		key := source.Kind + "\x00" + source.Ref
		if _, ok := allowed[key]; !ok {
			return false
		}
		if _, ok := seen[key]; ok || len(source.Label) > 120 || strings.ContainsAny(source.Label, "\r\n\x00") {
			return false
		}
		seen[key] = struct{}{}
	}
	return true
}

func (t *turn) reason() string {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.cancelReason == "" {
		return "caller_cancelled"
	}
	return t.cancelReason
}

func (t *turn) append(name string, fields map[string]any) error {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.terminal || t.cancelled || t.ctx.Err() != nil {
		return context.Canceled
	}
	if len(t.events) >= maxEventsPerTurn-1 {
		return errInternal()
	}
	t.appendLocked(name, fields)
	return nil
}

func (t *turn) appendDelta(delta string, tokenLimit int) error {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.terminal || t.cancelled || t.ctx.Err() != nil {
		return context.Canceled
	}
	if len(delta) == 0 || len(delta) > 8*1024 || len(t.events) >= maxEventsPerTurn-1 {
		return errInternal()
	}
	maxBytes := tokenLimit * maxBytesPerToken
	if t.deltaBytes+len(delta) > maxBytes {
		return errInternal()
	}
	t.deltaBytes += len(delta)
	t.deltaText.WriteString(delta)
	t.appendLocked("answer.delta", map[string]any{"text": delta})
	return nil
}

func (t *turn) answerDeltas() string {
	t.mu.Lock()
	defer t.mu.Unlock()
	return t.deltaText.String()
}

func (t *turn) appendLocked(name string, fields map[string]any) {
	data := make(map[string]any, len(fields)+2)
	data["contract_version"] = contractVersion
	data["turn_id"] = t.id
	for key, value := range fields {
		data[key] = value
	}
	event := streamEvent{Sequence: uint64(len(t.events) + 1), Name: name, Data: data}
	t.events = append(t.events, event)
	close(t.notify)
	t.notify = make(chan struct{})
}

func (t *turn) finish(name string, fields map[string]any) bool {
	t.mu.Lock()
	if t.terminal {
		t.mu.Unlock()
		return false
	}
	// An accepted cancellation wins over an answer that was still being checked.
	if t.cancelled && name == "turn.completed" {
		name, fields = "turn.cancelled", map[string]any{"reason": t.cancelReason}
	}
	t.terminal = true
	t.expiresAt = time.Now().Add(turnRetention)
	t.appendLocked(name, fields)
	t.pending = nil
	t.mu.Unlock()
	t.cancel()
	t.manager.mu.Lock()
	if t.manager.active > 0 {
		t.manager.active--
	}
	t.manager.mu.Unlock()
	return true
}

func (t *turn) cancelByCaller() bool {
	t.mu.Lock()
	if t.terminal {
		t.mu.Unlock()
		return false
	}
	t.cancelReason = "caller_cancelled"
	t.cancelled = true
	cancel := t.cancel
	t.mu.Unlock()
	cancel()
	return true
}

func (t *turn) next(ctx context.Context, cursor int) (streamEvent, bool, bool) {
	for {
		t.mu.Lock()
		if cursor < len(t.events) {
			event := t.events[cursor]
			t.mu.Unlock()
			return event, true, false
		}
		if t.terminal {
			t.mu.Unlock()
			return streamEvent{}, false, false
		}
		notify := t.notify
		t.mu.Unlock()
		timer := time.NewTimer(heartbeatPeriod)
		select {
		case <-ctx.Done():
			timer.Stop()
			return streamEvent{}, false, false
		case <-notify:
			timer.Stop()
		case <-timer.C:
			return streamEvent{}, false, true
		}
	}
}

func (t *turn) callTool(ctx context.Context, name string, args json.RawMessage) (json.RawMessage, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if err := validateTool(t.request, name, args); err != nil {
		return nil, err
	}
	toolCtx, cancel := context.WithTimeout(ctx, toolBudget)
	defer cancel()
	callID, err := randomID("call_")
	if err != nil {
		return nil, err
	}
	waiter := pendingTool{result: make(chan json.RawMessage, 1)}
	t.mu.Lock()
	if t.terminal || t.cancelled || t.ctx.Err() != nil {
		t.mu.Unlock()
		return nil, context.Canceled
	}
	if t.toolCount >= maxToolsPerTurn {
		t.mu.Unlock()
		return nil, errToolNotAllowed()
	}
	t.toolCount++
	t.pending[callID] = waiter
	t.mu.Unlock()
	if err := t.append("tool.call", map[string]any{
		"call_id": callID, "name": name, "arguments": json.RawMessage(args),
	}); err != nil {
		t.removePending(callID)
		return nil, err
	}
	select {
	case result := <-waiter.result:
		return result, nil
	case <-toolCtx.Done():
		t.removePending(callID)
		if errors.Is(toolCtx.Err(), context.DeadlineExceeded) {
			return nil, errDeadline()
		}
		return nil, toolCtx.Err()
	}
}

func validateTool(req TurnRequest, name string, args json.RawMessage) error {
	switch name {
	case "taste_context.read":
		var input struct {
			ContextRef string `json:"context_ref"`
		}
		if err := decodeStrict(args, &input); err != nil || input.ContextRef == "" {
			return errToolNotAllowed()
		}
		for _, ref := range req.ContextRefs {
			if ref.Ref == input.ContextRef {
				return nil
			}
		}
		return errToolNotAllowed()
	case "coffee_context.read":
		var input struct {
			CoffeeID int64 `json:"coffee_id"`
		}
		if err := decodeStrict(args, &input); err != nil || input.CoffeeID != req.CoffeeID {
			return errToolNotAllowed()
		}
		return nil
	default:
		return errToolNotAllowed()
	}
}

func (t *turn) submitToolResult(callID string, result json.RawMessage) *apiError {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.terminal || t.cancelled || t.ctx.Err() != nil {
		return errToolCallExpired()
	}
	waiter, ok := t.pending[callID]
	if !ok {
		return errToolCallUnknown()
	}
	delete(t.pending, callID)
	waiter.result <- append(json.RawMessage(nil), result...)
	return nil
}

func (t *turn) removePending(callID string) {
	t.mu.Lock()
	delete(t.pending, callID)
	t.mu.Unlock()
}

func randomID(prefix string) (string, error) {
	var raw [16]byte
	if _, err := rand.Read(raw[:]); err != nil {
		return "", fmt.Errorf("generate identifier: %w", err)
	}
	return prefix + hex.EncodeToString(raw[:]), nil
}
