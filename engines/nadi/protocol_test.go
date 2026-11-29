package main

import (
	"bufio"
	"context"
	"encoding/json"
	"strings"
	"testing"
)

func TestProtocolRejectsUnsupportedVersion(t *testing.T) {
	input := `{"version":2,"id":"r1","type":"health"}` + "\n"
	var out strings.Builder
	if err := serve(context.Background(), strings.NewReader(input), &out, testConfig()); err != nil {
		t.Fatal(err)
	}
	var got Response
	if err := json.NewDecoder(bufio.NewReader(strings.NewReader(out.String()))).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got.Status != "error" || got.Error == nil || got.Error.Code != "unsupported_version" {
		t.Fatalf("unexpected response: %+v", got)
	}
}

func TestProtocolHandshakeNegotiatesVersionOne(t *testing.T) {
	input := `{"version":1,"id":"hello-1","type":"hello"}` + "\n"
	var out strings.Builder
	if err := serve(context.Background(), strings.NewReader(input), &out, testConfig()); err != nil {
		t.Fatal(err)
	}
	var got Response
	if err := json.NewDecoder(strings.NewReader(out.String())).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got.Status != "ok" || got.ID != "hello-1" {
		t.Fatalf("unexpected handshake: %+v", got)
	}
}

func TestProtocolUnsupportedMessageReturnsStructuredError(t *testing.T) {
	input := `{"version":1,"id":"unknown-1","type":"shell.exec"}` + "\n"
	var out strings.Builder
	if err := serve(context.Background(), strings.NewReader(input), &out, testConfig()); err != nil {
		t.Fatal(err)
	}
	var got Response
	if err := json.NewDecoder(strings.NewReader(out.String())).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got.Status != "error" || got.Error.Code != "unknown_type" || got.ID != "unknown-1" {
		t.Fatalf("unexpected rejection: %+v", got)
	}
}

func TestProtocolPartialFrameIsRejected(t *testing.T) {
	var out strings.Builder
	if err := serve(context.Background(), strings.NewReader(`{"version":1,"id":"partial","type":"health"`), &out, testConfig()); err != nil {
		t.Fatal(err)
	}
	var got Response
	if err := json.NewDecoder(strings.NewReader(out.String())).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got.Status != "error" || got.Error.Code != "invalid_json" {
		t.Fatalf("unexpected partial-frame result: %+v", got)
	}
}

func TestProtocolRejectsDuplicateRequestID(t *testing.T) {
	input := "{\"version\":1,\"id\":\"same\",\"type\":\"health\"}\n" +
		"{\"version\":1,\"id\":\"same\",\"type\":\"health\"}\n"
	var out strings.Builder
	if err := serve(context.Background(), strings.NewReader(input), &out, testConfig()); err != nil {
		t.Fatal(err)
	}
	dec := json.NewDecoder(strings.NewReader(out.String()))
	var first, second Response
	if err := dec.Decode(&first); err != nil {
		t.Fatal(err)
	}
	if err := dec.Decode(&second); err != nil {
		t.Fatal(err)
	}
	if first.Status != "ok" || second.Status != "error" || second.Error.Code != "duplicate_id" {
		t.Fatalf("unexpected responses: %+v %+v", first, second)
	}
}

func TestProtocolRejectsOversizedFrame(t *testing.T) {
	input := strings.Repeat("x", maxFrameBytes+1) + "\n"
	var out strings.Builder
	if err := serve(context.Background(), strings.NewReader(input), &out, testConfig()); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(out.String(), `"code":"message_too_large"`) {
		t.Fatalf("missing size error response: %s", out.String())
	}
}

func TestProtocolRejectsTrailingJSON(t *testing.T) {
	input := `{"version":1,"id":"r1","type":"health"} {"version":1,"id":"r2","type":"health"}` + "\n"
	var out strings.Builder
	if err := serve(context.Background(), strings.NewReader(input), &out, testConfig()); err != nil {
		t.Fatal(err)
	}
	var got Response
	if err := json.NewDecoder(strings.NewReader(out.String())).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got.Status != "error" || got.Error.Code != "invalid_json" {
		t.Fatalf("unexpected response: %+v", got)
	}
}

func TestProtocolRejectsUnknownRequestFields(t *testing.T) {
	input := `{"version":1,"id":"r1","type":"health","shell":"echo unsafe"}` + "\n"
	var out strings.Builder
	if err := serve(context.Background(), strings.NewReader(input), &out, testConfig()); err != nil {
		t.Fatal(err)
	}
	var got Response
	if err := json.NewDecoder(strings.NewReader(out.String())).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got.Status != "error" || got.Error.Code != "invalid_payload" {
		t.Fatalf("unexpected response: %+v", got)
	}
}

func TestProtocolRejectsOversizedFrameAndStopsInput(t *testing.T) {
	input := strings.Repeat("x", maxFrameBytes+1) + "\n" + `{"version":1,"id":"ok","type":"health"}` + "\n"
	var out strings.Builder
	if err := serve(context.Background(), strings.NewReader(input), &out, testConfig()); err != nil {
		t.Fatal(err)
	}
	var tooLarge Response
	if err := json.NewDecoder(strings.NewReader(out.String())).Decode(&tooLarge); err != nil {
		t.Fatal(err)
	}
	if tooLarge.Error == nil || tooLarge.Error.Code != "message_too_large" {
		t.Fatalf("unexpected response: %+v", tooLarge)
	}
	if strings.Contains(out.String(), `"id":"ok"`) {
		t.Fatalf("processed data after oversized frame: %s", out.String())
	}
}

func testConfig() Config { return Config{MaxWorkers: 2, QueueCapacity: 0, Profile: ProfileBalanced} }
