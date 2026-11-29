package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/signal"
	"runtime"
	"strings"
	"syscall"
	"time"
)

const maxFrameBytes = 64 << 10
const protocolVersion = 1

type Request struct {
	Version int             `json:"version"`
	ID      string          `json:"id"`
	Type    string          `json:"type"`
	Payload json.RawMessage `json:"payload,omitempty"`
}

type ProtocolError struct {
	Code    string `json:"code"`
	Message string `json:"message"`
}

type Response struct {
	Version int            `json:"version"`
	ID      string         `json:"id"`
	Status  string         `json:"status"`
	Payload any            `json:"payload,omitempty"`
	Error   *ProtocolError `json:"error,omitempty"`
}

func serve(ctx context.Context, input io.Reader, output io.Writer, cfg Config) error {
	if runtime.GOOS != "windows" {
		parent := ctx
		var stop context.CancelFunc
		ctx, stop = signal.NotifyContext(parent, os.Interrupt, syscall.SIGTERM)
		defer stop()
	}
	scanner := bufio.NewScanner(input)
	scanner.Buffer(make([]byte, 4096), maxFrameBytes)
	enc := json.NewEncoder(output)
	enc.SetEscapeHTML(true)
	sup := NewSupervisor(cfg)
	defer sup.Close()
	seen := make(map[string]struct{})
	for {
		if !scanner.Scan() {
			err := scanner.Err()
			if err == nil {
				return nil
			}
			if ctx.Err() != nil {
				return nil
			}
			if strings.Contains(err.Error(), "token too long") || strings.Contains(err.Error(), "maximum allowed size") {
				if e := enc.Encode(errorResponse("", "message_too_large", fmt.Sprintf("frame exceeds %d bytes", maxFrameBytes))); e != nil {
					return e
				}
				return nil
			}
			if errors.Is(err, os.ErrClosed) {
				return nil
			}
			return err
		}
		line := scanner.Bytes()
		var req Request
		dec := json.NewDecoder(strings.NewReader(string(line)))
		dec.DisallowUnknownFields()
		if err := dec.Decode(&req); err != nil {
			code := "invalid_json"
			if !strings.HasPrefix(err.Error(), "invalid character") && !strings.Contains(err.Error(), "unexpected EOF") {
				code = "invalid_payload"
			}
			if e := enc.Encode(errorResponse("", code, "request must be one JSON object with known fields")); e != nil {
				return e
			}
			continue
		}
		var extra any
		if err := dec.Decode(&extra); err != io.EOF {
			if e := enc.Encode(errorResponse(req.ID, "invalid_json", "request must contain exactly one JSON object")); e != nil {
				return e
			}
			continue
		}
		if req.ID == "" || len(req.ID) > 128 || strings.ContainsAny(req.ID, "\r\n\x00") {
			if e := enc.Encode(errorResponse(req.ID, "invalid_id", "id must contain 1 to 128 safe characters")); e != nil {
				return e
			}
			continue
		}
		if _, ok := seen[req.ID]; ok {
			if e := enc.Encode(errorResponse(req.ID, "duplicate_id", "request id already used")); e != nil {
				return e
			}
			continue
		}
		seen[req.ID] = struct{}{}
		if len(seen) > 4096 {
			seen = map[string]struct{}{req.ID: {}}
		}
		response := handle(ctx, sup, req, cfg)
		if err := enc.Encode(response); err != nil {
			sup.Close()
			return err
		}
		if req.Type == "shutdown" {
			sup.Close()
			break
		}
	}
	return nil
}

func handle(parent context.Context, sup *Supervisor, req Request, cfg Config) Response {
	if req.Version != protocolVersion {
		return errorResponse(req.ID, "unsupported_version", "supported protocol version is 1")
	}
	ctx, cancel := context.WithTimeout(parent, 5*time.Second)
	defer cancel()
	var payload any
	switch req.Type {
	case "hello":
		payload = map[string]any{"supported_versions": []int{protocolVersion}, "selected_version": protocolVersion}
	case "health":
		payload = map[string]any{"status": "ok", "supervisor": sup.Status()}
	case "hardware":
		payload = DetectHardware()
	case "resource.snapshot":
		payload = Snapshot(sup)
	case "worker.capacity":
		payload = sup.Governor().Capacity()
	case "resource.configure":
		var next Config
		if err := decodePayload(req.Payload, &next); err != nil {
			return errorResponse(req.ID, "invalid_payload", err.Error())
		}
		if err := sup.Governor().Configure(next); err != nil {
			return errorResponse(req.ID, "invalid_configuration", err.Error())
		}
		payload = sup.Governor().Config()
	case "task.start":
		var task TaskRequest
		if err := decodePayload(req.Payload, &task); err != nil {
			return errorResponse(req.ID, "invalid_payload", err.Error())
		}
		if err := sup.Start(ctx, task); err != nil {
			return errorResponse(req.ID, "task_rejected", err.Error())
		}
		payload = map[string]any{"task_id": task.ID, "accepted": true}
	case "task.cancel":
		var task TaskCancel
		if err := decodePayload(req.Payload, &task); err != nil {
			return errorResponse(req.ID, "invalid_payload", err.Error())
		}
		if !sup.Cancel(task.ID) {
			return errorResponse(req.ID, "task_not_found", "task is not active")
		}
		payload = map[string]any{"task_id": task.ID, "cancelled": true}
	case "task.status":
		var task TaskCancel
		if err := decodePayload(req.Payload, &task); err != nil {
			return errorResponse(req.ID, "invalid_payload", err.Error())
		}
		result, ok := sup.Result(task.ID)
		if !ok {
			return errorResponse(req.ID, "task_not_found", "task has no active or retained result")
		}
		payload = result
	case "shutdown":
		payload = map[string]any{"stopping": true}
	default:
		return errorResponse(req.ID, "unknown_type", "unsupported message type")
	}
	return Response{Version: protocolVersion, ID: req.ID, Status: "ok", Payload: payload}
}

func decodePayload(raw json.RawMessage, out any) error {
	if len(raw) == 0 {
		return errors.New("payload is required")
	}
	d := json.NewDecoder(strings.NewReader(string(raw)))
	d.DisallowUnknownFields()
	if err := d.Decode(out); err != nil {
		return err
	}
	var extra any
	if err := d.Decode(&extra); err != io.EOF {
		return errors.New("payload must contain exactly one JSON value")
	}
	return nil
}

func errorResponse(id, code, message string) Response {
	return Response{Version: protocolVersion, ID: id, Status: "error", Error: &ProtocolError{Code: code, Message: message}}
}
