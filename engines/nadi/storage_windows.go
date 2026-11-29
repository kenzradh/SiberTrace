//go:build windows

package main

func storageAt(string) Measurement { return unavailable("unsupported") }
