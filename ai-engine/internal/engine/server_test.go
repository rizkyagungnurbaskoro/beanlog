package engine

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"testing"
	"time"
)

const testToken = "unit-test-service-token"

type testHarness struct {
	app    *Server
	http   *httptest.Server
	client *http.Client
	token  string
}

func newHarness(t *testing.T, cfg Config, provider Provider) *testHarness {
	t.Helper()
	app, err := NewServer(cfg, testToken, provider)
	if err != nil {
		t.Fatal(err)
	}
	ts := httptest.NewServer(app.Handler())
	t.Cleanup(func() {
		app.Close()
		ts.Close()
	})
	return &testHarness{app: app, http: ts, client: ts.Client(), token: testToken}
}

func baseRequest(id string) TurnRequest {
	return TurnRequest{
		ContractVersion: "1",
		TurnID:          id,
		Task:            "explain_taste_match",
		CoffeeID:        42,
		ContextRefs:     []ContextRef{{Kind: "taste_profile", Ref: "ctx_test_1"}},
	}
}

func (h *testHarness) start(t *testing.T, req TurnRequest) (*http.Response, *bufio.Reader) {
	t.Helper()
	body, err := json.Marshal(req)
	if err != nil {
		t.Fatal(err)
	}
	request, err := http.NewRequest(http.MethodPost, h.http.URL+"/v1/turns", bytes.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Authorization", "Bearer "+h.token)
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("Accept", "text/event-stream")
	resp, err := h.client.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	return resp, bufio.NewReader(resp.Body)
}

type parsedEvent struct {
	ID   int
	Name string
	Data map[string]any
}

func readEvent(t *testing.T, reader *bufio.Reader) parsedEvent {
	t.Helper()
	var event parsedEvent
	var data strings.Builder
	for {
		line, err := reader.ReadString('\n')
		if err != nil {
			t.Fatalf("read SSE line: %v", err)
		}
		line = strings.TrimSuffix(strings.TrimSuffix(line, "\n"), "\r")
		if line == "" {
			break
		}
		if strings.HasPrefix(line, "id: ") {
			if _, err := fmt.Sscanf(strings.TrimPrefix(line, "id: "), "%d", &event.ID); err != nil {
				t.Fatalf("bad SSE id %q: %v", line, err)
			}
		} else if strings.HasPrefix(line, "event: ") {
			event.Name = strings.TrimPrefix(line, "event: ")
		} else if strings.HasPrefix(line, "data: ") {
			if data.Len() > 0 {
				data.WriteByte('\n')
			}
			data.WriteString(strings.TrimPrefix(line, "data: "))
		}
	}
	if event.ID == 0 || event.Name == "" || data.Len() == 0 {
		t.Fatalf("incomplete SSE event: %+v", event)
	}
	if err := json.Unmarshal([]byte(data.String()), &event.Data); err != nil {
		t.Fatalf("invalid SSE event JSON: %v", err)
	}
	return event
}

func readToTerminal(t *testing.T, reader *bufio.Reader) []parsedEvent {
	t.Helper()
	var events []parsedEvent
	for {
		event := readEvent(t, reader)
		events = append(events, event)
		if isTerminal(event.Name) {
			return events
		}
	}
}

func isTerminal(name string) bool {
	return name == "turn.completed" || name == "turn.cancelled" || name == "turn.error"
}

func requestBody(t *testing.T, value any) io.Reader {
	t.Helper()
	body, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return bytes.NewReader(body)
}

func doAuthorized(t *testing.T, h *testHarness, method, path string, body io.Reader) *http.Response {
	t.Helper()
	req, err := http.NewRequest(method, h.http.URL+path, body)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Authorization", "Bearer "+h.token)
	req.Header.Set("Content-Type", "application/json")
	resp, err := h.client.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	return resp
}

func TestFullTurnAndIdempotentReplay(t *testing.T) {
	cfg := DefaultConfig()
	provider := NewMockProvider(7, nil)
	h := newHarness(t, cfg, provider)
	req := baseRequest("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db11")
	resp, reader := h.start(t, req)
	if resp.StatusCode != http.StatusOK || resp.Header.Get("Content-Type") != "text/event-stream; charset=utf-8" {
		t.Fatalf("unexpected SSE response: %d %q", resp.StatusCode, resp.Header.Get("Content-Type"))
	}
	first := readToTerminal(t, reader)
	_ = resp.Body.Close()
	if first[0].Name != "turn.started" || first[len(first)-1].Name != "turn.completed" {
		t.Fatalf("unexpected event sequence: %v", eventNames(first))
	}
	answer := ""
	for i, event := range first {
		if event.ID != i+1 {
			t.Fatalf("event IDs are not sequential: got %d at index %d", event.ID, i)
		}
		if event.Name == "answer.delta" {
			answer += event.Data["text"].(string)
		}
		if event.Name == "turn.completed" {
			if event.Data["answer"] != answer || event.Data["uncertain"] != true {
				t.Fatalf("final event does not match deltas: %+v", event.Data)
			}
		}
	}
	if answer == "" {
		t.Fatal("mock provider produced no deltas")
	}

	resp, reader = h.start(t, req)
	replay := readToTerminal(t, reader)
	_ = resp.Body.Close()
	if !equalEvents(first, replay) {
		t.Fatalf("matching replay differs: first=%v replay=%v", eventNames(first), eventNames(replay))
	}
	if provider.Runs() != 1 {
		t.Fatalf("matching replay ran provider %d times", provider.Runs())
	}

	conflict := req
	conflict.CoffeeID++
	req2, err := http.NewRequest(http.MethodPost, h.http.URL+"/v1/turns", requestBody(t, conflict))
	if err != nil {
		t.Fatal(err)
	}
	req2.Header.Set("Authorization", "Bearer "+h.token)
	req2.Header.Set("Accept", "text/event-stream")
	req2.Header.Set("Content-Type", "application/json")
	resp, err = h.client.Do(req2)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	var failure errorBody
	if err := json.NewDecoder(resp.Body).Decode(&failure); err != nil {
		t.Fatal(err)
	}
	if resp.StatusCode != http.StatusConflict || failure.Error.Code != "turn_id_conflict" {
		t.Fatalf("expected turn_id_conflict, got %d %+v", resp.StatusCode, failure.Error)
	}
}

func eventNames(events []parsedEvent) []string {
	var names []string
	for _, e := range events {
		names = append(names, e.Name)
	}
	return names
}

func equalEvents(a, b []parsedEvent) bool {
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		if a[i].ID != b[i].ID || a[i].Name != b[i].Name || !reflect.DeepEqual(a[i].Data, b[i].Data) {
			return false
		}
	}
	return true
}

func TestToolCallRoundTripAndRejectsReuse(t *testing.T) {
	cfg := DefaultConfig()
	provider := NewMockProvider(1, map[int64]MockFixture{
		42: {
			Chunks:    []string{"tool result considered."},
			Tool:      &ToolCallSpec{Name: "taste_context.read", Arguments: json.RawMessage(`{"context_ref":"ctx_test_1"}`)},
			Uncertain: true,
		},
	})
	h := newHarness(t, cfg, provider)
	resp, reader := h.start(t, baseRequest("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db12"))
	defer resp.Body.Close()
	if got := readEvent(t, reader).Name; got != "turn.started" {
		t.Fatalf("first event = %s", got)
	}
	tool := readEvent(t, reader)
	if tool.Name != "tool.call" || tool.Data["name"] != "taste_context.read" {
		t.Fatalf("unexpected tool event: %+v", tool)
	}
	callID := tool.Data["call_id"].(string)
	resultBody := ToolResultRequest{ContractVersion: "1", CallID: callID, Result: json.RawMessage(`{"facts":[{"key":"preferred_acidity","value":"bright"}]}`)}
	accepted := doAuthorized(t, h, http.MethodPost, "/v1/turns/0194d2c6-7f8b-7a1a-8d07-6e20d4b9db12/tool-results", requestBody(t, resultBody))
	if accepted.StatusCode != http.StatusAccepted {
		t.Fatalf("tool result status %d", accepted.StatusCode)
	}
	_ = accepted.Body.Close()
	var tail []parsedEvent
	for {
		event := readEvent(t, reader)
		tail = append(tail, event)
		if isTerminal(event.Name) {
			break
		}
	}
	if tail[len(tail)-1].Name != "turn.completed" {
		t.Fatalf("tool flow did not complete: %v", eventNames(tail))
	}

	for _, test := range []struct {
		name string
		id   string
	}{
		{name: "repeated call", id: "/v1/turns/0194d2c6-7f8b-7a1a-8d07-6e20d4b9db12/tool-results"},
		{name: "unknown turn", id: "/v1/turns/0194d2c6-7f8b-7a1a-8d07-6e20d4b9db13/tool-results"},
	} {
		t.Run(test.name, func(t *testing.T) {
			late := doAuthorized(t, h, http.MethodPost, test.id, requestBody(t, resultBody))
			defer late.Body.Close()
			if late.StatusCode != http.StatusNotFound {
				t.Fatalf("late tool result status %d", late.StatusCode)
			}
		})
	}
}

func TestCancellationIsPromptAndIdempotent(t *testing.T) {
	cfg := DefaultConfig()
	provider := NewMockProvider(1, map[int64]MockFixture{42: {WaitForCancel: true}})
	h := newHarness(t, cfg, provider)
	resp, reader := h.start(t, baseRequest("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db14"))
	defer resp.Body.Close()
	if got := readEvent(t, reader).Name; got != "turn.started" {
		t.Fatalf("first event = %s", got)
	}
	start := time.Now()
	cancelResp := doAuthorized(t, h, http.MethodDelete, "/v1/turns/0194d2c6-7f8b-7a1a-8d07-6e20d4b9db14", nil)
	if cancelResp.StatusCode != http.StatusAccepted {
		t.Fatalf("cancel status %d", cancelResp.StatusCode)
	}
	_ = cancelResp.Body.Close()
	terminal := readEvent(t, reader)
	if terminal.Name != "turn.cancelled" || terminal.Data["reason"] != "caller_cancelled" {
		t.Fatalf("unexpected cancellation event: %+v", terminal)
	}
	if time.Since(start) > 2*time.Second {
		t.Fatal("cancellation exceeded the two-second budget")
	}
	second := doAuthorized(t, h, http.MethodDelete, "/v1/turns/0194d2c6-7f8b-7a1a-8d07-6e20d4b9db14", nil)
	defer second.Body.Close()
	if second.StatusCode != http.StatusNoContent {
		t.Fatalf("repeat cancel status %d", second.StatusCode)
	}
}

func TestDeadlineExceededAndOverload(t *testing.T) {
	t.Run("deadline", func(t *testing.T) {
		cfg := DefaultConfig()
		provider := NewMockProvider(1, map[int64]MockFixture{42: {Delay: 2 * time.Second}})
		h := newHarness(t, cfg, provider)
		req := baseRequest("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db15")
		req.DeadlineMS = 1_000
		resp, reader := h.start(t, req)
		defer resp.Body.Close()
		events := readToTerminal(t, reader)
		last := events[len(events)-1]
		if last.Name != "turn.error" || last.Data["error"].(map[string]any)["code"] != "deadline_exceeded" {
			t.Fatalf("unexpected deadline result: %+v", last)
		}
	})

	t.Run("overload", func(t *testing.T) {
		cfg := DefaultConfig()
		cfg.Limits.MaxConcurrentTurns = 1
		provider := NewMockProvider(1, map[int64]MockFixture{42: {WaitForCancel: true}})
		h := newHarness(t, cfg, provider)
		firstID := "0194d2c6-7f8b-7a1a-8d07-6e20d4b9db16"
		resp, reader := h.start(t, baseRequest(firstID))
		defer resp.Body.Close()
		_ = readEvent(t, reader)
		second := baseRequest("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db17")
		body, _ := json.Marshal(second)
		req, _ := http.NewRequest(http.MethodPost, h.http.URL+"/v1/turns", bytes.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+h.token)
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Accept", "text/event-stream")
		busy, err := h.client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer busy.Body.Close()
		if busy.StatusCode != http.StatusTooManyRequests {
			t.Fatalf("overload status %d", busy.StatusCode)
		}
		cancel := doAuthorized(t, h, http.MethodDelete, "/v1/turns/"+firstID, nil)
		_ = cancel.Body.Close()
		if cancel.StatusCode != http.StatusAccepted {
			t.Fatalf("cleanup cancel status %d", cancel.StatusCode)
		}
		if got := readEvent(t, reader).Name; got != "turn.cancelled" {
			t.Fatalf("terminal event = %s", got)
		}
	})
}

func TestHTTPValidationAndAuth(t *testing.T) {
	h := newHarness(t, DefaultConfig(), NewMockProvider(1, nil))
	req := baseRequest("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db18")
	body, _ := json.Marshal(req)
	request, _ := http.NewRequest(http.MethodPost, h.http.URL+"/v1/turns", bytes.NewReader(body))
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("Accept", "text/event-stream")
	request.Header.Set("Authorization", "Bearer wrong-token")
	resp, err := h.client.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	if resp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("unauthorized status %d", resp.StatusCode)
	}
	data, _ := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	if bytes.Contains(data, []byte(testToken)) || !bytes.Contains(data, []byte(`"code":"unauthorized"`)) {
		t.Fatalf("bad auth error body: %s", data)
	}

	tooLarge := bytes.Repeat([]byte(" "), maxBodyBytes+1)
	request, _ = http.NewRequest(http.MethodPost, h.http.URL+"/v1/turns", bytes.NewReader(tooLarge))
	request.Header.Set("Authorization", "Bearer "+h.token)
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("Accept", "text/event-stream")
	resp, err = h.client.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusRequestEntityTooLarge {
		t.Fatalf("request body limit status %d", resp.StatusCode)
	}
}

func TestMissingOrNonBearerAuthorizationIsRejectedOnTurnEndpoints(t *testing.T) {
	h := newHarness(t, DefaultConfig(), NewMockProvider(1, nil))
	turnID := "0194d2c6-7f8b-7a1a-8d07-6e20d4b9db24"
	startBody, err := json.Marshal(baseRequest(turnID))
	if err != nil {
		t.Fatal(err)
	}
	toolBody, err := json.Marshal(ToolResultRequest{ContractVersion: "1", CallID: "call_test", Result: json.RawMessage(`{"facts":[]}`)})
	if err != nil {
		t.Fatal(err)
	}
	endpoints := []struct {
		method string
		path   string
		body   []byte
	}{
		{http.MethodPost, "/v1/turns", startBody},
		{http.MethodPost, "/v1/turns/" + turnID + "/tool-results", toolBody},
		{http.MethodDelete, "/v1/turns/" + turnID, nil},
	}
	credentials := []struct {
		name   string
		header string
	}{
		{name: "missing"},
		{name: "basic", header: "Basic dXNlcjpwYXNz"},
		{name: "empty bearer", header: "Bearer "},
	}
	for _, endpoint := range endpoints {
		for _, credential := range credentials {
			t.Run(endpoint.method+" "+endpoint.path+"/"+credential.name, func(t *testing.T) {
				var body io.Reader
				if endpoint.body != nil {
					body = bytes.NewReader(endpoint.body)
				}
				req, err := http.NewRequest(endpoint.method, h.http.URL+endpoint.path, body)
				if err != nil {
					t.Fatal(err)
				}
				if credential.header != "" {
					req.Header.Set("Authorization", credential.header)
				}
				if endpoint.method == http.MethodPost {
					req.Header.Set("Content-Type", "application/json")
					req.Header.Set("Accept", "text/event-stream")
				}
				resp, err := h.client.Do(req)
				if err != nil {
					t.Fatal(err)
				}
				defer resp.Body.Close()
				if resp.StatusCode != http.StatusUnauthorized {
					data, _ := io.ReadAll(resp.Body)
					t.Fatalf("status = %d, want 401; body=%s", resp.StatusCode, data)
				}
			})
		}
	}
}

func TestRetainedTerminalTurnsDoNotBlockAdmission(t *testing.T) {
	m := newManager(DefaultConfig(), NewMockProvider(1, nil))
	now := time.Now()
	oldestID := "retained-oldest"
	for i := range maxRemembered {
		id := fmt.Sprintf("retained-%04d", i)
		expiry := now.Add(time.Minute + time.Duration(i)*time.Second)
		if i == 0 {
			id = oldestID
		}
		m.turns[id] = &turn{id: id, terminal: true, expiresAt: expiry, manager: m}
	}
	if m.active != 0 || len(m.turns) != maxRemembered {
		t.Fatalf("bad setup: active=%d retained=%d", m.active, len(m.turns))
	}

	request := baseRequest("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db25")
	request.DeadlineMS = 25_000
	request.MaxOutputTokens = 500
	started, replay, apiErr := m.start(request)
	if apiErr != nil || replay || started == nil {
		t.Fatalf("new turn refused behind terminal retention: turn=%v replay=%t error=%v", started, replay, apiErr)
	}
	m.mu.Lock()
	_, oldestRetained := m.turns[oldestID]
	_, admitted := m.turns[started.id]
	retained := len(m.turns)
	m.mu.Unlock()
	if oldestRetained || !admitted || retained != maxRemembered {
		t.Fatalf("oldest terminal eviction/admission mismatch: oldest=%t admitted=%t retained=%d", oldestRetained, admitted, retained)
	}

	deadline := time.Now().Add(time.Second)
	for {
		started.mu.Lock()
		terminal := started.terminal
		started.mu.Unlock()
		if terminal {
			return
		}
		if time.Now().After(deadline) {
			started.cancelByCaller()
			t.Fatal("admitted mock turn did not reach a terminal state")
		}
		time.Sleep(time.Millisecond)
	}
}

func TestAcceptedCancellationIsNeverFollowedByCompletion(t *testing.T) {
	m := newManager(DefaultConfig(), NewMockProvider(1, nil))
	running := &turn{id: "cancel-race", ctx: context.Background(), cancel: func() {}, notify: make(chan struct{}), manager: m}
	if !running.cancelByCaller() {
		t.Fatal("cancellation was not accepted")
	}
	running.finish("turn.completed", map[string]any{"answer": "late"})
	last := running.events[len(running.events)-1]
	if last.Name != "turn.cancelled" || last.Data["answer"] != nil || last.Data["reason"] != "caller_cancelled" {
		t.Fatalf("unexpected terminal event: %+v", last)
	}
}

// No listener: the handler is called directly, with a turn that is waiting for its tool result.
func TestToolResultAcceptsFullBrewHistoryWithinHardLimit(t *testing.T) {
	brews := make([]map[string]any, 10)
	for i := range brews {
		notes := make([]string, 12)
		for j := range notes {
			notes[j] = strings.Repeat("n", 480)
		}
		brews[i] = map[string]any{"kind": "brew", "method": "v60", "observed_notes": notes}
	}
	for i, test := range []struct {
		name  string
		facts any
		min   int
		want  int
	}{
		{name: "brew history", facts: brews, min: 58_000, want: http.StatusAccepted},
		{name: "over the hard limit", facts: strings.Repeat("n", maxToolResultBytes), min: maxToolResultBytes, want: http.StatusBadRequest},
	} {
		t.Run(test.name, func(t *testing.T) {
			provider := NewMockProvider(1, map[int64]MockFixture{42: {
				Chunks: []string{"done."},
				Tool:   &ToolCallSpec{Name: "taste_context.read", Arguments: json.RawMessage(`{"context_ref":"ctx_test_1"}`)},
			}})
			app, err := NewServer(DefaultConfig(), testToken, provider)
			if err != nil {
				t.Fatal(err)
			}
			defer app.Close()
			req := baseRequest(fmt.Sprintf("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db3%d", i))
			req.DeadlineMS, req.MaxOutputTokens = 25_000, 500
			running, _, apiErr := app.manager.start(req)
			if apiErr != nil {
				t.Fatal(apiErr)
			}
			defer running.cancelByCaller()
			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			call, ok, _ := running.next(ctx, 1) // event 0 is turn.started
			if !ok || call.Name != "tool.call" {
				t.Fatalf("no tool call: %+v", call)
			}
			result, err := json.Marshal(map[string]any{"facts": []any{map[string]any{"key": "recent_brews", "value": test.facts}}})
			if err != nil || len(result) < test.min {
				t.Fatalf("bad setup: %d bytes, %v", len(result), err)
			}
			body := requestBody(t, ToolResultRequest{ContractVersion: "1", CallID: call.Data["call_id"].(string), Result: result})
			request := httptest.NewRequest(http.MethodPost, "/v1/turns/"+req.TurnID+"/tool-results", body)
			request.Header.Set("Authorization", "Bearer "+testToken)
			request.Header.Set("Content-Type", "application/json")
			response := httptest.NewRecorder()
			app.Handler().ServeHTTP(response, request)
			if response.Code != test.want {
				t.Fatalf("status %d, want %d: %s", response.Code, test.want, response.Body)
			}
		})
	}
}

func TestUnknownToolIsRejected(t *testing.T) {
	err := validateTool(baseRequest("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db19"), "shell.exec", json.RawMessage(`{"command":"whoami"}`))
	var apiErr *apiError
	if !errorsAs(err, &apiErr) || apiErr.Code != "tool_not_allowed" {
		t.Fatalf("unexpected tool validation result: %v", err)
	}
}

func errorsAs(err error, target any) bool {
	return errors.As(err, target)
}

func TestHealthEndpointsAreUnauthenticated(t *testing.T) {
	h := newHarness(t, DefaultConfig(), NewMockProvider(1, nil))
	for _, test := range []struct {
		path string
		want string
	}{
		{"/health/live", `"status":"alive"`},
		{"/health/ready", `"status":"ready"`},
	} {
		resp, err := h.client.Get(h.http.URL + test.path)
		if err != nil {
			t.Fatal(err)
		}
		body, _ := io.ReadAll(resp.Body)
		_ = resp.Body.Close()
		if resp.StatusCode != http.StatusOK || !strings.Contains(string(body), test.want) {
			t.Fatalf("%s: status=%d body=%s", test.path, resp.StatusCode, body)
		}
	}
}

func TestToolArgumentScopeValidation(t *testing.T) {
	req := baseRequest("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db20")
	for _, args := range []string{`{"context_ref":"foreign"}`, `{"context_ref":"ctx_test_1","extra":true}`} {
		if err := validateTool(req, "taste_context.read", json.RawMessage(args)); err == nil {
			t.Fatalf("invalid tool arguments accepted: %s", args)
		}
	}
	if err := validateTool(req, "coffee_context.read", json.RawMessage(`{"coffee_id":43}`)); err == nil {
		t.Fatal("cross-coffee tool access accepted")
	}
}

type repeatedToolProvider struct{}

func (repeatedToolProvider) Generate(ctx context.Context, req TurnRequest, _ func(string) error, callTool ToolInvoker) (Generation, error) {
	args, _ := json.Marshal(map[string]int64{"coffee_id": req.CoffeeID})
	for range 4 {
		if _, err := callTool(ctx, "coffee_context.read", args); err != nil {
			return Generation{}, err
		}
	}
	return Generation{Answer: "unreachable"}, nil
}

func TestMaximumToolCallsPerTurn(t *testing.T) {
	h := newHarness(t, DefaultConfig(), repeatedToolProvider{})
	resp, reader := h.start(t, baseRequest("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db22"))
	defer resp.Body.Close()
	calls := 0
	for {
		event := readEvent(t, reader)
		switch event.Name {
		case "tool.call":
			calls++
			body := ToolResultRequest{ContractVersion: "1", CallID: event.Data["call_id"].(string), Result: json.RawMessage(`{"facts":[]}`)}
			result := doAuthorized(t, h, http.MethodPost, "/v1/turns/0194d2c6-7f8b-7a1a-8d07-6e20d4b9db22/tool-results", requestBody(t, body))
			_ = result.Body.Close()
			if result.StatusCode != http.StatusAccepted {
				t.Fatalf("tool result status %d", result.StatusCode)
			}
		case "turn.error":
			apiErr := event.Data["error"].(map[string]any)
			if apiErr["code"] != "tool_not_allowed" || calls != maxToolsPerTurn {
				t.Fatalf("unexpected tool limit result, calls=%d error=%v", calls, apiErr)
			}
			return
		case "turn.completed", "turn.cancelled":
			t.Fatalf("unexpected terminal event %s after %d calls", event.Name, calls)
		}
	}
}

func TestToolWaitHasFiveSecondBudget(t *testing.T) {
	provider := NewMockProvider(1, map[int64]MockFixture{
		42: {
			Tool: &ToolCallSpec{Name: "taste_context.read", Arguments: json.RawMessage(`{"context_ref":"ctx_test_1"}`)},
		},
	})
	h := newHarness(t, DefaultConfig(), provider)
	started := time.Now()
	resp, reader := h.start(t, baseRequest("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db23"))
	defer resp.Body.Close()
	_ = readEvent(t, reader)
	toolEvent := readEvent(t, reader)
	if toolEvent.Name != "tool.call" {
		t.Fatalf("expected tool.call, got %s", toolEvent.Name)
	}
	terminal := readEvent(t, reader)
	if terminal.Name != "turn.error" || terminal.Data["error"].(map[string]any)["code"] != "deadline_exceeded" {
		t.Fatalf("unexpected per-tool timeout event: %+v", terminal)
	}
	if elapsed := time.Since(started); elapsed < 4*time.Second || elapsed > 6*time.Second {
		t.Fatalf("tool wait lasted %s, want approximately 5s", elapsed)
	}
	late := ToolResultRequest{ContractVersion: "1", CallID: toolEvent.Data["call_id"].(string), Result: json.RawMessage(`{"facts":[]}`)}
	lateResponse := doAuthorized(t, h, http.MethodPost, "/v1/turns/0194d2c6-7f8b-7a1a-8d07-6e20d4b9db23/tool-results", requestBody(t, late))
	defer lateResponse.Body.Close()
	if lateResponse.StatusCode != http.StatusNotFound {
		t.Fatalf("expired tool result status %d", lateResponse.StatusCode)
	}
}

func TestTurnCancellationFromClientDisconnect(t *testing.T) {
	cfg := DefaultConfig()
	provider := NewMockProvider(1, map[int64]MockFixture{42: {WaitForCancel: true}})
	h := newHarness(t, cfg, provider)
	ctx, cancel := context.WithCancel(context.Background())
	reqBody, _ := json.Marshal(baseRequest("0194d2c6-7f8b-7a1a-8d07-6e20d4b9db21"))
	req, _ := http.NewRequestWithContext(ctx, http.MethodPost, h.http.URL+"/v1/turns", bytes.NewReader(reqBody))
	req.Header.Set("Authorization", "Bearer "+h.token)
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "text/event-stream")
	resp, err := h.client.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	reader := bufio.NewReader(resp.Body)
	_ = readEvent(t, reader)
	cancel()
	_ = resp.Body.Close()
	deadline := time.Now().Add(2 * time.Second)
	for provider.Runs() == 0 && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	if provider.Runs() != 1 {
		t.Fatalf("provider run count = %d", provider.Runs())
	}
	deadline = time.Now().Add(2 * time.Second)
	for {
		h.app.manager.mu.Lock()
		active := h.app.manager.active
		h.app.manager.mu.Unlock()
		if active == 0 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("client disconnect did not release the active turn")
		}
		time.Sleep(time.Millisecond)
	}
}
