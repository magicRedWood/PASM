package main

import (
	"fmt"
	"os"
	"sort"

	"pasm/internal/pasm"
)

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: emulator <file.pasm>")
		os.Exit(1)
	}
	src, err := os.ReadFile(os.Args[1])
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	_, instrs, err := pasm.Compile(string(src))
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	m, err := pasm.Run(instrs)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	fmt.Printf("halted. instructions=%d\n", m.Instructions)
	addrs := make([]int, 0, len(m.Mem))
	for a, v := range m.Mem {
		if v != 0 {
			addrs = append(addrs, a)
		}
	}
	sort.Ints(addrs)
	for _, a := range addrs {
		fmt.Printf("MB[%d] = 0x%02x\n", a, m.Mem[a])
	}
}
