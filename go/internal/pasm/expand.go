package pasm

import "fmt"

// privateBase 宏私有区起始地址（字节）。
const privateBase = 0x1000000

// Instr 展开后的具体指令：MB 全为具体地址，TB 为绝对时间。
type Instr struct {
	Kind  StmtKind
	TB    TB
	Op    string
	In    []MB
	Out   []MB
	Const Const
	Label  string // StmtJmp / StmtBez / StmtBnez 目标标签名
	Target int    // 解析后的目标指令下标（Compile 填）
}

func (in *Instr) start() int  { return in.TB.Start }
func (in *Instr) commit() int { return in.TB.Start + in.TB.Len }

// ExpandAll 展开宏调用 + self 数据并行，返回具体指令列表与「标签 -> 最终指令下标」映射。
func ExpandAll(prog *Program) ([]Instr, map[string]int, error) {
	c := &expandCtx{macros: map[string]*Macro{}, cursor: privateBase}
	for _, m := range prog.Macros {
		if _, dup := c.macros[m.Name]; dup {
			return nil, nil, fmt.Errorf("宏 %q 重复定义", m.Name)
		}
		c.macros[m.Name] = m
	}
	rev := map[int][]string{}
	for name, idx := range prog.Labels {
		rev[idx] = append(rev[idx], name)
	}

	var out []Instr
	labels := map[string]int{}
	emit := func(in Instr) error {
		if !instrHasSelf(in) {
			out = append(out, in)
			return nil
		}
		if prog.NumCores <= 0 {
			return fmt.Errorf("使用了 +self 但未声明 @@cores(N)")
		}
		for k := 0; k < prog.NumCores; k++ {
			e := in
			e.In = offsetMBs(in.In, k)
			e.Out = offsetMBs(in.Out, k)
			out = append(out, e)
		}
		return nil
	}

	for i, s := range prog.Stmts {
		for _, name := range rev[i] {
			labels[name] = len(out)
		}
		exp, err := c.expandStmt(s, 0, map[string]MB{})
		if err != nil {
			return nil, nil, err
		}
		for _, in := range exp {
			if err := emit(in); err != nil {
				return nil, nil, err
			}
		}
	}
	for _, name := range rev[len(prog.Stmts)] {
		labels[name] = len(out)
	}
	return out, labels, nil
}

// resolveLabels 把 JMP/BEZ/BNEZ 的目标标签名解析为指令下标。
func resolveLabels(instrs []Instr, labels map[string]int) error {
	for i := range instrs {
		in := &instrs[i]
		switch in.Kind {
		case StmtJmp, StmtBez, StmtBnez:
			tgt, ok := labels[in.Label]
			if !ok {
				return fmt.Errorf("未定义标签 %q", in.Label)
			}
			in.Target = tgt
		}
	}
	return nil
}

type expandCtx struct {
	macros map[string]*Macro
	cursor int
}

// expandStmt 把一条语句展开为具体指令；base 是调用点的绝对起始偏移，
// bind 是符号名 -> 具体 MB 的绑定（IN/OUT、槽、私有区）。
func (c *expandCtx) expandStmt(s *Stmt, base int, bind map[string]MB) ([]Instr, error) {
	if s.Kind == StmtCall {
		return c.expandCall(s, base, bind)
	}
	tb := TB{Start: 0, Len: 0}
	if s.TB != nil {
		tb = *s.TB
	}
	tb.Start += base
	in, err := resolveList(s.In, bind)
	if err != nil {
		return nil, err
	}
	out, err := resolveList(s.Out, bind)
	if err != nil {
		return nil, err
	}
	return []Instr{{Kind: s.Kind, TB: tb, Op: s.Op, In: in, Out: out, Const: s.Const, Label: s.Label}}, nil
}

func (c *expandCtx) expandCall(s *Stmt, base int, bind map[string]MB) ([]Instr, error) {
	m, ok := c.macros[s.Name]
	if !ok {
		return nil, fmt.Errorf("未定义的宏 %q", s.Name)
	}
	if len(s.In) != 1 || len(s.Out) != 1 {
		return nil, fmt.Errorf("宏 %q 调用需单输入 MB + 单输出 MB", s.Name)
	}
	argsIn, err := resolveList(s.In, bind)
	if err != nil {
		return nil, err
	}
	argsOut, err := resolveList(s.Out, bind)
	if err != nil {
		return nil, err
	}
	inMB, outMB := argsIn[0], argsOut[0]

	inW, outW := SumSlots(m.In), SumSlots(m.Out)
	if inMB.Len != inW {
		return nil, fmt.Errorf("宏 %q 输入 MB len 应为 %d 字节，got %d", s.Name, inW, inMB.Len)
	}
	if outMB.Len != outW {
		return nil, fmt.Errorf("宏 %q 输出 MB len 应为 %d 字节，got %d", s.Name, outW, outMB.Len)
	}

	nb := make(map[string]MB, len(bind)+len(m.In)+len(m.Out)+len(m.Privates)+2)
	for k, v := range bind {
		nb[k] = v
	}
	nb["IN"] = inMB
	nb["OUT"] = outMB
	off := 0
	for _, slot := range m.In {
		nb[slot.Name] = MB{Start: inMB.Start + off, Len: slot.Width(), SelfOff: inMB.SelfOff}
		off += slot.Width()
	}
	off = 0
	for _, slot := range m.Out {
		nb[slot.Name] = MB{Start: outMB.Start + off, Len: slot.Width(), SelfOff: outMB.SelfOff}
		off += slot.Width()
	}
	for name, slots := range m.Privates {
		sz := SumSlots(slots)
		nb[name] = MB{Start: c.cursor, Len: sz}
		c.cursor += sz
		off := 0
		for _, slot := range slots {
			nb[name+"."+slot.Name] = MB{Start: nb[name].Start + off, Len: slot.Width()}
			off += slot.Width()
		}
	}

	callStart := 0
	if s.TB != nil {
		callStart = s.TB.Start
	}
	var out []Instr
	for _, bs := range m.Body {
		exp, err := c.expandStmt(bs, base+callStart, nb)
		if err != nil {
			return nil, err
		}
		out = append(out, exp...)
	}
	return out, nil
}

func resolveList(mbs []*MB, bind map[string]MB) ([]MB, error) {
	out := make([]MB, 0, len(mbs))
	for _, mb := range mbs {
		if mb == nil {
			return nil, fmt.Errorf("MB 为空")
		}
		if mb.IsSym {
			v, ok := bind[mb.Sym]
			if !ok {
				return nil, fmt.Errorf("未绑定的符号 %q", mb.Sym)
			}
			out = append(out, v)
		} else {
			out = append(out, MB{Start: mb.Start, Len: mb.Len, SelfOff: mb.SelfOff})
		}
	}
	return out, nil
}

func instrHasSelf(in Instr) bool {
	for _, mb := range in.In {
		if mb.SelfOff {
			return true
		}
	}
	for _, mb := range in.Out {
		if mb.SelfOff {
			return true
		}
	}
	return false
}

func offsetMBs(mbs []MB, k int) []MB {
	out := make([]MB, len(mbs))
	for i, mb := range mbs {
		out[i] = mb
		if mb.SelfOff {
			out[i].Start += k
			out[i].SelfOff = false
		}
	}
	return out
}
