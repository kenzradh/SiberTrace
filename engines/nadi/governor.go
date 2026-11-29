package main

import (
	"errors"
	"fmt"
	"sync"
	"time"
)

type Profile string

const (
	ProfileEco      Profile = "ECO"
	ProfileBalanced Profile = "BALANCED"
	ProfileTurbo    Profile = "TURBO"
	ProfileAdaptive Profile = "ADAPTIVE"
	ProfileCustom   Profile = "CUSTOM"
)

type Config struct {
	Profile          Profile `json:"profile"`
	MaxWorkers       int     `json:"max_workers"`
	QueueCapacity    int     `json:"queue_capacity"`
	QueueEnabled     bool    `json:"queue_enabled"`
	CPUTargetPercent int     `json:"cpu_target_percent"`
	RAMBudgetBytes   uint64  `json:"ram_budget_bytes"`
	ChildMemoryBytes uint64  `json:"child_memory_bytes"`
	RustThreads      int     `json:"rust_threads"`
}

type Capacity struct {
	Limit         int    `json:"limit"`
	Active        int    `json:"active"`
	QueueCapacity int    `json:"queue_capacity"`
	Queued        int    `json:"queued"`
	Accepting     bool   `json:"accepting"`
	Reason        string `json:"reason"`
}

type Governor struct {
	mu            sync.Mutex
	cfg           Config
	active        int
	pressureSince time.Time
	clearSince    time.Time
	lastChange    time.Time
	adjustment    string
}

func NewGovernor(cfg Config) *Governor {
	g := &Governor{}
	if err := g.Configure(cfg); err != nil {
		g.cfg = defaultConfig()
	}
	return g
}

func (g *Governor) Configure(cfg Config) error {
	if cfg.MaxWorkers < 1 || cfg.MaxWorkers > 256 {
		return errors.New("max_workers must be 1..256")
	}
	if cfg.QueueCapacity < 0 || cfg.QueueCapacity > 4096 {
		return errors.New("queue_capacity must be 0..4096")
	}
	if cfg.QueueCapacity != 0 {
		return errors.New("pending queue is not implemented; queue_capacity must be 0")
	}
	if cfg.CPUTargetPercent < 0 || cfg.CPUTargetPercent > 100 {
		return errors.New("cpu_target_percent must be 0..100")
	}
	if cfg.RustThreads < 0 || cfg.RustThreads > 256 {
		return errors.New("rust_threads must be 0..256")
	}
	if cfg.Profile != ProfileCustom {
		workers := map[Profile]int{ProfileEco: 1, ProfileBalanced: 2, ProfileTurbo: 8, ProfileAdaptive: 2}
		if cfg.MaxWorkers != workers[cfg.Profile] {
			return fmt.Errorf("profile %s requires max_workers=%d", cfg.Profile, workers[cfg.Profile])
		}
	}
	switch cfg.Profile {
	case ProfileEco, ProfileBalanced, ProfileTurbo, ProfileAdaptive, ProfileCustom:
	default:
		return fmt.Errorf("unknown profile %q", cfg.Profile)
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	g.cfg = cfg
	g.adjustment = "configuration updated; soft target only"
	return nil
}

func (g *Governor) Config() Config  { g.mu.Lock(); defer g.mu.Unlock(); return g.cfg }
func (g *Governor) SetActive(n int) { g.mu.Lock(); defer g.mu.Unlock(); g.active = n }
func (g *Governor) Capacity() Capacity {
	g.mu.Lock()
	defer g.mu.Unlock()
	accepting := g.active < g.cfg.MaxWorkers
	return Capacity{Limit: g.cfg.MaxWorkers, Active: g.active, QueueCapacity: 0, Queued: 0,
		Accepting: accepting, Reason: g.adjustment}
}

func (g *Governor) ObservePressure(high bool, now time.Time) {
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.cfg.Profile != ProfileAdaptive {
		return
	}
	if g.lastChange.IsZero() {
		g.lastChange = now.Add(-time.Minute)
	}
	if high {
		g.clearSince = time.Time{}
		if g.pressureSince.IsZero() {
			g.pressureSince = now
			return
		}
		if now.Sub(g.pressureSince) >= 5*time.Second && now.Sub(g.lastChange) >= 10*time.Second && g.cfg.MaxWorkers > 1 {
			g.cfg.MaxWorkers--
			g.lastChange = now
			g.pressureSince = now
			g.adjustment = "sustained resource pressure; reduced local worker limit"
		}
		return
	}
	g.pressureSince = time.Time{}
	if g.clearSince.IsZero() {
		g.clearSince = now
		return
	}
	if now.Sub(g.clearSince) >= 20*time.Second && now.Sub(g.lastChange) >= 10*time.Second {
		if g.cfg.MaxWorkers < 256 {
			g.cfg.MaxWorkers++
			g.lastChange = now
			g.adjustment = "pressure cleared; increased local worker limit"
		}
		g.clearSince = now
	}
}

func (g *Governor) QueueDepth() int { return 0 }

func (g *Governor) Recommendations() map[string]int {
	g.mu.Lock()
	defer g.mu.Unlock()
	batch := 1
	if g.cfg.Profile == ProfileBalanced {
		batch = 8
	}
	if g.cfg.Profile == ProfileTurbo {
		batch = 32
	}
	return map[string]int{"batch_size": batch, "rust_threads": g.cfg.RustThreads}
}

func (s *Supervisor) Governor() *Governor { return s.governor }
