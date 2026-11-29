//go:build !windows

package main

import "syscall"

func storageAt(path string) Measurement {
	var stat syscall.Statfs_t
	if err := syscall.Statfs(path, &stat); err != nil {
		return unavailable("filesystem capacity unavailable")
	}
	return measured(stat.Bavail*uint64(stat.Bsize), "statfs working directory")
}
