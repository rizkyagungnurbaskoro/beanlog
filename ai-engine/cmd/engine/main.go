package main

import (
	"context"
	"errors"
	"flag"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/rizkyagungnurbaskoro/beanlog/ai-engine/internal/engine"
)

func main() {
	configPath := flag.String("config", "config.yaml", "path to the engine YAML configuration")
	flag.Parse()

	cfg, err := engine.LoadConfigFile(*configPath)
	if err != nil {
		slog.Error("load engine configuration", "error", err)
		os.Exit(1)
	}
	if cfg.Provider.ID != "mock" {
		slog.Error("only the deterministic mock provider is available in this milestone")
		os.Exit(1)
	}
	token := os.Getenv("ENGINE_SERVICE_TOKEN")
	app, err := engine.NewServer(cfg, token, engine.NewMockProvider(1, nil))
	if err != nil {
		slog.Error("initialize engine", "error", err)
		os.Exit(1)
	}

	httpServer := &http.Server{
		Addr:              cfg.Server.ListenAddr,
		Handler:           app.Handler(),
		ReadHeaderTimeout: 5 * time.Second,
		IdleTimeout:       30 * time.Second,
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	serveErr := make(chan error, 1)
	go func() { serveErr <- httpServer.ListenAndServe() }()
	slog.Info("AI engine ready", "address", cfg.Server.ListenAddr, "provider", "mock")

	select {
	case <-ctx.Done():
		app.Close()
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := httpServer.Shutdown(shutdownCtx); err != nil {
			slog.Error("shutdown HTTP server", "error", err)
			_ = httpServer.Close()
		}
	case err := <-serveErr:
		if !errors.Is(err, http.ErrServerClosed) {
			slog.Error("HTTP server stopped", "error", err)
			os.Exit(1)
		}
	}
}
