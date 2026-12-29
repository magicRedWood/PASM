package pasm

import (
	"fmt"
	"math"
	"sort"
)

// Machine 仿真器状态：字节寻址内存。
type Machine struct {
	Mem          map[int]byte
	Instructions int
	Barriers     int
	Halted       bool
}

func NewMachine() *Machine {
	return &Machine{Mem: map[int]byte{}}
}

func (m *Machine) readUint(addr, n int) uint64 {
	var v uint64
	for i := 0; i < n; i++ {
		v |= uint64(m.Mem[addr+i]) << (8 * i)
	}
	return v
}

func (m *Machine) writeUint(addr, n int, v uint64) {
	for i := 0; i < n; i++ {
		m.Mem[addr+i] = byte(v >> (8 * i))
	}
}

type writeRec struct {
	start int
	n     int
	val   uint64
}

// Run 按 TB 时序语义仿真，返回机器状态。
func Run(instrs []Instr) (*Machine, error) {
	m := NewMachine()
	if err := m.run(instrs); err != nil {
		return nil, err
	}
	return m, nil
}

func (m *Machine) run(instrs []Instr) error {
	type pending struct {
		c    int
		seq  int
		recs []writeRec
	}
	var pend []pending
	seq := 0

	// apply 提交所有 c <= t 的延迟写（按 c、执行序升序）。
	apply := func(t int) {
		var due, remain []pending
		for _, p := range pend {
			if p.c <= t {
				due = append(due, p)
			} else {
				remain = append(remain, p)
			}
		}
		sort.SliceStable(due, func(a, b int) bool {
			if due[a].c != due[b].c {
				return due[a].c < due[b].c
			}
			return due[a].seq < due[b].seq
		})
		for _, p := range due {
			for _, rec := range p.recs {
				m.writeUint(rec.start, rec.n, rec.val)
			}
		}
		pend = remain
	}
	commit := func(recs []writeRec, in *Instr) {
		if in.TB.Len == 0 {
			for _, rec := range recs {
				m.writeUint(rec.start, rec.n, rec.val)
			}
		} else {
			pend = append(pend, pending{in.commit(), seq, recs})
		}
	}

	pc := 0
	for pc < len(instrs) {
		in := &instrs[pc]
		if in.Kind == StmtHalt {
			m.Halted = true
			return nil
		}
		if in.Kind == StmtJmp {
			pc = in.Target
			seq++
			continue
		}
		apply(in.start())
		switch in.Kind {
		case StmtBez, StmtBnez:
			v := m.readUint(in.In[0].Start, in.In[0].Len)
			cond := v == 0
			if in.Kind == StmtBnez {
				cond = v != 0
			}
			m.Instructions++
			if cond {
				pc = in.Target
			} else {
				pc++
			}
		case StmtBarrier:
			m.Barriers++
			m.Instructions++
			pc++
		default:
			recs, err := m.execute(in)
			if err != nil {
				return fmt.Errorf("指令 %d: %w", pc, err)
			}
			commit(recs, in)
			m.Instructions++
			pc++
		}
		seq++
	}
	apply(math.MaxInt32)
	return nil
}

func (m *Machine) execute(in *Instr) ([]writeRec, error) {
	switch in.Kind {
	case StmtOP:
		return m.execOp(in)
	case StmtCP:
		return m.execCp(in)
	case StmtSet:
		return m.execSet(in)
	case StmtPar:
		return m.execPar(in)
	case StmtReduce:
		return m.execReduce(in)
	case StmtFAA:
		return m.execFAA(in)
	case StmtCAS:
		return m.execCAS(in)
	}
	return nil, fmt.Errorf("未知指令类型 %v", in.Kind)
}

func (m *Machine) execFAA(in *Instr) ([]writeRec, error) {
	a, b := in.In[0], in.In[1]
	if a.Len != b.Len {
		return nil, fmt.Errorf("FAA 操作数宽度不一致")
	}
	v := (m.readUint(a.Start, a.Len) + m.readUint(b.Start, b.Len)) & maskBits(a.Len)
	return []writeRec{{a.Start, a.Len, v}}, nil
}

func (m *Machine) execCAS(in *Instr) ([]writeRec, error) {
	a, b, c := in.In[0], in.In[1], in.In[2]
	va := m.readUint(a.Start, a.Len)
	vb := m.readUint(b.Start, b.Len)
	if va == vb {
		vc := m.readUint(c.Start, c.Len)
		return []writeRec{{a.Start, a.Len, vc & maskBits(a.Len)}}, nil
	}
	return nil, nil
}

// execPar 逐元素运算：IN MB 打包 [a[0..N), b[0..N)]，OUT 为结果数组 c[N]。
func (m *Machine) execPar(in *Instr) ([]writeRec, error) {
	atom, ok := AtomFor(in.Op)
	if !ok {
		return nil, fmt.Errorf("未知 PARALLEL 操作码 %q", in.Op)
	}
	if len(atom.InW) != 2 {
		return nil, fmt.Errorf("PARALLEL 操作码 %q 非二元", in.Op)
	}
	elemW := atom.InW[0]
	src, dst := in.In[0], in.Out[0]
	n := src.Len / (2 * elemW)
	recs := make([]writeRec, 0, n)
	for i := 0; i < n; i++ {
		av := m.readUint(src.Start+i*elemW, elemW)
		bv := m.readUint(src.Start+n*elemW+i*elemW, elemW)
		outs, err := doAtom(atom, []uint64{av, bv})
		if err != nil {
			return nil, err
		}
		recs = append(recs, writeRec{dst.Start + i*elemW, elemW, outs[0]})
	}
	return recs, nil
}

// execReduce 归约 N 个元素为 1 标量；元素宽由操作码后缀决定，累加器宽 = OUT.len。
func (m *Machine) execReduce(in *Instr) ([]writeRec, error) {
	op := in.Op
	base := opBase(op)
	typ, ok := opSuffix(op)
	if !ok {
		return nil, fmt.Errorf("REDUCE 操作码 %q 缺元素位宽后缀", op)
	}
	elemW, ok := TypeWidth(typ)
	if !ok {
		return nil, fmt.Errorf("REDUCE 操作码 %q 非法元素类型 %q", op, typ)
	}
	src, dst := in.In[0], in.Out[0]
	n := src.Len / elemW
	wacc := dst.Len

	acc := reduceIdentity(base, wacc)
	for i := 0; i < n; i++ {
		e := m.readUint(src.Start+i*elemW, elemW)
		r, err := reduceStep(base, acc, e, wacc)
		if err != nil {
			return nil, err
		}
		acc = r
	}
	return []writeRec{{dst.Start, wacc, acc}}, nil
}

func reduceStep(base string, acc, e uint64, wacc int) (uint64, error) {
	m := maskBits(wacc)
	switch base {
	case "SUM":
		return (acc + (e & m)) & m, nil
	case "PROD":
		return (acc * (e & m)) & m, nil
	case "MIN":
		if e < acc {
			return e & m, nil
		}
		return acc & m, nil
	case "MAX":
		if e > acc {
			return e & m, nil
		}
		return acc & m, nil
	case "AND":
		return acc & (e & m), nil
	case "OR":
		return acc | (e & m), nil
	case "XOR":
		return acc ^ (e & m), nil
	case "FSUM":
		return doFloatOp("FADD", acc, e, wacc == 8)
	case "FPROD":
		return doFloatOp("FMUL", acc, e, wacc == 8)
	case "FMIN":
		return doFloatOp("FMIN", acc, e, wacc == 8)
	case "FMAX":
		return doFloatOp("FMAX", acc, e, wacc == 8)
	}
	return 0, fmt.Errorf("未知归约算子 %q", base)
}

func reduceIdentity(base string, wacc int) uint64 {
	switch base {
	case "PROD":
		return 1
	case "MIN", "AND":
		return maskBits(wacc)
	case "FSUM":
		if wacc == 4 {
			return uint64(math.Float32bits(0))
		}
		return math.Float64bits(0)
	case "FPROD":
		if wacc == 4 {
			return uint64(math.Float32bits(1))
		}
		return math.Float64bits(1)
	case "FMIN":
		if wacc == 4 {
			return uint64(math.Float32bits(float32(math.Inf(1))))
		}
		return math.Float64bits(math.Inf(1))
	case "FMAX":
		if wacc == 4 {
			return uint64(math.Float32bits(float32(math.Inf(-1))))
		}
		return math.Float64bits(math.Inf(-1))
	default: // SUM / MAX / OR / XOR
		return 0
	}
}

func (m *Machine) execSet(in *Instr) ([]writeRec, error) {
	dst := in.Out[0]
	typ, _ := opSuffix(in.Op)
	w, _ := TypeWidth(typ)
	var val uint64
	if in.Const.IsFloat {
		switch w {
		case 4:
			val = uint64(math.Float32bits(float32(in.Const.Float)))
		case 8:
			val = math.Float64bits(in.Const.Float)
		default:
			return nil, fmt.Errorf("浮点 set 要求 F32(4) 或 F64(8)，got %q", in.Op)
		}
	} else {
		val = uint64(in.Const.Int)
	}
	return []writeRec{{dst.Start, dst.Len, val}}, nil
}

func (m *Machine) execCp(in *Instr) ([]writeRec, error) {
	src, dst := in.In[0], in.Out[0]
	if src.Len != dst.Len {
		return nil, fmt.Errorf("cp 源与目标长度不一致：%d vs %d", src.Len, dst.Len)
	}
	val := m.readUint(src.Start, src.Len)
	return []writeRec{{dst.Start, dst.Len, val}}, nil
}

// execOp 按内置原型执行标量运算：读入 IN MB 的各槽，写回 OUT MB 的各槽（含标志）。
func (m *Machine) execOp(in *Instr) ([]writeRec, error) {
	atom, ok := AtomFor(in.Op)
	if !ok {
		return nil, fmt.Errorf("未知操作码 %q", in.Op)
	}
	off := in.In[0].Start
	ins := make([]uint64, len(atom.InW))
	for i, w := range atom.InW {
		ins[i] = m.readUint(off, w)
		off += w
	}
	outs, err := doAtom(atom, ins)
	if err != nil {
		return nil, err
	}
	off = in.Out[0].Start
	recs := make([]writeRec, 0, len(atom.OutW))
	for i, w := range atom.OutW {
		recs = append(recs, writeRec{off, w, outs[i]})
		off += w
	}
	return recs, nil
}

func maskBits(w int) uint64 {
	if w >= 8 {
		return ^uint64(0)
	}
	return (uint64(1) << (8 * w)) - 1
}

func bool01(b bool) uint64 {
	if b {
		return 1
	}
	return 0
}

// doAtom 按内置原型计算，返回各输出槽的值（含溢出/比较标志）。
func doAtom(a *Atom, ins []uint64) ([]uint64, error) {
	switch a.Base {
	case "ADD", "SUB", "MUL", "DIV", "MOD":
		w := a.InW[0]
		x, y := ins[0]&maskBits(w), ins[1]&maskBits(w)
		var r, ovf uint64
		switch a.Base {
		case "ADD":
			r = (x + y) & maskBits(w)
			if x+y > maskBits(w) {
				ovf = 1
			}
		case "SUB":
			r = (x - y) & maskBits(w)
			if x < y {
				ovf = 1
			}
		case "MUL":
			p := x * y
			r = p & maskBits(w)
			if p>>uint(8*w) != 0 {
				ovf = 1
			}
		case "DIV":
			if y == 0 {
				r, ovf = 0, 1
			} else {
				r = x / y
			}
		case "MOD":
			if y == 0 {
				r, ovf = 0, 1
			} else {
				r = x % y
			}
		}
		return []uint64{r, ovf}, nil

	case "AND", "OR", "XOR":
		x, y := ins[0], ins[1]
		switch a.Base {
		case "AND":
			return []uint64{x & y}, nil
		case "OR":
			return []uint64{x | y}, nil
		default:
			return []uint64{x ^ y}, nil
		}

	case "SHL", "SHR":
		w := a.InW[0]
		x, y := ins[0], ins[1]&uint64(8*w-1)
		if a.Base == "SHL" {
			return []uint64{(x << y) & maskBits(w)}, nil
		}
		return []uint64{(x >> y) & maskBits(w)}, nil

	case "MIN", "MAX":
		w := a.InW[0]
		x, y := ins[0]&maskBits(w), ins[1]&maskBits(w)
		if a.Base == "MIN" {
			if x < y {
				return []uint64{x}, nil
			}
			return []uint64{y}, nil
		}
		if x > y {
			return []uint64{x}, nil
		}
		return []uint64{y}, nil

	case "LT", "LE", "GT", "GE", "EQ", "NE":
		w := a.InW[0]
		x, y := ins[0]&maskBits(w), ins[1]&maskBits(w)
		switch a.Base {
		case "LT":
			return []uint64{bool01(x < y)}, nil
		case "LE":
			return []uint64{bool01(x <= y)}, nil
		case "GT":
			return []uint64{bool01(x > y)}, nil
		case "GE":
			return []uint64{bool01(x >= y)}, nil
		case "EQ":
			return []uint64{bool01(x == y)}, nil
		default:
			return []uint64{bool01(x != y)}, nil
		}

	case "NOT", "NEG", "ABS", "POPC", "CLZ":
		w := a.InW[0]
		x := ins[0] & maskBits(w)
		switch a.Base {
		case "NOT":
			return []uint64{(^x) & maskBits(w)}, nil
		case "NEG":
			return []uint64{(0 - x) & maskBits(w)}, nil
		case "ABS":
			if x&(uint64(1)<<(8*w-1)) != 0 {
				return []uint64{(0 - x) & maskBits(w)}, nil
			}
			return []uint64{x}, nil
		case "POPC":
			return []uint64{uint64(bitsOnes64(x))}, nil
		default: // CLZ
			return []uint64{uint64(8*w - bitsLen64(x))}, nil
		}

	case "FADD", "FSUB", "FMUL", "FDIV", "FMIN", "FMAX",
		"FEQ", "FNE", "FLT", "FLE", "FGT", "FGE":
		r, err := doFloatOp(a.Base, ins[0], ins[1], a.InW[0] == 8)
		if err != nil {
			return nil, err
		}
		return []uint64{r}, nil

	case "ITOF":
		signed := signExtend(ins[0], a.InW[0])
		switch a.OutW[0] {
		case 4:
			return []uint64{uint64(math.Float32bits(float32(signed)))}, nil
		case 8:
			return []uint64{math.Float64bits(float64(signed))}, nil
		default:
			return nil, fmt.Errorf("ITOF 输出要求 4（F32）或 8（F64）字节")
		}

	case "FTOI":
		var f float64
		switch a.InW[0] {
		case 4:
			f = float64(math.Float32frombits(uint32(ins[0])))
		case 8:
			f = math.Float64frombits(ins[0])
		default:
			return nil, fmt.Errorf("FTOI 输入要求 4（F32）或 8（F64）字节")
		}
		return []uint64{uint64(int64(f)) & maskBits(a.OutW[0])}, nil
	}
	return nil, fmt.Errorf("未知操作码 %q", a.Base)
}

// doFloatOp 浮点算术/比较，is64 决定 f32（4 字节）或 f64（8 字节）。
func doFloatOp(name string, a, b uint64, is64 bool) (uint64, error) {
	var fa, fb float64
	if is64 {
		fa, fb = math.Float64frombits(a), math.Float64frombits(b)
	} else {
		fa = float64(math.Float32frombits(uint32(a)))
		fb = float64(math.Float32frombits(uint32(b)))
	}
	enc := func(x float64) uint64 {
		if is64 {
			return math.Float64bits(x)
		}
		return uint64(math.Float32bits(float32(x)))
	}
	switch name {
	case "FADD":
		return enc(fa + fb), nil
	case "FSUB":
		return enc(fa - fb), nil
	case "FMUL":
		return enc(fa * fb), nil
	case "FDIV":
		return enc(fa / fb), nil
	case "FMIN":
		return enc(math.Min(fa, fb)), nil
	case "FMAX":
		return enc(math.Max(fa, fb)), nil
	case "FEQ":
		return bool01(fa == fb), nil
	case "FNE":
		return bool01(fa != fb), nil
	case "FLT":
		return bool01(fa < fb), nil
	case "FLE":
		return bool01(fa <= fb), nil
	case "FGT":
		return bool01(fa > fb), nil
	case "FGE":
		return bool01(fa >= fb), nil
	}
	return 0, fmt.Errorf("未知浮点操作码 %q", name)
}

// signExtend 把 w 字节无符号值符号扩展为 int64（按最高位）。
func signExtend(v uint64, w int) int64 {
	if w >= 8 {
		return int64(v)
	}
	shift := uint(64 - 8*w)
	return int64(v<<shift) >> shift
}

func bitsOnes64(v uint64) int {
	n := 0
	for v != 0 {
		n += int(v & 1)
		v >>= 1
	}
	return n
}

func bitsLen64(v uint64) int {
	n := 0
	for v != 0 {
		n++
		v >>= 1
	}
	return n
}
