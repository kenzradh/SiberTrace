package main

import (
	"context"
	"io"
	"os/exec"
	"strings"
	"testing"
	"time"
)

func BenchmarkHealthProtocol(b *testing.B) {
	for i := 0; i < b.N; i++ {
		in := strings.NewReader(`{"version":1,"id":"b1","type":"health"}` + "\n")
		if err := serve(context.Background(), in, io.Discard, testConfig()); err != nil {
			b.Fatal(err)
		}
	}
}

func BenchmarkSyntheticWorker(b *testing.B) {
	for i := 0; i < b.N; i++ {
		_ = syntheticWork(10000)
	}
}

func BenchmarkCommandOverhead(b *testing.B) {
	for i := 0; i < b.N; i++ {
		if err := exec.Command("true").Run(); err != nil {
			b.Fatal(err)
		}
	}
}

func BenchmarkGovernorCapacity(b *testing.B) {
	g := NewGovernor(testConfig())
	for i := 0; i < b.N; i++ {
		_ = g.Capacity()
	}
}

func BenchmarkHardwareSnapshot(b *testing.B) {
	for i := 0; i < b.N; i++ {
		_ = DetectHardware()
		_ = time.Now()
	}
}
