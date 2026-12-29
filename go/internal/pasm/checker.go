package pasm

import (
	"fmt"
	"strings"
)

// Compile 解析 + 校验 + 展开 + 写独占检查，返回程序与展开后的具体指令。
func Compile(src string) (*Program, []Instr, error) {
	prog, err := Parse(src)
	if err != nil {
		return nil, nil, err
	}
	if err := validateProgram(prog); err != nil {
		return nil, nil, err
	}
	instrs, labels, err := ExpandAll(prog)
	if err != nil {
		return nil, nil, err
	}
	if err := resolveLabels(instrs, labels); err != nil {
		return nil, nil, err
	}
	if err := validateInstrs(instrs); err != nil {
		return nil, nil, err
	}
	if err := checkWriteExclusive(instrs); err != nil {
		return nil, nil, err
	}
	if prog.OrderAuto {
		if err := checkOrderAuto(instrs); err != nil {
			return nil, nil, err
		}
	}
	return prog, instrs, nil
}

func validByteWidth(w int) bool {
	return w == 1 || w == 2 || w == 4 || w == 8
}

// checkShape 校验一条语句的操作码与 MB 形状（长度 = 原型视图总宽）。
// 仅校验 len/arity，不做 in-place 重叠检查（重叠需具体地址，见 validateInstr）。
func checkShape(s *Stmt) []string {
	var errs []string
	switch s.Kind {
	case StmtOP:
		atom, ok := AtomFor(s.Op)
		if !ok {
			errs = append(errs, fmt.Sprintf("未知操作码 %q", s.Op))
			return errs
		}
		if len(s.In) != 1 || len(s.Out) != 1 {
			errs = append(errs, fmt.Sprintf("%s 需要单输入 MB + 单输出 MB", s.Op))
			return errs
		}
		if s.In[0].Len != atom.InWidth() {
			errs = append(errs, fmt.Sprintf("%s 输入 MB len 应为 %d 字节，got %d", s.Op, atom.InWidth(), s.In[0].Len))
		}
		if s.Out[0].Len != atom.OutWidth() {
			errs = append(errs, fmt.Sprintf("%s 输出 MB len 应为 %d 字节，got %d", s.Op, atom.OutWidth(), s.Out[0].Len))
		}
	case StmtSet:
		typ, ok := opSuffix(s.Op)
		w, tok := TypeWidth(typ)
		if !ok || !tok {
			errs = append(errs, fmt.Sprintf("未知 set 类型 %q", s.Op))
			return errs
		}
		if len(s.Out) != 1 || s.Out[0].Len != w {
			errs = append(errs, fmt.Sprintf("%s 输出 MB len 应为 %d 字节", s.Op, w))
		}
	case StmtCP:
		if len(s.In) != 1 || len(s.Out) != 1 {
			errs = append(errs, "cp 需要单输入 MB + 单输出 MB")
		} else if s.In[0].Len != s.Out[0].Len {
			errs = append(errs, fmt.Sprintf("cp 源与目标长度不一致：%d vs %d", s.In[0].Len, s.Out[0].Len))
		}
	case StmtBez, StmtBnez:
		typ, ok := opSuffix(s.Op)
		w, tok := TypeWidth(typ)
		if !ok || !tok {
			errs = append(errs, fmt.Sprintf("未知 %s 类型 %q", s.Op, s.Op))
			return errs
		}
		if len(s.In) != 1 || s.In[0].Len != w {
			errs = append(errs, fmt.Sprintf("%s 标量 MB len 应为 %d 字节", s.Op, w))
		}
	case StmtFAA, StmtCAS:
		typ, ok := opSuffix(s.Op)
		w, tok := TypeWidth(typ)
		if !ok || !tok {
			errs = append(errs, fmt.Sprintf("未知 %s 类型 %q", s.Op, s.Op))
			return errs
		}
		n := 2
		if s.Kind == StmtCAS {
			n = 3
		}
		if len(s.In) != n {
			errs = append(errs, fmt.Sprintf("%s 需要 %d 个操作数 MB", s.Op, n))
			return errs
		}
		for _, mb := range s.In {
			if mb.Len != w {
				errs = append(errs, fmt.Sprintf("%s 操作数 MB len 应为 %d 字节", s.Op, w))
			}
		}
	case StmtPar:
		typ, ok := opSuffix(s.Op)
		elemW, tok := TypeWidth(typ)
		if !ok || !tok {
			errs = append(errs, fmt.Sprintf("PARALLEL.OP 操作码 %q 缺元素位宽后缀", s.Op))
			return errs
		}
		if len(s.In) != 1 || len(s.Out) != 1 {
			errs = append(errs, "PARALLEL.OP 需要单输入 MB + 单输出 MB")
			return errs
		}
		total := s.In[0].Len
		if total%(2*elemW) != 0 || total/(2*elemW) <= 0 {
			errs = append(errs, fmt.Sprintf("PARALLEL.OP 输入 len 须为 2×元素宽（%d）的整数倍", elemW))
		} else if s.Out[0].Len != total/2 {
			errs = append(errs, fmt.Sprintf("PARALLEL.OP 输出 len 应为 %d 字节", total/2))
		}
	case StmtReduce:
		typ, ok := opSuffix(s.Op)
		elemW, tok := TypeWidth(typ)
		if !ok || !tok {
			errs = append(errs, fmt.Sprintf("REDUCE.OP 操作码 %q 缺元素位宽后缀", s.Op))
			return errs
		}
		if len(s.In) != 1 || len(s.Out) != 1 {
			errs = append(errs, "REDUCE.OP 需要单输入 MB + 单输出 MB")
			return errs
		}
		if s.In[0].Len%elemW != 0 || s.In[0].Len/elemW <= 0 {
			errs = append(errs, fmt.Sprintf("REDUCE.OP 输入 len 须为元素宽（%d）的整数倍", elemW))
		}
		if !validByteWidth(s.Out[0].Len) {
			errs = append(errs, fmt.Sprintf("REDUCE.OP 累加器宽非法 len=%d（允许 1/2/4/8）", s.Out[0].Len))
		}
		if IsFloatOp(opBase(s.Op)) && elemW != s.Out[0].Len {
			errs = append(errs, "浮点 REDUCE 要求元素宽 == 累加器宽")
		}
	}
	return errs
}

// validateInstrs 校验展开后指令的形状。
func validateInstrs(instrs []Instr) error {
	var errs []string
	for i := range instrs {
		errs = append(errs, validateInstr(i, &instrs[i])...)
	}
	if len(errs) > 0 {
		return fmt.Errorf("校验失败:\n  %s", strings.Join(errs, "\n  "))
	}
	return nil
}

func validateInstr(i int, in *Instr) []string {
	var errs []string
	errs = append(errs, checkShape(&Stmt{
		Kind: in.Kind, Op: in.Op, In: mbPtrs(in.In), Out: mbPtrs(in.Out),
	})...)
	// 一元运算禁止 in-place：输入与输出空间不得重叠（展开后为具体地址）。
	if in.Kind == StmtOP && len(in.In) == 1 && len(in.Out) == 1 {
		if atom, ok := AtomFor(in.Op); ok && len(atom.InW) == 1 {
			if overlap(in.In[0], in.Out[0]) {
				errs = append(errs, fmt.Sprintf("指令 %d: 一元运算禁止 in-place", i))
			}
		}
	}
	return errs
}

func mbPtrs(mbs []MB) []*MB {
	out := make([]*MB, len(mbs))
	for i := range mbs {
		out[i] = &mbs[i]
	}
	return out
}

func validateProgram(prog *Program) error {
	var errs []string
	for _, m := range prog.Macros {
		errs = append(errs, validateMacro(m)...)
	}
	for _, s := range prog.Stmts {
		errs = append(errs, validateTopStmt(s)...)
	}
	if len(errs) > 0 {
		return fmt.Errorf("校验失败:\n  %s", strings.Join(errs, "\n  "))
	}
	return nil
}

func validateTopStmt(s *Stmt) []string {
	var errs []string
	for _, mb := range append(append([]*MB{}, s.In...), s.Out...) {
		if mb.IsSym {
			errs = append(errs, "顶层指令不能使用符号 MB 引用")
			continue
		}
		if mb.Start < 0 {
			errs = append(errs, fmt.Sprintf("MB start 不能为负：%d", mb.Start))
		}
		if mb.Len <= 0 {
			errs = append(errs, fmt.Sprintf("MB len 必须 > 0：%d", mb.Len))
		}
	}
	errs = append(errs, checkShape(s)...)
	return errs
}

func validateMacro(m *Macro) []string {
	var errs []string
	for _, p := range m.In {
		if _, ok := TypeWidth(p.Type); !ok {
			errs = append(errs, fmt.Sprintf("宏 %q IN 槽 %s 非法类型 %q", m.Name, p.Name, p.Type))
		}
	}
	for _, p := range m.Out {
		if _, ok := TypeWidth(p.Type); !ok {
			errs = append(errs, fmt.Sprintf("宏 %q OUT 槽 %s 非法类型 %q", m.Name, p.Name, p.Type))
		}
	}
	for name, slots := range m.Privates {
		for _, p := range slots {
			if _, ok := TypeWidth(p.Type); !ok {
				errs = append(errs, fmt.Sprintf("宏 %q 私有区 %s 槽 %s 非法类型 %q", m.Name, name, p.Name, p.Type))
			}
		}
	}

	readSym := map[string]bool{"IN": true}
	writeSym := map[string]bool{"OUT": true}
	for _, p := range m.In {
		readSym[p.Name] = true
	}
	for _, p := range m.Out {
		writeSym[p.Name] = true
	}
	for name, slots := range m.Privates {
		readSym[name] = true
		writeSym[name] = true
		for _, p := range slots {
			readSym[name+"."+p.Name] = true
			writeSym[name+"."+p.Name] = true
		}
	}
	for _, s := range m.Body {
		errs = append(errs, validateMacroStmt(m, s, readSym, writeSym)...)
	}
	return errs
}

func validateMacroStmt(m *Macro, s *Stmt, readSym, writeSym map[string]bool) []string {
	var errs []string
	switch s.Kind {
	case StmtJmp, StmtBez, StmtBnez, StmtHalt, StmtFAA, StmtCAS, StmtBarrier:
		errs = append(errs, fmt.Sprintf("宏 %q 内不允许控制流/原子/同步指令", m.Name))
		return errs
	}
	reads, writes := stmtMBs(s)
	for _, mb := range reads {
		if !mb.IsSym {
			errs = append(errs, fmt.Sprintf("宏 %q 内禁止硬编码 MB 地址", m.Name))
			continue
		}
		if !readSym[mb.Sym] {
			errs = append(errs, fmt.Sprintf("宏 %q 读符号 %q，但它不是 IN 槽或私有区", m.Name, mb.Sym))
		}
	}
	for _, mb := range writes {
		if !mb.IsSym {
			errs = append(errs, fmt.Sprintf("宏 %q 内禁止硬编码 MB 地址", m.Name))
			continue
		}
		if !writeSym[mb.Sym] {
			errs = append(errs, fmt.Sprintf("宏 %q 写符号 %q，但它不是 OUT 槽或私有区", m.Name, mb.Sym))
		}
	}
	return errs
}

func stmtMBs(s *Stmt) (reads, writes []*MB) {
	switch s.Kind {
	case StmtOP, StmtCP, StmtCall, StmtPar, StmtReduce:
		return s.In, s.Out
	case StmtSet:
		return nil, s.Out
	}
	return nil, nil
}

// instrWrites 返回指令写入的 MB 区间；控制流 / 原子 / 同步豁免（返回 nil）。
func instrWrites(in *Instr) []MB {
	switch in.Kind {
	case StmtOP, StmtCP, StmtSet, StmtPar, StmtReduce:
		return in.Out
	}
	return nil
}

// instrReads 返回指令读取的 MB 区间。
func instrReads(in *Instr) []MB {
	switch in.Kind {
	case StmtOP, StmtCP, StmtPar, StmtReduce, StmtFAA, StmtCAS, StmtBez, StmtBnez:
		return in.In
	}
	return nil
}

// checkOrderAuto @order_auto 检查：无控制流/原子/同步；依赖仅允许 RAW
// （禁止 in-place / WAW / WAR）。作用于展开后的指令列表。
func checkOrderAuto(instrs []Instr) error {
	var errs []string
	for i := range instrs {
		switch instrs[i].Kind {
		case StmtJmp, StmtBez, StmtBnez, StmtHalt, StmtFAA, StmtCAS, StmtBarrier:
			errs = append(errs, fmt.Sprintf("指令 %d: @order_auto 内不允许控制流/原子/同步", i))
		}
	}
	for i := 0; i < len(instrs); i++ {
		ri, wi := instrReads(&instrs[i]), instrWrites(&instrs[i])
		for _, r := range ri {
			for _, w := range wi {
				if overlap(r, w) {
					errs = append(errs, fmt.Sprintf("指令 %d: @order_auto 禁止 in-place", i))
				}
			}
		}
		for j := i + 1; j < len(instrs); j++ {
			_, wj := instrReads(&instrs[j]), instrWrites(&instrs[j])
			for _, w1 := range wi {
				for _, w2 := range wj {
					if overlap(w1, w2) {
						errs = append(errs, fmt.Sprintf("指令 %d 与 %d: @order_auto 循环写入（写写）", i, j))
					}
				}
			}
			for _, r1 := range ri {
				for _, w2 := range wj {
					if overlap(r1, w2) {
						errs = append(errs, fmt.Sprintf("指令 %d 与 %d: @order_auto 循环写入（读后写）", i, j))
					}
				}
			}
		}
	}
	if len(errs) > 0 {
		return fmt.Errorf("@order_auto 检查失败:\n  %s", strings.Join(errs, "\n  "))
	}
	return nil
}

// checkWriteExclusive 写独占（时空化）：同在非零时间块内（len>0）、同一提交时刻写重叠区间即冲突。
// len=0 的指令是「伪零时串行」——按程序序执行、写瞬时，重复写不构成同时写。
func checkWriteExclusive(instrs []Instr) error {
	var errs []string
	for i := 0; i < len(instrs); i++ {
		for j := i + 1; j < len(instrs); j++ {
			a, b := instrs[i], instrs[j]
			if a.TB.Len == 0 || b.TB.Len == 0 || a.commit() != b.commit() {
				continue
			}
			for _, oa := range instrWrites(&a) {
				for _, ob := range instrWrites(&b) {
					if overlap(oa, ob) {
						errs = append(errs, fmt.Sprintf(
							"指令 %d 与 %d 在同一时刻 %d 写重叠区间 [%d,%d)",
							i, j, a.commit(), maxInt(oa.Start, ob.Start),
							minInt(oa.Start+oa.Len, ob.Start+ob.Len)))
					}
				}
			}
		}
	}
	if len(errs) > 0 {
		return fmt.Errorf("写独占检查失败:\n  %s", strings.Join(errs, "\n  "))
	}
	return nil
}

func overlap(a, b MB) bool {
	return a.Start < b.Start+b.Len && b.Start < a.Start+a.Len
}

func minInt(a, b int) int {
	if a < b {
		return a
	}
	return b
}

func maxInt(a, b int) int {
	if a > b {
		return a
	}
	return b
}

// macroSigMatch 判断两个宏签名是否一致（IN/OUT 槽类型、TB len；槽名不参与比较）。
func macroSigMatch(a, b *Macro) bool {
	if len(a.In) != len(b.In) || len(a.Out) != len(b.Out) {
		return false
	}
	for i := range a.In {
		if a.In[i].Type != b.In[i].Type {
			return false
		}
	}
	for i := range a.Out {
		if a.Out[i].Type != b.Out[i].Type {
			return false
		}
	}
	if a.HasTB != b.HasTB || a.TBLen != b.TBLen {
		return false
	}
	return true
}

// CheckSpecImpl 检查 spec 与 impl 文件的一致性：spec 中每个宏在 impls 中有同名同签名实现。
func CheckSpecImpl(spec *Program, impls ...*Program) error {
	var errs []string
	for _, sm := range spec.Macros {
		found := false
		for _, ip := range impls {
			for _, im := range ip.Macros {
				if im.Name != sm.Name {
					continue
				}
				found = true
				if !macroSigMatch(sm, im) {
					errs = append(errs, fmt.Sprintf("spec 宏 %q 与 impl 宏 %q 签名不一致", sm.Name, im.Name))
				}
				if len(im.Body) == 0 {
					errs = append(errs, fmt.Sprintf("impl 宏 %q 缺少实现 body", im.Name))
				}
			}
		}
		if !found {
			errs = append(errs, fmt.Sprintf("spec 宏 %q 在 impl 中无对应实现", sm.Name))
		}
	}
	if len(errs) > 0 {
		return fmt.Errorf("spec/impl 一致性检查失败:\n  %s", strings.Join(errs, "\n  "))
	}
	return nil
}
