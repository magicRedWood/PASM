package main

import (
	"fmt"
	"os"
	"path/filepath"

	"pasm/internal/pasm"
)

func main() {
	if len(os.Args) < 2 {
		usage()
		os.Exit(1)
	}
	switch os.Args[1] {
	case "check":
		checkCmd(os.Args[2:])
	case "link":
		linkCmd(os.Args[2:])
	default:
		usage()
		os.Exit(1)
	}
}

func usage() {
	fmt.Fprintln(os.Stderr, "usage: cc check <file.pasm>...")
	fmt.Fprintln(os.Stderr, "       cc link <main.pasm> <lib.pasm>... -o <out.pasm>")
}

func checkCmd(args []string) {
	if len(args) < 1 {
		fmt.Fprintln(os.Stderr, "usage: cc check <file.pasm>...")
		os.Exit(1)
	}
	var specs, impls []*pasm.Program
	for _, f := range args {
		src, err := os.ReadFile(f)
		if err != nil {
			fmt.Fprintf(os.Stderr, "%s: %v\n", f, err)
			os.Exit(1)
		}
		prog, _, err := pasm.Compile(string(src))
		if err != nil {
			fmt.Fprintf(os.Stderr, "%s: %v\n", f, err)
			os.Exit(1)
		}
		if prog.Spec {
			specs = append(specs, prog)
		} else {
			impls = append(impls, prog)
		}
		fmt.Printf("%s: ok\n", f)
	}
	for _, sp := range specs {
		if err := pasm.CheckSpecImpl(sp, impls...); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
	}
}

func linkCmd(args []string) {
	// 配置模式：cc link -f <PASMfile>
	if len(args) >= 2 && args[0] == "-f" {
		linkFromConfig(args[1])
		return
	}
	// 简单宏合并：cc link <main.pasm> <lib.pasm>... -o <out.pasm>
	out := "merged.pasm"
	var files []string
	for i := 0; i < len(args); i++ {
		if args[i] == "-o" {
			if i+1 >= len(args) {
				fmt.Fprintln(os.Stderr, "-o 需要输出文件名")
				os.Exit(1)
			}
			out = args[i+1]
			i++
		} else {
			files = append(files, args[i])
		}
	}
	if len(files) < 1 {
		fmt.Fprintln(os.Stderr, "usage: cc link <main.pasm> <lib.pasm>... -o <out.pasm>")
		fmt.Fprintln(os.Stderr, "       cc link -f <PASMfile>")
		os.Exit(1)
	}

	var progs []*pasm.Program
	for _, f := range files {
		progs = append(progs, compileFile(f))
	}
	merged, err := pasm.MergePrograms(progs[0], progs[1:]...)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	writeOut(out, merged)
}

func linkFromConfig(cfgFile string) {
	src, err := os.ReadFile(cfgFile)
	if err != nil {
		fmt.Fprintf(os.Stderr, "%s: %v\n", cfgFile, err)
		os.Exit(1)
	}
	spec, err := pasm.ParseLinkConfig(string(src))
	if err != nil {
		fmt.Fprintf(os.Stderr, "%s: %v\n", cfgFile, err)
		os.Exit(1)
	}
	dir := filepath.Dir(cfgFile)
	resolve := func(p string) string {
		if filepath.IsAbs(p) {
			return p
		}
		return filepath.Join(dir, p)
	}
	main := compileFile(resolve(spec.Main))
	var mods []*pasm.Program
	for _, m := range spec.Modules {
		p := compileFile(resolve(m.File))
		pasm.OffsetProgram(p, m.TimeOffset, m.AddrOffset)
		mods = append(mods, p)
	}
	merged, err := pasm.MergePrograms(main, mods...)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	writeOut(resolve(spec.Output), merged)
}

func compileFile(f string) *pasm.Program {
	src, err := os.ReadFile(f)
	if err != nil {
		fmt.Fprintf(os.Stderr, "%s: %v\n", f, err)
		os.Exit(1)
	}
	prog, _, err := pasm.Compile(string(src))
	if err != nil {
		fmt.Fprintf(os.Stderr, "%s: %v\n", f, err)
		os.Exit(1)
	}
	return prog
}

func writeOut(out string, prog *pasm.Program) {
	merged := pasm.Unparse(prog)
	if err := os.WriteFile(out, []byte(merged), 0o644); err != nil {
		fmt.Fprintf(os.Stderr, "write %s: %v\n", out, err)
		os.Exit(1)
	}
	fmt.Printf("merged %d macro(s), %d stmt(s) -> %s\n", len(prog.Macros), len(prog.Stmts), out)
}
