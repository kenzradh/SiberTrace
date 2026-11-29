package main

import "testing"

func TestGovernorBackpressureAtCapacity(t *testing.T) {
	g := NewGovernor(testConfig())
	g.SetActive(2)
	if got := g.Capacity().Accepting; got {
		t.Fatal("capacity should be saturated")
	}
}

func TestUnavailableIsNotMeasuredZero(t *testing.T) {
	for _, source := range []string{"unsupported", "sensor missing"} {
		v := unavailable(source)
		if v.Available || v.Value != 0 {
			t.Fatalf("expected unavailable source %q: %+v", source, v)
		}
		if source == "unsupported" && v.State != "unsupported" {
			t.Fatalf("unsupported state lost: %+v", v)
		}
		if source != "unsupported" && v.State != "unavailable" {
			t.Fatalf("unavailable state lost: %+v", v)
		}
	}
	if v := measured(0, "counter"); !v.Available || v.Value != 0 || v.State != "available" {
		t.Fatalf("measured zero conflated with unavailable: %+v", v)
	}
}

func TestGovernorRejectsInvalidConfiguration(t *testing.T) {
	g := NewGovernor(testConfig())
	if err := g.Configure(Config{MaxWorkers: -1, QueueCapacity: 2, Profile: ProfileCustom}); err == nil {
		t.Fatal("negative worker limit accepted")
	}
}

func TestGovernorReportsQueueDisabledRatherThanImplyingCapacity(t *testing.T) {
	c := NewGovernor(testConfig()).Capacity()
	if c.QueueCapacity != 0 || c.Queued != 0 {
		t.Fatalf("prototype has no pending queue: %+v", c)
	}
}

func TestGovernorRejectsNonzeroQueueUntilBufferExists(t *testing.T) {
	if err := NewGovernor(testConfig()).Configure(Config{Profile: ProfileCustom, MaxWorkers: 2, QueueCapacity: 1}); err == nil {
		t.Fatal("configuration claims a queue the prototype does not implement")
	}
}
