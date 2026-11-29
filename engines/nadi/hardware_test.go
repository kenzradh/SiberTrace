package main

import "testing"

func TestHardwareSnapshotHasExplicitAvailabilityAndHostIdentity(t *testing.T) {
	h := DetectHardware()
	if h.OS == "" || h.Architecture == "" || h.LogicalCores < 1 {
		t.Fatalf("missing host facts: %+v", h)
	}
	if h.RAMTotal.Available && h.RAMTotal.Value == 0 {
		t.Fatalf("available RAM cannot be zero: %+v", h.RAMTotal)
	}
	if h.ProcessMemory.Available && h.ProcessMemory.Value == 0 {
		t.Fatalf("available process memory cannot be zero: %+v", h.ProcessMemory)
	}
}
