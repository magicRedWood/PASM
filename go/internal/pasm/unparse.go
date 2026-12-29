package pasm

import (
	"fmt"
	"sort"
	"strconv"
	"strings"
)

// Unparse 把程序 AST 序列化回 PASM 源文本（供 cc link 输出）。
func Unparse(prog *Program) string {
	var b strings.Builder
	for _, a := range prog.FileAnnots {
		if len(a.Args) > 0 {
			fmt.Fprintf(&b, "@@%s(%s)\n", a.Name, strings.Join(a.Args, ","))
		} else {
			fmt.Fprintf(&b, "@@%s\n", a.Name)
		}
	}
	for _, m := range prog.Macros {
		b.WriteString(unparseMacro(m))
		b.WriteString("\n")
	}
	rev := map[int][]string{}
	for name, idx := range prog.Labels {
		rev[idx] = append(rev[idx], name)
	}
	for i, s := range prog.Stmts {
		for _, name := range rev[i] {
			fmt.Fprintf(&b, "%s:\n", name)
		}
		b.WriteString(unparseStmt(s))
		b.WriteString("\n")
	}
	for _, name := range rev[len(prog.Stmts)] {
		fmt.Fprintf(&b, "%s:\n", name)
	}
	return b.String()
}

func unparseMacro(m *Macro) string {
	var b strings.Builder
	fmt.Fprintf(&b, "@macro %s IN %s OUT %s", m.Name, unparseView(m.In), unparseView(m.Out))
	if m.HasTB {
		fmt.Fprintf(&b, " TB[len=%d]", m.TBLen)
	}
	if len(m.Body) > 0 || len(m.Privates) > 0 {
		b.WriteString(" {\n")
		names := make([]string, 0, len(m.Privates))
		for n := range m.Privates {
			names = append(names, n)
		}
		sort.Strings(names)
		for _, n := range names {
			fmt.Fprintf(&b, "    @private %s = %s\n", n, unparseView(m.Privates[n]))
		}
		for _, s := range m.Body {
			fmt.Fprintf(&b, "    %s\n", unparseStmt(s))
		}
		b.WriteString("}")
	}
	return b.String()
}

func unparseView(slots []Slot) string {
	parts := make([]string, len(slots))
	for i, s := range slots {
		parts[i] = fmt.Sprintf("%s:%s", s.Name, s.Type)
	}
	return "view[" + strings.Join(parts, ", ") + "]"
}

func unparseStmt(s *Stmt) string {
	var b strings.Builder
	if s.TB != nil {
		fmt.Fprintf(&b, "TB[start=%d,len=%d] ", s.TB.Start, s.TB.Len)
	}
	switch s.Kind {
	case StmtOP:
		fmt.Fprintf(&b, "%s IN %s OUT %s", s.Op, unparseMBList(s.In), unparseMBList(s.Out))
	case StmtCP:
		fmt.Fprintf(&b, "cp IN %s OUT %s", unparseMBList(s.In), unparseMBList(s.Out))
	case StmtSet:
		fmt.Fprintf(&b, "%s %s OUT %s", s.Op, unparseConst(s.Const), unparseMBList(s.Out))
	case StmtCall:
		fmt.Fprintf(&b, "@%s IN %s OUT %s", s.Name, unparseMBList(s.In), unparseMBList(s.Out))
	case StmtPar:
		fmt.Fprintf(&b, "PARALLEL.OP[%s] IN %s OUT %s", s.Op, unparseMBList(s.In), unparseMBList(s.Out))
	case StmtReduce:
		fmt.Fprintf(&b, "REDUCE.OP[%s] IN %s OUT %s", s.Op, unparseMBList(s.In), unparseMBList(s.Out))
	case StmtJmp:
		fmt.Fprintf(&b, "JMP %s", s.Label)
	case StmtBez:
		fmt.Fprintf(&b, "%s %s %s", s.Op, unparseMBList(s.In), s.Label)
	case StmtBnez:
		fmt.Fprintf(&b, "%s %s %s", s.Op, unparseMBList(s.In), s.Label)
	case StmtHalt:
		b.WriteString("HALT")
	case StmtFAA:
		fmt.Fprintf(&b, "%s %s", s.Op, unparseMBList(s.In))
	case StmtCAS:
		fmt.Fprintf(&b, "%s %s", s.Op, unparseMBList(s.In))
	case StmtBarrier:
		b.WriteString("BARRIER")
	}
	return b.String()
}

func unparseMBList(mbs []*MB) string {
	parts := make([]string, len(mbs))
	for i, mb := range mbs {
		if mb.IsSym {
			parts[i] = fmt.Sprintf("MB[%s]", mb.Sym)
		} else if mb.SelfOff {
			parts[i] = fmt.Sprintf("MB[start=%d+self,len=%d]", mb.Start, mb.Len)
		} else {
			parts[i] = fmt.Sprintf("MB[start=%d,len=%d]", mb.Start, mb.Len)
		}
	}
	return strings.Join(parts, " ")
}

func unparseConst(c Const) string {
	if c.IsFloat {
		return strconv.FormatFloat(c.Float, 'g', -1, 64)
	}
	return strconv.FormatInt(c.Int, 10)
}
