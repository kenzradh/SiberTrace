package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"sync"
	"testing"
	"time"
)

func TestStartRejectsAlreadyCancelledRequestContext(t *testing.T) {
	s := NewSupervisor(testConfig())
	defer s.Close()
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := s.Start(ctx, TaskRequest{ID: "cancelled-request", Iterations: 1}); !errors.Is(err, context.Canceled) {
		t.Fatalf("Start error = %v, want context.Canceled", err)
	}
	if _, ok := s.Result("cancelled-request"); ok {
		t.Fatal("cancelled request created a task")
	}
}

func TestAcceptedTaskOutlivesRequestContext(t *testing.T) {
	s := testSupervisor(t, 10*time.Second)
	ctx, cancel := context.WithCancel(context.Background())
	if err := s.Start(ctx, TaskRequest{ID: "async-task", Iterations: 1}); err != nil {
		t.Fatal(err)
	}
	cancel()
	if result, ok := s.Result("async-task"); !ok || result.State != "running" {
		t.Fatalf("task did not retain task ownership after response: %+v, %v", result, ok)
	}
	if !s.Cancel("async-task") {
		t.Fatal("task-specific cancellation failed")
	}
	waitTaskState(t, s, "async-task", "cancelled_or_timed_out")
}

func TestConcurrentStartsRespectWorkerCapacity(t *testing.T) {
	s := testSupervisor(t, 10*time.Second)
	const requests = 8
	results := make(chan error, requests)
	var wg sync.WaitGroup
	for i := 0; i < requests; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			results <- s.Start(context.Background(), TaskRequest{ID: fmt.Sprintf("parallel-%d", i), Iterations: 1})
		}(i)
	}
	wg.Wait()
	close(results)
	accepted, rejected := 0, 0
	for err := range results {
		if err == nil {
			accepted++
		} else if err.Error() == "worker capacity full" {
			rejected++
		} else {
			t.Fatalf("unexpected start error: %v", err)
		}
	}
	if accepted != 2 || rejected != requests-2 {
		t.Fatalf("accepted=%d rejected=%d; want 2 and %d", accepted, rejected, requests-2)
	}
	s.Close()
	if got := s.Status()["workers"].(int); got != 0 {
		t.Fatalf("workers remain after shutdown: %d", got)
	}
}

func TestAdaptiveGovernorUsesHysteresisAndCooldown(t *testing.T) {
	c := testConfig()
	c.Profile = ProfileAdaptive
	g := NewGovernor(c)
	now := time.Now()
	g.ObservePressure(true, now)
	g.ObservePressure(true, now.Add(4*time.Second))
	if g.Config().MaxWorkers != 2 {
		t.Fatal("adjusted before hysteresis interval")
	}
	g.ObservePressure(true, now.Add(6*time.Second))
	if g.Config().MaxWorkers != 1 {
		t.Fatal("did not reduce after sustained pressure")
	}
}

func TestConfiguredProcessCancellationHasWaitBound(t *testing.T) {
	cmd := exec.Command("true")
	configureProcess(cmd)
	if cmd.WaitDelay <= 0 {
		t.Fatal("process wait is not bounded")
	}
}

func TestTaskCancellationReapsWorker(t *testing.T) {
	s := testSupervisor(t, 10*time.Second)
	if err := s.Start(context.Background(), TaskRequest{ID: "cancel-task", Iterations: 1}); err != nil {
		t.Fatal(err)
	}
	if !s.Cancel("cancel-task") {
		t.Fatal("active task not cancellable")
	}
	waitTaskState(t, s, "cancel-task", "cancelled_or_timed_out")
	if got := s.Status()["workers"].(int); got != 0 {
		t.Fatalf("worker remains active: %d", got)
	}
}

func TestSupervisorShutdownReapsWorkersWithinBound(t *testing.T) {
	s := testSupervisor(t, 10*time.Second)
	if err := s.Start(context.Background(), TaskRequest{ID: "shutdown-task", Iterations: 1}); err != nil {
		t.Fatal(err)
	}
	done := make(chan struct{})
	go func() { s.Close(); close(done) }()
	select {
	case <-done:
	case <-time.After(3 * time.Second):
		t.Fatal("shutdown exceeded bound")
	}
	if got := s.Status()["workers"].(int); got != 0 {
		t.Fatalf("worker remains active: %d", got)
	}
}

func TestChildTimeoutReapsWorker(t *testing.T) {
	s := testSupervisor(t, 30*time.Millisecond)
	if err := s.Start(context.Background(), TaskRequest{ID: "timeout-task", Iterations: 1}); err != nil {
		t.Fatal(err)
	}
	waitTaskState(t, s, "timeout-task", "cancelled_or_timed_out")
	if got := s.Status()["workers"].(int); got != 0 {
		t.Fatalf("timed-out worker remains active: %d", got)
	}
}

func TestSupervisorWorkerProcess(t *testing.T) {
	if os.Getenv("NADI_TEST_WORKER") != "1" {
		return
	}
	time.Sleep(30 * time.Second)
	os.Exit(0)
}

func testSupervisor(t *testing.T, timeout time.Duration) *Supervisor {
	t.Helper()
	s := NewSupervisor(testConfig())
	s.taskTimeout = timeout
	s.command = func(ctx context.Context, _ TaskRequest) *exec.Cmd {
		cmd := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestSupervisorWorkerProcess$")
		cmd.Env = append(os.Environ(), "NADI_TEST_WORKER=1")
		return cmd
	}
	t.Cleanup(s.Close)
	return s
}

func waitTaskState(t *testing.T, s *Supervisor, id, state string) {
	t.Helper()
	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		if result, ok := s.Result(id); ok && result.State == state {
			return
		}
		time.Sleep(time.Millisecond)
	}
	result, _ := s.Result(id)
	t.Fatalf("task result = %+v, want state %q", result, state)
}
