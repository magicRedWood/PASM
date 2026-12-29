package pasm

import (
	"fmt"
	"strconv"
)

// Parse 把 PASM 源文本解析为 AST。
func Parse(src string) (*Program, error) {
	toks, err := Lex(src)
	if err != nil {
		return nil, err
	}
	p := &parser{toks: toks}
	return p.parseProgram()
}

type parser struct {
	toks []Tok
	i    int
}

func (p *parser) peek() Tok { return p.toks[p.i] }

func (p *parser) next() Tok { t := p.toks[p.i]; p.i++; return t }

func (p *parser) acceptPunct(val string) bool {
	if p.peek().Kind == TokPunct && p.peek().Val == val {
		p.i++
		return true
	}
	return false
}

func (p *parser) expectPunct(val string) (Tok, error) {
	t := p.peek()
	if t.Kind != TokPunct || t.Val != val {
		return t, fmt.Errorf("line %d: expected %q, got %s", t.Line, val, t)
	}
	p.i++
	return t, nil
}

// expectWord 期望一个值为 w 的标识符 token（关键字 / 助记符）。
func (p *parser) expectWord(w string) (Tok, error) {
	t := p.next()
	if t.Kind != TokIdent || t.Val != w {
		return t, fmt.Errorf("line %d: expected %q, got %s", t.Line, w, t)
	}
	return t, nil
}

func (p *parser) expectIdent() (Tok, error) {
	t := p.peek()
	if t.Kind != TokIdent {
		return t, fmt.Errorf("line %d: expected identifier, got %s", t.Line, t)
	}
	p.i++
	return t, nil
}

// parseOpName 解析「ident ('.' ident)*」，如 ADD.DWORD、ITOF.DWORD.F32。
func (p *parser) parseOpName() (string, error) {
	t, err := p.expectIdent()
	if err != nil {
		return "", err
	}
	name := t.Val
	for p.acceptPunct(".") {
		part, err := p.expectIdent()
		if err != nil {
			return "", err
		}
		name += "." + part.Val
	}
	return name, nil
}

func (p *parser) parseProgram() (*Program, error) {
	prog := &Program{Labels: map[string]int{}}
	for p.peek().Kind != TokEOF {
		t := p.peek()
		switch {
		case t.Kind == TokPunct && t.Val == "@@":
			a, err := p.parseAnnotation()
			if err != nil {
				return nil, err
			}
			prog.FileAnnots = append(prog.FileAnnots, a)
			if a.Name == "spec" {
				prog.Spec = true
			}
			if a.Name == "cores" && len(a.Args) > 0 {
				if n, err := strconv.Atoi(a.Args[0]); err == nil {
					prog.NumCores = n
				}
			}
			if a.Name == "order_auto" {
				prog.OrderAuto = len(a.Args) == 0 || a.Args[0] == "true"
			}
		case t.Kind == TokPunct && t.Val == "@" && p.toks[p.i+1].Kind == TokIdent:
			switch p.toks[p.i+1].Val {
			case "macro":
				m, err := p.parseMacro()
				if err != nil {
					return nil, err
				}
				prog.Macros = append(prog.Macros, m)
			case "atom":
				return nil, fmt.Errorf("line %d: @atom 是内置指令接口，由语言预定义，不可在源码中声明", t.Line)
			default:
				// 宏调用语句 @name IN ... OUT ...
				s, err := p.parseStmt()
				if err != nil {
					return nil, err
				}
				prog.Stmts = append(prog.Stmts, s)
			}
		default:
			// 标签：IDENT ':'
			if t.Kind == TokIdent && p.toks[p.i+1].Kind == TokPunct && p.toks[p.i+1].Val == ":" {
				name := p.next().Val
				p.next() // ':'
				prog.Labels[name] = len(prog.Stmts)
				continue
			}
			s, err := p.parseStmt()
			if err != nil {
				return nil, err
			}
			prog.Stmts = append(prog.Stmts, s)
		}
	}
	return prog, nil
}

func (p *parser) parseAnnotation() (Annotation, error) {
	if _, err := p.expectPunct("@@"); err != nil {
		return Annotation{}, err
	}
	nameT, err := p.expectIdent()
	if err != nil {
		return Annotation{}, err
	}
	a := Annotation{Name: nameT.Val}
	if p.acceptPunct("(") {
		args, err := p.parseArgList()
		if err != nil {
			return a, err
		}
		a.Args = args
		if _, err := p.expectPunct(")"); err != nil {
			return a, err
		}
	}
	return a, nil
}

func (p *parser) parseArgList() ([]string, error) {
	var args []string
	for {
		t := p.peek()
		switch t.Kind {
		case TokIdent, TokInt, TokHex, TokFloat:
			p.next()
			args = append(args, t.Val)
		default:
			return nil, fmt.Errorf("line %d: bad annotation arg %s", t.Line, t)
		}
		if !p.acceptPunct(",") {
			break
		}
	}
	return args, nil
}

// parseMacro 解析 @macro name IN view[...] OUT view[...] [TB[len=n]] [{ body }]。
func (p *parser) parseMacro() (*Macro, error) {
	p.next() // '@'
	if _, err := p.expectWord("macro"); err != nil {
		return nil, err
	}
	nameT, err := p.expectIdent()
	if err != nil {
		return nil, err
	}
	m := &Macro{Name: nameT.Val, Line: nameT.Line, Privates: map[string][]Slot{}}

	if _, err := p.expectWord("IN"); err != nil {
		return nil, err
	}
	m.In, err = p.parseView()
	if err != nil {
		return nil, err
	}
	if _, err := p.expectWord("OUT"); err != nil {
		return nil, err
	}
	m.Out, err = p.parseView()
	if err != nil {
		return nil, err
	}

	if p.peek().Kind == TokIdent && p.peek().Val == "TB" {
		p.next()
		if _, err := p.expectPunct("["); err != nil {
			return nil, err
		}
		if _, err := p.expectWord("len"); err != nil {
			return nil, err
		}
		if _, err := p.expectPunct("="); err != nil {
			return nil, err
		}
		n, err := p.parseImm()
		if err != nil {
			return nil, err
		}
		m.TBLen = n
		m.HasTB = true
		if _, err := p.expectPunct("]"); err != nil {
			return nil, err
		}
	}

	if p.acceptPunct("{") {
		for !p.acceptPunct("}") {
			if p.peek().Kind == TokPunct && p.peek().Val == "@" &&
				p.toks[p.i+1].Kind == TokIdent && p.toks[p.i+1].Val == "private" {
				p.next() // '@'
				p.next() // 'private'
				pnameT, err := p.expectIdent()
				if err != nil {
					return nil, err
				}
				if _, err := p.expectPunct("="); err != nil {
					return nil, err
				}
				slots, err := p.parseView()
				if err != nil {
					return nil, err
				}
				m.Privates[pnameT.Val] = slots
				continue
			}
			s, err := p.parseStmt()
			if err != nil {
				return nil, err
			}
			m.Body = append(m.Body, s)
		}
	}
	return m, nil
}

// parseView 解析 view[ name:type, name:type, ... ]。
func (p *parser) parseView() ([]Slot, error) {
	if _, err := p.expectWord("view"); err != nil {
		return nil, err
	}
	if _, err := p.expectPunct("["); err != nil {
		return nil, err
	}
	var slots []Slot
	for {
		nameT, err := p.expectIdent()
		if err != nil {
			return nil, err
		}
		if _, err := p.expectPunct(":"); err != nil {
			return nil, err
		}
		typeT, err := p.expectIdent()
		if err != nil {
			return nil, err
		}
		slots = append(slots, Slot{Name: nameT.Val, Type: typeT.Val})
		if !p.acceptPunct(",") {
			break
		}
	}
	if _, err := p.expectPunct("]"); err != nil {
		return nil, err
	}
	return slots, nil
}

func (p *parser) parseStmt() (*Stmt, error) {
	s := &Stmt{}
	if p.peek().Kind == TokIdent && p.peek().Val == "TB" {
		tb, err := p.parseTB()
		if err != nil {
			return nil, err
		}
		s.TB = tb
	}
	t := p.peek()
	if t.Kind == TokPunct && t.Val == "@" {
		return p.parseCallTail(s)
	}
	if t.Kind != TokIdent {
		return nil, fmt.Errorf("line %d: unexpected %s", t.Line, t)
	}
	switch t.Val {
	case "cp":
		p.next()
		return p.parseCPTail(s)
	case "set":
		p.next()
		return p.parseSetTail(s)
	case "JMP":
		p.next()
		lbl, err := p.expectIdent()
		if err != nil {
			return nil, err
		}
		s.Kind = StmtJmp
		s.Label = lbl.Val
		return s, nil
	case "BEZ", "BNEZ":
		return p.parseBezTail(s, t.Val)
	case "HALT":
		p.next()
		s.Kind = StmtHalt
		return s, nil
	case "FAA":
		return p.parseFAATail(s)
	case "CAS":
		return p.parseCASTail(s)
	case "BARRIER":
		p.next()
		s.Kind = StmtBarrier
		return s, nil
	case "PARALLEL":
		p.next()
		return p.parseParTail(s)
	case "REDUCE":
		p.next()
		return p.parseReduceTail(s)
	default:
		return p.parseScalarTail(s)
	}
}

func (p *parser) parseScalarTail(s *Stmt) (*Stmt, error) {
	s.Kind = StmtOP
	op, err := p.parseOpName()
	if err != nil {
		return nil, err
	}
	s.Op = op
	if _, err := p.expectWord("IN"); err != nil {
		return nil, err
	}
	in, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.In = []*MB{in}
	if _, err := p.expectWord("OUT"); err != nil {
		return nil, err
	}
	out, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.Out = []*MB{out}
	return s, nil
}

func (p *parser) parseCPTail(s *Stmt) (*Stmt, error) {
	s.Kind = StmtCP
	s.Op = "cp"
	if _, err := p.expectWord("IN"); err != nil {
		return nil, err
	}
	in, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.In = []*MB{in}
	if _, err := p.expectWord("OUT"); err != nil {
		return nil, err
	}
	out, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.Out = []*MB{out}
	return s, nil
}

func (p *parser) parseSetTail(s *Stmt) (*Stmt, error) {
	s.Kind = StmtSet
	if _, err := p.expectPunct("."); err != nil {
		return nil, err
	}
	typ, err := p.expectIdent()
	if err != nil {
		return nil, err
	}
	s.Op = "set." + typ.Val

	t := p.peek()
	switch t.Kind {
	case TokInt:
		p.next()
		v, err := strconv.ParseInt(t.Val, 10, 64)
		if err != nil {
			return nil, fmt.Errorf("line %d: bad int %q", t.Line, t.Val)
		}
		s.Const = Const{Int: v}
	case TokHex:
		p.next()
		v, err := strconv.ParseInt(t.Val, 0, 64)
		if err != nil {
			return nil, fmt.Errorf("line %d: bad hex %q", t.Line, t.Val)
		}
		s.Const = Const{Int: v}
	case TokFloat:
		p.next()
		f, err := strconv.ParseFloat(t.Val, 64)
		if err != nil {
			return nil, fmt.Errorf("line %d: bad float %q", t.Line, t.Val)
		}
		s.Const = Const{IsFloat: true, Float: f}
	default:
		return nil, fmt.Errorf("line %d: expected constant, got %s", t.Line, t)
	}
	if _, err := p.expectWord("OUT"); err != nil {
		return nil, err
	}
	out, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.Out = []*MB{out}
	return s, nil
}

func (p *parser) parseBezTail(s *Stmt, kw string) (*Stmt, error) {
	p.next() // BEZ / BNEZ
	if _, err := p.expectPunct("."); err != nil {
		return nil, err
	}
	typ, err := p.expectIdent()
	if err != nil {
		return nil, err
	}
	s.Op = kw + "." + typ.Val
	reg, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	lbl, err := p.expectIdent()
	if err != nil {
		return nil, err
	}
	if kw == "BNEZ" {
		s.Kind = StmtBnez
	} else {
		s.Kind = StmtBez
	}
	s.In = []*MB{reg}
	s.Label = lbl.Val
	return s, nil
}

func (p *parser) parseFAATail(s *Stmt) (*Stmt, error) {
	p.next() // FAA
	if _, err := p.expectPunct("."); err != nil {
		return nil, err
	}
	typ, err := p.expectIdent()
	if err != nil {
		return nil, err
	}
	s.Op = "FAA." + typ.Val
	a, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	b, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.Kind = StmtFAA
	s.In = []*MB{a, b}
	return s, nil
}

func (p *parser) parseCASTail(s *Stmt) (*Stmt, error) {
	p.next() // CAS
	if _, err := p.expectPunct("."); err != nil {
		return nil, err
	}
	typ, err := p.expectIdent()
	if err != nil {
		return nil, err
	}
	s.Op = "CAS." + typ.Val
	a, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	b, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	c, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.Kind = StmtCAS
	s.In = []*MB{a, b, c}
	return s, nil
}

func (p *parser) parseParTail(s *Stmt) (*Stmt, error) {
	s.Kind = StmtPar
	if _, err := p.expectPunct("."); err != nil {
		return nil, err
	}
	if _, err := p.expectWord("OP"); err != nil {
		return nil, err
	}
	if _, err := p.expectPunct("["); err != nil {
		return nil, err
	}
	op, err := p.parseOpName()
	if err != nil {
		return nil, err
	}
	s.Op = op
	if _, err := p.expectPunct("]"); err != nil {
		return nil, err
	}
	if _, err := p.expectWord("IN"); err != nil {
		return nil, err
	}
	in, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.In = []*MB{in}
	if _, err := p.expectWord("OUT"); err != nil {
		return nil, err
	}
	out, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.Out = []*MB{out}
	return s, nil
}

func (p *parser) parseReduceTail(s *Stmt) (*Stmt, error) {
	s.Kind = StmtReduce
	if _, err := p.expectPunct("."); err != nil {
		return nil, err
	}
	if _, err := p.expectWord("OP"); err != nil {
		return nil, err
	}
	if _, err := p.expectPunct("["); err != nil {
		return nil, err
	}
	op, err := p.parseOpName()
	if err != nil {
		return nil, err
	}
	s.Op = op
	if _, err := p.expectPunct("]"); err != nil {
		return nil, err
	}
	if _, err := p.expectWord("IN"); err != nil {
		return nil, err
	}
	in, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.In = []*MB{in}
	if _, err := p.expectWord("OUT"); err != nil {
		return nil, err
	}
	out, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.Out = []*MB{out}
	return s, nil
}

func (p *parser) parseCallTail(s *Stmt) (*Stmt, error) {
	s.Kind = StmtCall
	p.next() // '@'
	nameT, err := p.expectIdent()
	if err != nil {
		return nil, err
	}
	s.Name = nameT.Val
	if _, err := p.expectWord("IN"); err != nil {
		return nil, err
	}
	in, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.In = []*MB{in}
	if _, err := p.expectWord("OUT"); err != nil {
		return nil, err
	}
	out, err := p.parseMB()
	if err != nil {
		return nil, err
	}
	s.Out = []*MB{out}
	return s, nil
}

func (p *parser) parseTB() (*TB, error) {
	if _, err := p.expectWord("TB"); err != nil {
		return nil, err
	}
	if _, err := p.expectPunct("["); err != nil {
		return nil, err
	}
	if _, err := p.expectWord("start"); err != nil {
		return nil, err
	}
	if _, err := p.expectPunct("="); err != nil {
		return nil, err
	}
	start, err := p.parseImm()
	if err != nil {
		return nil, err
	}
	if _, err := p.expectPunct(","); err != nil {
		return nil, err
	}
	if _, err := p.expectWord("len"); err != nil {
		return nil, err
	}
	if _, err := p.expectPunct("="); err != nil {
		return nil, err
	}
	ln, err := p.parseImm()
	if err != nil {
		return nil, err
	}
	if _, err := p.expectPunct("]"); err != nil {
		return nil, err
	}
	return &TB{Start: start, Len: ln}, nil
}

func (p *parser) parseMB() (*MB, error) {
	if _, err := p.expectWord("MB"); err != nil {
		return nil, err
	}
	if _, err := p.expectPunct("["); err != nil {
		return nil, err
	}
	// 符号引用 MB[name] 或 MB[name.slot]：ident 后紧跟 ']' 或 '.'
	if p.peek().Kind == TokIdent {
		nxt := p.toks[p.i+1]
		if nxt.Kind == TokPunct && (nxt.Val == "]" || nxt.Val == ".") {
			name := p.next().Val
			for p.acceptPunct(".") {
				part, err := p.expectIdent()
				if err != nil {
					return nil, err
				}
				name += "." + part.Val
			}
			if _, err := p.expectPunct("]"); err != nil {
				return nil, err
			}
			return &MB{IsSym: true, Sym: name}, nil
		}
	}
	// 具体地址：MB[start=a, len=n]
	if _, err := p.expectWord("start"); err != nil {
		return nil, err
	}
	if _, err := p.expectPunct("="); err != nil {
		return nil, err
	}
	start, err := p.parseImm()
	if err != nil {
		return nil, err
	}
	selfOff := false
	if p.acceptPunct("+") {
		if _, err := p.expectWord("self"); err != nil {
			return nil, err
		}
		selfOff = true
	}
	if _, err := p.expectPunct(","); err != nil {
		return nil, err
	}
	if _, err := p.expectWord("len"); err != nil {
		return nil, err
	}
	if _, err := p.expectPunct("="); err != nil {
		return nil, err
	}
	ln, err := p.parseImm()
	if err != nil {
		return nil, err
	}
	if _, err := p.expectPunct("]"); err != nil {
		return nil, err
	}
	return &MB{Start: start, Len: ln, SelfOff: selfOff}, nil
}

func (p *parser) parseImm() (int, error) {
	t := p.next()
	switch t.Kind {
	case TokInt:
		v, err := strconv.Atoi(t.Val)
		if err != nil {
			return 0, fmt.Errorf("line %d: bad int %q", t.Line, t.Val)
		}
		return v, nil
	case TokHex:
		v, err := strconv.ParseInt(t.Val, 0, 64)
		if err != nil {
			return 0, fmt.Errorf("line %d: bad hex %q", t.Line, t.Val)
		}
		return int(v), nil
	}
	return 0, fmt.Errorf("line %d: expected integer, got %s", t.Line, t)
}
