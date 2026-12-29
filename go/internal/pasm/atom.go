package pasm

import "strings"

// TypeWidth 返回标量类型的字节宽（BYTE/WORD/DWORD/QWORD/F32/F64/FLAG）。
func TypeWidth(t string) (int, bool) {
	switch t {
	case "BYTE":
		return 1, true
	case "WORD":
		return 2, true
	case "DWORD":
		return 4, true
	case "QWORD":
		return 8, true
	case "F32":
		return 4, true
	case "F64":
		return 8, true
	case "FLAG":
		return 1, true
	}
	return 0, false
}

// Slot 视图槽：名字 + 标量类型。
type Slot struct {
	Name string
	Type string
}

// Width 返回槽的字节宽。
func (s Slot) Width() int {
	w, _ := TypeWidth(s.Type)
	return w
}

// Atom 内置指令（@atom）原型。
type Atom struct {
	Name  string // 全名，如 "ADD.DWORD"、"ITOF.DWORD.F32"
	Base  string // 基础操作码，如 "ADD"、"ITOF"
	InW   []int  // 输入槽宽（字节）
	OutW  []int  // 输出槽宽（字节）
	Float bool   // 浮点语义
}

func (a *Atom) InWidth() int  { return sumW(a.InW) }
func (a *Atom) OutWidth() int { return sumW(a.OutW) }

func sumW(ws []int) int {
	s := 0
	for _, w := range ws {
		s += w
	}
	return s
}

// SumSlots 返回视图槽的总字节宽。
func SumSlots(slots []Slot) int {
	s := 0
	for _, sl := range slots {
		s += sl.Width()
	}
	return s
}

// builtinAtoms 语言预定义的内置指令原型表（§4.4）。
var builtinAtoms map[string]*Atom

func init() {
	builtinAtoms = map[string]*Atom{}
	intT := []struct {
		suffix string
		w      int
	}{{"BYTE", 1}, {"WORD", 2}, {"DWORD", 4}, {"QWORD", 8}}
	floatT := []struct {
		suffix string
		w      int
	}{{"F32", 4}, {"F64", 8}}

	add := func(name, base string, inW, outW []int, fl bool) {
		builtinAtoms[name] = &Atom{Name: name, Base: base, InW: inW, OutW: outW, Float: fl}
	}

	for _, t := range intT {
		w := t.w
		// 整数二元算术：结果 + 溢出标志
		for _, op := range []string{"ADD", "SUB", "MUL", "DIV", "MOD"} {
			add(op+"."+t.suffix, op, []int{w, w}, []int{w, 1}, false)
		}
		// 位/逻辑/移位：无标志
		for _, op := range []string{"AND", "OR", "XOR", "SHL", "SHR"} {
			add(op+"."+t.suffix, op, []int{w, w}, []int{w}, false)
		}
		// 极值
		for _, op := range []string{"MIN", "MAX"} {
			add(op+"."+t.suffix, op, []int{w, w}, []int{w}, false)
		}
		// 比较：FLAG
		for _, op := range []string{"LT", "LE", "GT", "GE", "EQ", "NE"} {
			add(op+"."+t.suffix, op, []int{w, w}, []int{1}, false)
		}
		// 一元
		for _, op := range []string{"NOT", "NEG", "ABS", "POPC", "CLZ"} {
			add(op+"."+t.suffix, op, []int{w}, []int{w}, false)
		}
		// 常量
		add("set."+t.suffix, "set", nil, []int{w}, false)
	}

	for _, t := range floatT {
		w := t.w
		for _, op := range []string{"FADD", "FSUB", "FMUL", "FDIV", "FMIN", "FMAX"} {
			add(op+"."+t.suffix, op, []int{w, w}, []int{w}, true)
		}
		for _, op := range []string{"FEQ", "FNE", "FLT", "FLE", "FGT", "FGE"} {
			add(op+"."+t.suffix, op, []int{w, w}, []int{1}, true)
		}
		add("set."+t.suffix, "set", nil, []int{w}, false)
	}

	// 转换（跨类型，两位宽后缀）
	add("ITOF.DWORD.F32", "ITOF", []int{4}, []int{4}, false)
	add("ITOF.DWORD.F64", "ITOF", []int{4}, []int{8}, false)
	add("ITOF.QWORD.F64", "ITOF", []int{8}, []int{8}, false)
	add("FTOI.F32.DWORD", "FTOI", []int{4}, []int{4}, false)
	add("FTOI.F64.DWORD", "FTOI", []int{8}, []int{4}, false)
	add("FTOI.F64.QWORD", "FTOI", []int{8}, []int{8}, false)
}

// AtomFor 查找内置操作码原型。
func AtomFor(op string) (*Atom, bool) {
	a, ok := builtinAtoms[op]
	return a, ok
}

// IsFloatOp 判断基础操作码是否为浮点语义（FADD…/FEQ…/FTOI）。
func IsFloatOp(base string) bool {
	return strings.HasPrefix(base, "F")
}

// opSuffix 返回操作码名最后一个 '.' 之后的类型后缀；无 '.' 返回 false。
func opSuffix(op string) (string, bool) {
	i := strings.LastIndexByte(op, '.')
	if i < 0 || i == len(op)-1 {
		return "", false
	}
	return op[i+1:], true
}

// opBase 返回操作码名第一个 '.' 之前的基础名（PARALLEL/REDUCE 用，如 SUM.DWORD -> SUM）。
func opBase(op string) string {
	i := strings.IndexByte(op, '.')
	if i < 0 {
		return op
	}
	return op[:i]
}
