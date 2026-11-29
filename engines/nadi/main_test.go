package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"strings"
	"testing"
	"time"
)

func TestProtocolHealthResponseIsVersionedAndCorrelated(t *testing.T) {
	input := `{"version":1,"id":"health-1","type":"health"}` + "\n"
	var out strings.Builder
	if err := serve(context.Background(), strings.NewReader(input), &out, testConfig()); err != nil {
		t.Fatal(err)
	}
	var got Response
	if err := decodeOne(out.String(), &got); err != nil {
		t.Fatal(err)
	}
	if got.ID != "health-1" || got.Version != 1 || got.Status != "ok" {
		t.Fatalf("unexpected response: %+v", got)
	}
}

func TestProtocolContextCancellationStopsIdleInput(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	reader, writer := io.Pipe()
	done := make(chan error, 1)
	go func() { done <- serve(ctx, reader, io.Discard, testConfig()) }()
	cancel()
	_ = writer.Close()
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("serve did not stop after cancellation")
	}
}

func decodeOne(data string, out any) error {
	dec := json.NewDecoder(strings.NewReader(data))
	if err := dec.Decode(out); err != nil {
		return err
	}
	var extra any
	if err := dec.Decode(&extra); !errors.Is(err, io.EOF) {
		return errors.New("expected exactly one response")
	}
	return nil
}

func TestProtocolInvalidJSONReturnsError(t *testing.T) {
	var out strings.Builder
	if err := serve(context.Background(), strings.NewReader("{broken}\n"), &out, testConfig()); err != nil {
		t.Fatal(err)
	}
	var got Response
	if err := decodeOne(out.String(), &got); err != nil {
		t.Fatal(err)
	}
	if got.Status != "error" || got.Error.Code != "invalid_json" {
		t.Fatalf("unexpected response: %+v", got)
	}
}

func TestProtocolBrokenOutputPipeReturnsErrorAndStops(t *testing.T) {
	r, w := io.Pipe()
	_ = r.Close()
	err := serve(context.Background(), strings.NewReader(`{"version":1,"id":"pipe","type":"health"}`+"\n"), w, testConfig())
	if err == nil {
		t.Fatal("broken output pipe was not propagated")
	}
}
