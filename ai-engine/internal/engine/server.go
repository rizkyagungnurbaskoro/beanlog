package engine

import (
	"crypto/sha256"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mime"
	"net/http"
	"strings"
	"time"
)

const maxBodyBytes = 16 * 1024

// Tool results carry the account's history. The backend's largest one (10 brews and 10 tastings,
// each with 12 notes of 200 escaped characters) is about 600 KiB.
const maxToolResultBytes = 1 << 20

type apiError struct {
	Status    int
	Code      string
	Message   string
	Retryable bool
}

type errorBody struct {
	Error errorEnvelopeBody `json:"error"`
}

type errorEnvelopeBody struct {
	Code      string `json:"code"`
	Message   string `json:"message"`
	Retryable bool   `json:"retryable"`
	RequestID string `json:"request_id"`
}

func (e *apiError) Error() string { return e.Code }

func errInvalidRequest() *apiError {
	return &apiError{Status: http.StatusBadRequest, Code: "invalid_request", Message: "The request is invalid."}
}
func errBodyTooLarge() *apiError {
	return &apiError{Status: http.StatusRequestEntityTooLarge, Code: "invalid_request", Message: "The request body is too large."}
}
func errUnauthorized() *apiError {
	return &apiError{Status: http.StatusUnauthorized, Code: "unauthorized", Message: "Service authentication failed."}
}
func errTurnIDConflict() *apiError {
	return &apiError{Status: http.StatusConflict, Code: "turn_id_conflict", Message: "The turn ID was already used for a different request."}
}
func errContextUnavailable() *apiError {
	return &apiError{Status: http.StatusUnprocessableEntity, Code: "context_unavailable", Message: "The turn or context is unavailable."}
}
func errTurnNotFound() *apiError {
	return &apiError{Status: http.StatusNotFound, Code: "context_unavailable", Message: "The turn or context is unavailable."}
}
func errToolNotAllowed() *apiError {
	return &apiError{Status: http.StatusUnprocessableEntity, Code: "tool_not_allowed", Message: "The requested tool is not allowed."}
}
func errOverloaded() *apiError {
	return &apiError{Status: http.StatusTooManyRequests, Code: "overloaded", Message: "The engine is at capacity.", Retryable: true}
}
func errDeadline() *apiError {
	return &apiError{Status: http.StatusGatewayTimeout, Code: "deadline_exceeded", Message: "The turn exceeded its time limit.", Retryable: true}
}
func errProviderUnavailable() *apiError {
	return &apiError{Status: http.StatusServiceUnavailable, Code: "provider_unavailable", Message: "The configured provider is unavailable.", Retryable: true}
}
func errInternal() *apiError {
	return &apiError{Status: http.StatusInternalServerError, Code: "internal_error", Message: "The engine could not complete the turn."}
}
func errToolCallUnknown() *apiError {
	return &apiError{Status: http.StatusNotFound, Code: "context_unavailable", Message: "The tool call is unknown or expired."}
}
func errToolCallExpired() *apiError { return errToolCallUnknown() }

func errorEnvelope(err *apiError, requestID string) errorEnvelopeBody {
	if err == nil {
		err = errInternal()
	}
	return errorEnvelopeBody{Code: err.Code, Message: err.Message, Retryable: err.Retryable, RequestID: requestID}
}

type Server struct {
	cfg      Config
	token    [32]byte
	manager  *manager
	provider Provider
}

func NewServer(cfg Config, serviceToken string, provider Provider) (*Server, error) {
	if err := cfg.Validate(); err != nil {
		return nil, err
	}
	if strings.TrimSpace(serviceToken) == "" {
		return nil, errors.New("service bearer token is required")
	}
	if len(serviceToken) > 4096 {
		return nil, errors.New("service bearer token is too long")
	}
	if provider == nil {
		return nil, errors.New("provider is required")
	}
	return &Server{cfg: cfg, token: sha256.Sum256([]byte(serviceToken)), manager: newManager(cfg, provider), provider: provider}, nil
}

func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health/live", s.healthLive)
	mux.HandleFunc("GET /health/ready", s.healthReady)
	mux.HandleFunc("POST /v1/turns", s.startTurn)
	mux.HandleFunc("POST /v1/turns/{turn_id}/tool-results", s.submitToolResult)
	mux.HandleFunc("DELETE /v1/turns/{turn_id}", s.cancelTurn)
	return mux
}

func (s *Server) Close() {
	s.manager.mu.Lock()
	s.manager.serverClosing = true
	active := make([]*turn, 0, s.manager.active)
	for _, t := range s.manager.turns {
		t.mu.Lock()
		isActive := !t.terminal
		t.mu.Unlock()
		if isActive {
			active = append(active, t)
		}
	}
	s.manager.mu.Unlock()
	for _, t := range active {
		t.cancelByCaller()
	}
}

func (s *Server) healthLive(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "alive"})
}

func (s *Server) healthReady(w http.ResponseWriter, _ *http.Request) {
	if err := s.cfg.Validate(); err != nil || s.provider == nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"status": "not_ready"})
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"status": "ready"})
}

func (s *Server) startTurn(w http.ResponseWriter, r *http.Request) {
	if !s.authorized(r) {
		writeAPIError(w, errUnauthorized(), requestID())
		return
	}
	if !strings.Contains(r.Header.Get("Accept"), "text/event-stream") {
		writeAPIError(w, errInvalidRequest(), requestID())
		return
	}
	contentType, _, contentTypeErr := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if contentTypeErr != nil || contentType != "application/json" {
		writeAPIError(w, errInvalidRequest(), requestID())
		return
	}
	body := http.MaxBytesReader(w, r.Body, maxBodyBytes)
	defer body.Close()
	req, err := decodeTurnRequest(body)
	if err != nil {
		var maxErr *http.MaxBytesError
		if errors.As(err, &maxErr) {
			writeAPIError(w, errBodyTooLarge(), requestID())
			return
		}
		writeAPIError(w, errInvalidRequest(), requestID())
		return
	}
	t, _, apiErr := s.manager.start(req)
	if apiErr != nil {
		writeAPIError(w, apiErr, req.TurnID)
		return
	}
	w.Header().Set("Content-Type", "text/event-stream; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Accel-Buffering", "no")
	w.Header().Set("Connection", "keep-alive")
	w.WriteHeader(http.StatusOK)
	flusher, ok := w.(http.Flusher)
	if !ok {
		t.cancelByCaller()
		return
	}
	cursor := 0
	for {
		event, ok, heartbeat := t.next(r.Context(), cursor)
		if heartbeat {
			if _, err := io.WriteString(w, ": keep-alive\n\n"); err != nil {
				t.cancelByCaller()
				return
			}
			flusher.Flush()
			continue
		}
		if !ok {
			if r.Context().Err() != nil {
				t.cancelByCaller()
			}
			return
		}
		if err := writeSSE(w, event); err != nil {
			t.cancelByCaller()
			return
		}
		flusher.Flush()
		cursor++
	}
}

func (s *Server) submitToolResult(w http.ResponseWriter, r *http.Request) {
	if !s.authorized(r) {
		writeAPIError(w, errUnauthorized(), requestID())
		return
	}
	body := http.MaxBytesReader(w, r.Body, maxToolResultBytes)
	defer body.Close()
	req, err := decodeToolResult(body)
	if err != nil {
		writeAPIError(w, errInvalidRequest(), requestID())
		return
	}
	s.manager.mu.Lock()
	t := s.manager.turns[r.PathValue("turn_id")]
	s.manager.mu.Unlock()
	if t == nil {
		writeAPIError(w, errTurnNotFound(), requestID())
		return
	}
	if apiErr := t.submitToolResult(req.CallID, req.Result); apiErr != nil {
		writeAPIError(w, apiErr, t.id)
		return
	}
	writeJSON(w, http.StatusAccepted, map[string]bool{"accepted": true})
}

func (s *Server) cancelTurn(w http.ResponseWriter, r *http.Request) {
	if !s.authorized(r) {
		writeAPIError(w, errUnauthorized(), requestID())
		return
	}
	s.manager.mu.Lock()
	t := s.manager.turns[r.PathValue("turn_id")]
	s.manager.mu.Unlock()
	if t == nil {
		writeAPIError(w, errTurnNotFound(), requestID())
		return
	}
	if t.cancelByCaller() {
		writeJSON(w, http.StatusAccepted, map[string]bool{"cancellation_requested": true})
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *Server) authorized(r *http.Request) bool {
	const prefix = "Bearer "
	header := r.Header.Get("Authorization")
	if !strings.HasPrefix(header, prefix) {
		return false
	}
	provided := strings.TrimPrefix(header, prefix)
	if len(provided) > 4096 {
		return false
	}
	providedHash := sha256.Sum256([]byte(provided))
	return subtle.ConstantTimeCompare(s.token[:], providedHash[:]) == 1
}

func writeSSE(w io.Writer, event streamEvent) error {
	payload, err := json.Marshal(event.Data)
	if err != nil {
		return fmt.Errorf("encode SSE event: %w", err)
	}
	if _, err = fmt.Fprintf(w, "id: %d\nevent: %s\ndata: %s\n\n", event.Sequence, event.Name, payload); err != nil {
		return err
	}
	return nil
}

func writeAPIError(w http.ResponseWriter, apiErr *apiError, requestID string) {
	writeJSON(w, apiErr.Status, errorBody{Error: errorEnvelope(apiErr, requestID)})
}

func writeJSON(w http.ResponseWriter, status int, value any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(value)
}

func requestID() string {
	id, err := randomID("req_")
	if err != nil {
		return fmt.Sprintf("req_%d", time.Now().UnixNano())
	}
	return id
}

func sha256Sum(input []byte) [32]byte { return sha256.Sum256(input) }
