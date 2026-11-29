package main

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"os"
	"os/signal"
	"strconv"
	"syscall"
)

func main() {
	log.SetOutput(os.Stderr)
	log.SetFlags(log.Ldate | log.Ltime | log.LUTC | log.Lmicroseconds)
	if len(os.Args) > 1 && os.Args[1] == "worker" {
		if len(os.Args) != 3 {
			fmt.Fprintln(os.Stderr, "worker requires fixed iteration argument")
			os.Exit(2)
		}
		n, err := strconv.Atoi(os.Args[2])
		if err != nil || n < 1 || n > 100_000_000 {
			fmt.Fprintln(os.Stderr, "invalid worker iteration count")
			os.Exit(2)
		}
		syntheticWorker(n)
		return
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	go func() { <-ctx.Done(); _ = os.Stdin.Close() }()
	if err := serve(ctx, os.Stdin, os.Stdout, defaultConfig()); err != nil {
		log.Printf("protocol stopped: %v", err)
		os.Exit(1)
	}
}

func defaultConfig() Config {
	return Config{Profile: ProfileBalanced, MaxWorkers: 2, QueueCapacity: 0, CPUTargetPercent: 70, RustThreads: 1}
}

func Snapshot(s *Supervisor) map[string]any {
	h := DetectHardware()
	return map[string]any{"hardware": h, "worker_capacity": s.Governor().Capacity(), "recommendations": s.Governor().Recommendations(), "supervisor": s.Status(), "adjustment_reason": s.Governor().Capacity().Reason}
}

func logDiagnostic(message string, fields map[string]any) {
	entry := map[string]any{"level": "info", "message": message, "fields": fields}
	if err := json.NewEncoder(os.Stderr).Encode(entry); err != nil {
		log.Printf("%s: %v", message, err)
	}
}
