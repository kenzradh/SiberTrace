package main

import (
	"os"
	"path/filepath"
	"runtime"
	"runtime/metrics"
	"strconv"
	"strings"
	"sync"
)

type Measurement struct {
	Value     uint64 `json:"value"`
	Available bool   `json:"available"`
	State     string `json:"state"`
	Source    string `json:"source,omitempty"`
}

type Hardware struct {
	OS               string      `json:"os"`
	Architecture     string      `json:"architecture"`
	LogicalCores     int         `json:"logical_cores"`
	PhysicalCores    Measurement `json:"physical_cores"`
	RAMTotal         Measurement `json:"ram_total_bytes"`
	RAMAvailable     Measurement `json:"ram_available_bytes"`
	CPUUsagePercent  Measurement `json:"cpu_usage_percent"`
	ProcessMemory    Measurement `json:"process_memory_bytes"`
	ProcessHeap      Measurement `json:"process_heap_bytes"`
	StorageAvailable Measurement `json:"storage_available_bytes"`
	SIMD             []string    `json:"simd_features"`
	GPU              Measurement `json:"gpu_count"`
	VRAM             Measurement `json:"vram_bytes"`
	Thermal          Measurement `json:"thermal_millicelsius"`
	RustAvailable    bool        `json:"rust_available"`
	GoAvailable      bool        `json:"go_available"`
}

func unavailable(source string) Measurement {
	state := "unavailable"
	if source == "unsupported" || source == "platform unsupported" {
		state = "unsupported"
	}
	return Measurement{Available: false, State: state, Source: source}
}
func measured(value uint64, source string) Measurement {
	return Measurement{Value: value, Available: true, State: "available", Source: source}
}

func DetectHardware() Hardware {
	h := Hardware{OS: runtime.GOOS, Architecture: runtime.GOARCH, LogicalCores: runtime.NumCPU(),
		PhysicalCores: unavailable("not detected"), RAMTotal: unavailable("not detected"), RAMAvailable: unavailable("not detected"),
		CPUUsagePercent: unavailable("requires sampling interval"), ProcessMemory: processMemory(), ProcessHeap: processHeap(),
		StorageAvailable: storageAvailable(), SIMD: []string{}, GPU: unavailable("unsupported"), VRAM: unavailable("unsupported"),
		Thermal: unavailable("unsupported"), GoAvailable: true}
	if runtime.GOOS == "linux" {
		detectLinux(&h)
		h.CPUUsagePercent = linuxCPUUsage()
	}
	return h
}

var cpuSample struct {
	sync.Mutex
	total, idle uint64
	sampled     bool
}

func linuxCPUUsage() Measurement {
	b, err := os.ReadFile("/proc/stat")
	if err != nil {
		return unavailable("/proc/stat unavailable")
	}
	line := strings.SplitN(string(b), "\n", 2)[0]
	fields := strings.Fields(line)
	if len(fields) < 5 {
		return unavailable("invalid /proc/stat")
	}
	var total, idle uint64
	for i, field := range fields[1:] {
		n, e := strconv.ParseUint(field, 10, 64)
		if e != nil {
			return unavailable("invalid CPU counters")
		}
		total += n
		if i == 3 || i == 4 {
			idle += n
		}
	}
	cpuSample.Lock()
	defer cpuSample.Unlock()
	previousTotal, previousIdle, hadSample := cpuSample.total, cpuSample.idle, cpuSample.sampled
	cpuSample.total, cpuSample.idle, cpuSample.sampled = total, idle, true
	if !hadSample || total <= previousTotal || idle < previousIdle {
		return unavailable("requires two CPU samples")
	}
	deltaTotal, deltaIdle := total-previousTotal, idle-previousIdle
	if deltaTotal == 0 || deltaIdle > deltaTotal {
		return unavailable("invalid CPU counter delta")
	}
	pct := uint64(100 * (deltaTotal - deltaIdle) / deltaTotal)
	return measured(pct, "/proc/stat delta since prior snapshot")
}

func storageAvailable() Measurement {
	path, err := filepath.Abs(".")
	if err != nil {
		return unavailable("working directory unavailable")
	}
	return storageAt(path)
}

func processHeap() Measurement {
	samples := []metrics.Sample{{Name: "/memory/classes/heap/objects:bytes"}}
	metrics.Read(samples)
	if samples[0].Value.Kind() != metrics.KindUint64 {
		return unavailable("runtime metric unsupported")
	}
	return measured(samples[0].Value.Uint64(), "runtime/metrics")
}

func processMemory() Measurement {
	if runtime.GOOS != "linux" {
		return unavailable("platform unsupported")
	}
	b, err := os.ReadFile("/proc/self/statm")
	if err != nil {
		return unavailable("/proc/self/statm unavailable")
	}
	fields := strings.Fields(string(b))
	if len(fields) < 2 {
		return unavailable("invalid /proc/self/statm")
	}
	pages, err := strconv.ParseUint(fields[1], 10, 64)
	if err != nil {
		return unavailable("invalid resident page count")
	}
	return measured(pages*uint64(os.Getpagesize()), "/proc/self/statm")
}

func detectLinux(h *Hardware) {
	b, err := os.ReadFile("/proc/meminfo")
	if err == nil {
		values := map[string]uint64{}
		for _, line := range strings.Split(string(b), "\n") {
			parts := strings.Fields(line)
			if len(parts) >= 2 {
				n, e := strconv.ParseUint(parts[1], 10, 64)
				if e == nil {
					values[strings.TrimSuffix(parts[0], ":")] = n * 1024
				}
			}
		}
		if v, ok := values["MemTotal"]; ok {
			h.RAMTotal = measured(v, "/proc/meminfo")
		}
		if v, ok := values["MemAvailable"]; ok {
			h.RAMAvailable = measured(v, "/proc/meminfo")
		}
	}
	if b, err = os.ReadFile("/proc/cpuinfo"); err == nil {
		cores := map[string]bool{}
		physical := ""
		core := ""
		for _, line := range strings.Split(string(b), "\n") {
			if strings.TrimSpace(line) == "" {
				if physical != "" && core != "" {
					cores[physical+":"+core] = true
				}
				physical = ""
				core = ""
				continue
			}
			p := strings.SplitN(line, ":", 2)
			if len(p) != 2 {
				continue
			}
			switch strings.TrimSpace(p[0]) {
			case "physical id":
				physical = strings.TrimSpace(p[1])
			case "core id":
				core = strings.TrimSpace(p[1])
			}
		}
		if physical != "" && core != "" {
			cores[physical+":"+core] = true
		}
		if len(cores) > 0 {
			h.PhysicalCores = measured(uint64(len(cores)), "/proc/cpuinfo")
		}
		for _, line := range strings.Split(string(b), "\n") {
			if strings.HasPrefix(line, "flags") || strings.HasPrefix(line, "Features") {
				p := strings.SplitN(line, ":", 2)
				if len(p) == 2 {
					all := strings.Fields(p[1])
					for _, f := range []string{"sse2", "sse4_1", "avx", "avx2", "avx512f", "neon", "asimd"} {
						for _, x := range all {
							if x == f {
								h.SIMD = append(h.SIMD, f)
								break
							}
						}
					}
				}
				break
			}
		}
	}
	if _, err = os.Stat("/usr/bin/rustc"); err == nil {
		h.RustAvailable = true
	}
}
