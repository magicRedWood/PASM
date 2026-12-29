package pasm

import "testing"

const sampleSpec = `@@spec
@macro add3 IN view[a:DWORD, b:DWORD] OUT view[c:DWORD, ovf:FLAG] TB[len=0]
`

const sampleImpl = `@macro add3 IN view[a:DWORD, b:DWORD] OUT view[c:DWORD, ovf:FLAG] TB[len=0] {
    TB[start=10,len=1] ADD.DWORD IN MB[IN] OUT MB[OUT]
}

TB[start=0,len=0] set.DWORD 0x2A OUT MB[start=100,len=4]
TB[start=5,len=1] @add3 IN MB[start=100,len=8] OUT MB[start=108,len=5]
`

func TestParseSpec(t *testing.T) {
	prog, err := Parse(sampleSpec)
	if err != nil {
		t.Fatalf("Parse: %v", err)
	}
	if !prog.Spec {
		t.Fatalf("expected spec=true")
	}
	if len(prog.Macros) != 1 {
		t.Fatalf("expected 1 macro, got %d", len(prog.Macros))
	}
	m := prog.Macros[0]
	if m.Name != "add3" {
		t.Fatalf("bad macro name: %s", m.Name)
	}
	if len(m.In) != 2 || len(m.Out) != 2 {
		t.Fatalf("bad macro arity: in=%d out=%d", len(m.In), len(m.Out))
	}
	if m.In[0].Name != "a" || m.In[0].Type != "DWORD" || m.In[1].Type != "DWORD" {
		t.Fatalf("bad macro IN view: %+v", m.In)
	}
	if m.Out[0].Name != "c" || m.Out[0].Type != "DWORD" || m.Out[1].Type != "FLAG" {
		t.Fatalf("bad macro OUT view: %+v", m.Out)
	}
	if !m.HasTB || m.TBLen != 0 {
		t.Fatalf("bad macro TB: has=%v len=%d", m.HasTB, m.TBLen)
	}
}

func TestParseImpl(t *testing.T) {
	prog, err := Parse(sampleImpl)
	if err != nil {
		t.Fatalf("Parse: %v", err)
	}
	if prog.Spec {
		t.Fatalf("impl should not be spec")
	}
	if len(prog.Macros) != 1 {
		t.Fatalf("expected 1 macro, got %d", len(prog.Macros))
	}
	m := prog.Macros[0]
	if len(m.Body) != 1 {
		t.Fatalf("expected 1 body stmt, got %d", len(m.Body))
	}
	b := m.Body[0]
	if b.Kind != StmtOP || b.Op != "ADD.DWORD" {
		t.Fatalf("bad body stmt: kind=%v op=%s", b.Kind, b.Op)
	}
	if b.In[0].Sym != "IN" || b.Out[0].Sym != "OUT" {
		t.Fatalf("bad symbolic MB refs: %+v %+v", b.In, b.Out)
	}
	if len(prog.Stmts) != 2 {
		t.Fatalf("expected 2 top-level stmts, got %d", len(prog.Stmts))
	}
	s0 := prog.Stmts[0]
	if s0.Kind != StmtSet || s0.Op != "set.DWORD" || s0.Const.Int != 0x2A || s0.Out[0].Start != 100 || s0.Out[0].Len != 4 {
		t.Fatalf("bad set stmt: %+v", s0)
	}
	s1 := prog.Stmts[1]
	if s1.Kind != StmtCall || s1.Name != "add3" || len(s1.In) != 1 || len(s1.Out) != 1 {
		t.Fatalf("bad call stmt: %+v", s1)
	}
	if s1.TB == nil || s1.TB.Start != 5 || s1.TB.Len != 1 {
		t.Fatalf("bad call TB: %+v", s1.TB)
	}
}

func TestParseScalarOp(t *testing.T) {
	prog, err := Parse(`TB[start=0,len=0] ADD.DWORD IN MB[start=100,len=8] OUT MB[start=108,len=5]`)
	if err != nil {
		t.Fatalf("Parse: %v", err)
	}
	s := prog.Stmts[0]
	if s.Kind != StmtOP || s.Op != "ADD.DWORD" {
		t.Fatalf("bad op stmt: %+v", s)
	}
	if len(s.In) != 1 || s.In[0].Len != 8 || len(s.Out) != 1 || s.Out[0].Len != 5 {
		t.Fatalf("bad single IN/OUT: in=%+v out=%+v", s.In, s.Out)
	}
}

func TestParseDottedSlotRef(t *testing.T) {
	prog, err := Parse(`@macro scale IN view[a:DWORD] OUT view[c:DWORD] TB[len=0] {
    @private full = view[prod:DWORD, ovf:FLAG]
    cp IN MB[full.prod] OUT MB[OUT]
}`)
	if err != nil {
		t.Fatalf("Parse: %v", err)
	}
	m := prog.Macros[0]
	if _, ok := m.Privates["full"]; !ok {
		t.Fatalf("expected private 'full'")
	}
	cp := m.Body[0]
	if cp.In[0].Sym != "full.prod" {
		t.Fatalf("expected dotted sym full.prod, got %q", cp.In[0].Sym)
	}
}

func TestParseError(t *testing.T) {
	if _, err := Parse(`ADD.DWORD IN MB[start=1] OUT MB[start=2,len=4]`); err == nil {
		t.Fatalf("expected error for missing len")
	}
	if _, err := Parse(`@atom ADD.DWORD IN view[a:DWORD] OUT view[r:DWORD]`); err == nil {
		t.Fatalf("expected error for user-declared @atom")
	}
}
