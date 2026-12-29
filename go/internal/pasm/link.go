package pasm

import (
	"fmt"
	"strconv"
	"strings"
)

// ModuleSpec 链接配置中的一个模块：文件 + 时间/地址偏移。
type ModuleSpec struct {
	File       string
	TimeOffset int
	AddrOffset int
}

// LinkSpec 链接配置（PASMfile）。
type LinkSpec struct {
	Main    string
	Output  string
	Modules []ModuleSpec
}

// ParseLinkConfig 解析 PASMfile 文本。
//
//	main = main.pasm
//	output = merged.pasm
//	[module lib1.pasm]
//	time_offset = 1500
//	addr_offset = 0x10000
func ParseLinkConfig(text string) (*LinkSpec, error) {
	spec := &LinkSpec{Output: "merged.pasm"}
	var cur *ModuleSpec
	for ln, raw := range strings.Split(text, "\n") {
		line := strings.TrimSpace(raw)
		if line == "" || strings.HasPrefix(line, ";") || strings.HasPrefix(line, "#") {
			continue
		}
		if strings.HasPrefix(line, "[") && strings.HasSuffix(line, "]") {
			file := strings.TrimSpace(line[1 : len(line)-1])
			if !strings.HasPrefix(file, "module") {
				return nil, fmt.Errorf("line %d: 未知节 %q", ln+1, line)
			}
			file = strings.TrimSpace(strings.TrimPrefix(file, "module"))
			spec.Modules = append(spec.Modules, ModuleSpec{File: file})
			cur = &spec.Modules[len(spec.Modules)-1]
			continue
		}
		eq := strings.IndexByte(line, '=')
		if eq < 0 {
			return nil, fmt.Errorf("line %d: 期望 key = value，got %q", ln+1, line)
		}
		key := strings.TrimSpace(line[:eq])
		val := strings.TrimSpace(line[eq+1:])
		switch key {
		case "main":
			spec.Main = val
		case "output":
			spec.Output = val
		case "time_offset":
			if cur == nil {
				return nil, fmt.Errorf("line %d: time_offset 需在 [module] 节内", ln+1)
			}
			n, err := parseOffset(val)
			if err != nil {
				return nil, fmt.Errorf("line %d: %v", ln+1, err)
			}
			cur.TimeOffset = n
		case "addr_offset":
			if cur == nil {
				return nil, fmt.Errorf("line %d: addr_offset 需在 [module] 节内", ln+1)
			}
			n, err := parseOffset(val)
			if err != nil {
				return nil, fmt.Errorf("line %d: %v", ln+1, err)
			}
			cur.AddrOffset = n
		default:
			return nil, fmt.Errorf("line %d: 未知键 %q", ln+1, key)
		}
	}
	if spec.Main == "" {
		return nil, fmt.Errorf("缺少 main = ... 声明")
	}
	return spec, nil
}

func parseOffset(s string) (int, error) {
	v, err := strconv.ParseInt(s, 0, 64)
	if err != nil {
		return 0, fmt.Errorf("非法整数 %q", s)
	}
	return int(v), nil
}

// OffsetProgram 把程序的地址（MB.start）与时间（TB.start）整体加偏移（原地修改）。
// 符号 MB（宏参数/私有区）不偏移——其地址在调用点/展开期分配。
func OffsetProgram(prog *Program, timeOffset, addrOffset int) {
	for _, s := range prog.Stmts {
		offsetStmt(s, timeOffset, addrOffset)
	}
	for _, m := range prog.Macros {
		for _, s := range m.Body {
			offsetStmt(s, timeOffset, addrOffset)
		}
	}
}

func offsetStmt(s *Stmt, to, ao int) {
	if s.TB != nil {
		s.TB.Start += to
	}
	for _, mb := range s.In {
		if !mb.IsSym {
			mb.Start += ao
		}
	}
	for _, mb := range s.Out {
		if !mb.IsSym {
			mb.Start += ao
		}
	}
}

// MergePrograms 合并 main 与若干 module（模块应已 OffsetProgram 偏移）。
// 顶层语句按 main → 各 module 顺序拼接；宏与标签合并并做重名冲突检测。
func MergePrograms(main *Program, mods ...*Program) (*Program, error) {
	out := &Program{
		FileAnnots: append([]Annotation{}, main.FileAnnots...),
		Spec:       main.Spec,
		NumCores:   main.NumCores,
		OrderAuto:  main.OrderAuto,
		Macros:     append([]*Macro{}, main.Macros...),
		Stmts:      append([]*Stmt{}, main.Stmts...),
		Labels:     map[string]int{},
	}
	for k, v := range main.Labels {
		out.Labels[k] = v
	}
	seenMacro := map[string]bool{}
	for _, m := range out.Macros {
		seenMacro[m.Name] = true
	}
	for _, mod := range mods {
		for _, m := range mod.Macros {
			if seenMacro[m.Name] {
				return nil, fmt.Errorf("宏 %q 重复定义", m.Name)
			}
			seenMacro[m.Name] = true
			out.Macros = append(out.Macros, m)
		}
		base := len(out.Stmts)
		for name, idx := range mod.Labels {
			if _, dup := out.Labels[name]; dup {
				return nil, fmt.Errorf("标签 %q 重复定义", name)
			}
			out.Labels[name] = base + idx
		}
		out.Stmts = append(out.Stmts, mod.Stmts...)
	}
	return out, nil
}
