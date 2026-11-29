package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"runtime"
	"sync"
	"time"
)

type TaskRequest struct {
	ID         string `json:"id"`
	Iterations int    `json:"iterations"`
}

type TaskCancel struct {
	ID string `json:"id"`
}

type taskProcess struct {
	cancel context.CancelFunc
	cmd    *exec.Cmd
}
type TaskResult struct {
	State    string `json:"state"`
	Error    string `json:"error,omitempty"`
	ExitCode int    `json:"exit_code,omitempty"`
}

type Supervisor struct {
	mu          sync.Mutex
	closed      bool
	active      map[string]taskProcess
	results     map[string]TaskResult
	governor    *Governor
	wg          sync.WaitGroup
	command     func(context.Context, TaskRequest) *exec.Cmd
	taskTimeout time.Duration
}

func NewSupervisor(cfg Config) *Supervisor {
	if cfg.MaxWorkers < 1 {
		cfg = defaultConfig()
	}
	return &Supervisor{active: make(map[string]taskProcess), results: make(map[string]TaskResult), governor: NewGovernor(cfg), taskTimeout: 30 * time.Second}
}

func (s *Supervisor) Start(requestCtx context.Context, task TaskRequest) error {
	if err := requestCtx.Err(); err != nil {
		return err
	}
	if task.ID == "" || len(task.ID) > 128 {
		return errors.New("task id must contain 1 to 128 characters")
	}
	if task.Iterations < 1 || task.Iterations > 100_000_000 {
		return errors.New("iterations must be 1..100000000")
	}
	s.mu.Lock()
	if err := requestCtx.Err(); err != nil {
		s.mu.Unlock()
		return err
	}
	if s.closed {
		s.mu.Unlock()
		return errors.New("supervisor is shutting down")
	}
	if !s.governor.Capacity().Accepting {
		s.mu.Unlock()
		return errors.New("worker capacity full")
	}
	if _, ok := s.active[task.ID]; ok {
		s.mu.Unlock()
		return errors.New("task already active")
	}
	if _, ok := s.results[task.ID]; ok {
		s.mu.Unlock()
		return errors.New("task id already used")
	}
	ctx, cancel := context.WithTimeout(context.Background(), s.taskTimeout)
	command := s.command
	if command == nil {
		command = func(ctx context.Context, task TaskRequest) *exec.Cmd {
			return exec.CommandContext(ctx, os.Args[0], "worker", fmt.Sprint(task.Iterations))
		}
	}
	cmd := command(ctx, task)
	configureProcess(cmd)
	cmd.Stdout = os.Stderr
	cmd.Stderr = os.Stderr
	s.active[task.ID] = taskProcess{cancel: cancel, cmd: cmd}
	s.governor.SetActive(len(s.active))
	s.wg.Add(1)
	s.mu.Unlock()
	go func() {
		defer s.wg.Done()
		err := cmd.Run()
		cleanupProcess(cmd)
		contextErr := ctx.Err()
		cancel()
		s.mu.Lock()
		delete(s.active, task.ID)
		if contextErr != nil {
			s.results[task.ID] = TaskResult{State: "cancelled_or_timed_out", Error: contextErr.Error()}
		} else if err != nil {
			s.results[task.ID] = TaskResult{State: "failed", Error: err.Error(), ExitCode: exitCode(err)}
			logDiagnostic("worker exited", map[string]any{"task_id": task.ID, "error": err.Error()})
		} else {
			s.results[task.ID] = TaskResult{State: "process_exited", ExitCode: 0}
		}
		if len(s.results) > 4096 {
			for id := range s.results {
				delete(s.results, id)
				break
			}
		}
		s.governor.SetActive(len(s.active))
		s.mu.Unlock()
	}()
	return nil
}

func exitCode(err error) int {
	var ee *exec.ExitError
	if errors.As(err, &ee) {
		return ee.ExitCode()
	}
	return -1
}

func (s *Supervisor) Cancel(id string) bool {
	s.mu.Lock()
	proc, ok := s.active[id]
	s.mu.Unlock()
	if ok {
		proc.cancel()
	}
	return ok
}

func (s *Supervisor) Result(id string) (TaskResult, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := s.active[id]; ok {
		return TaskResult{State: "running"}, true
	}
	r, ok := s.results[id]
	return r, ok
}

func (s *Supervisor) Close() {
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		return
	}
	s.closed = true
	for _, p := range s.active {
		p.cancel()
	}
	s.mu.Unlock()
	done := make(chan struct{})
	go func() { s.wg.Wait(); close(done) }()
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		s.mu.Lock()
		for _, p := range s.active {
			p.cancel()
		}
		s.mu.Unlock()
		<-done
	}
}

func (s *Supervisor) Status() map[string]any {
	s.mu.Lock()
	defer s.mu.Unlock()
	return map[string]any{"closed": s.closed, "workers": len(s.active), "go_version": runtime.Version()}
}

func syntheticWorker(iterations int) {
	fmt.Fprintf(os.Stdout, "%d\n", syntheticWork(iterations))
}

func syntheticWork(iterations int) uint64 {
	var n uint64
	for i := 0; i < iterations; i++ {
		n += uint64(i)
	}
	return n
}
