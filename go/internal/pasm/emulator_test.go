package pasm

import (
	"math"
	"testing"
)

func compileRun(t *testing.T, src string) *Machine {
	t.Helper()
	_, instrs, err := Compile(src)
	if err != nil {
		t.Fatalf("Compile: %v", err)
	}
	m, err := Run(instrs)
	if err != nil {
		t.Fatalf("Run: %v", err)
	}
	return m
}

func TestBasicArithmetic(t *testing.T) {
	src := `
TB[start=0,len=0] set.DWORD 5 OUT MB[start=100,len=4]
TB[start=0,len=0] set.DWORD 7 OUT MB[start=104,len=4]
TB[start=0,len=0] ADD.DWORD IN MB[start=100,len=8] OUT MB[start=108,len=5]
`
	m := compileRun(t, src)
	if got := m.readUint(108, 4); got != 12 {
		t.Fatalf("expected 12, got %d", got)
	}
	if got := m.readUint(112, 1); got != 0 {
		t.Fatalf("expected ovf=0, got %d", got)
	}
}

func TestOverflowFlag(t *testing.T) {
	src := `
TB[start=0,len=0] set.DWORD 0xFFFFFFFF OUT MB[start=100,len=4]
TB[start=0,len=0] set.DWORD 1 OUT MB[start=104,len=4]
TB[start=0,len=0] ADD.DWORD IN MB[start=100,len=8] OUT MB[start=108,len=5]
`
	m := compileRun(t, src)
	if got := m.readUint(108, 4); got != 0 {
		t.Fatalf("expected wrap to 0, got %d", got)
	}
	if got := m.readUint(112, 1); got != 1 {
		t.Fatalf("expected ovf=1, got %d", got)
	}
}

func TestCommitVisibility(t *testing.T) {
	src := `
TB[start=0,len=1] set.DWORD 5 OUT MB[start=100,len=4]
TB[start=0,len=1] set.DWORD 5 OUT MB[start=104,len=4]
TB[start=1,len=0] ADD.DWORD IN MB[start=100,len=8] OUT MB[start=108,len=5]
`
	m := compileRun(t, src)
	if got := m.readUint(108, 4); got != 10 {
		t.Fatalf("expected 10, got %d", got)
	}
}

func TestCommitNotYetVisible(t *testing.T) {
	src := `
TB[start=0,len=1] set.DWORD 5 OUT MB[start=100,len=4]
TB[start=0,len=0] ADD.DWORD IN MB[start=100,len=8] OUT MB[start=108,len=5]
`
	m := compileRun(t, src)
	if got := m.readUint(108, 4); got != 0 {
		t.Fatalf("expected 0, got %d", got)
	}
}

func TestByteWidth(t *testing.T) {
	src := `
TB[start=0,len=0] set.BYTE 200 OUT MB[start=100,len=1]
TB[start=0,len=0] set.BYTE 100 OUT MB[start=101,len=1]
TB[start=0,len=0] ADD.BYTE IN MB[start=100,len=2] OUT MB[start=102,len=2]
`
	m := compileRun(t, src)
	if got := m.readUint(102, 1); got != 44 {
		t.Fatalf("expected 44 (byte wrap), got %d", got)
	}
	if got := m.readUint(103, 1); got != 1 {
		t.Fatalf("expected ovf=1, got %d", got)
	}
}

func TestF64Arithmetic(t *testing.T) {
	src := `
TB[start=0,len=0] set.F64 1.5 OUT MB[start=100,len=8]
TB[start=0,len=0] set.F64 2.5 OUT MB[start=108,len=8]
TB[start=0,len=0] FADD.F64 IN MB[start=100,len=16] OUT MB[start=116,len=8]
`
	m := compileRun(t, src)
	got := math.Float64frombits(m.readUint(116, 8))
	if got != 4.0 {
		t.Fatalf("expected 4.0, got %v", got)
	}
}

func TestCompareFlag(t *testing.T) {
	src := `
TB[start=0,len=0] set.DWORD 3 OUT MB[start=100,len=4]
TB[start=0,len=0] set.DWORD 5 OUT MB[start=104,len=4]
TB[start=0,len=0] LT.DWORD IN MB[start=100,len=8] OUT MB[start=108,len=1]
`
	m := compileRun(t, src)
	if got := m.readUint(108, 1); got != 1 {
		t.Fatalf("expected 3<5 -> flag 1, got %d", got)
	}
}

func TestUnaryInPlace(t *testing.T) {
	src := `
TB[start=0,len=0] set.BYTE 5 OUT MB[start=100,len=1]
TB[start=0,len=0] NOT.BYTE IN MB[start=100,len=1] OUT MB[start=100,len=1]
`
	if _, _, err := Compile(src); err == nil {
		t.Fatalf("expected unary in-place error")
	}
}

func TestWriteExclusiveConflict(t *testing.T) {
	src := `
TB[start=0,len=1] set.DWORD 1 OUT MB[start=100,len=4]
TB[start=0,len=1] set.DWORD 2 OUT MB[start=100,len=4]
`
	if _, _, err := Compile(src); err == nil {
		t.Fatalf("expected write-exclusive error")
	}
}

func TestParallel(t *testing.T) {
	src := `
TB[start=0,len=0] set.BYTE 1 OUT MB[start=100,len=1]
TB[start=0,len=0] set.BYTE 2 OUT MB[start=101,len=1]
TB[start=0,len=0] set.BYTE 3 OUT MB[start=102,len=1]
TB[start=0,len=0] set.BYTE 4 OUT MB[start=103,len=1]
TB[start=0,len=0] set.BYTE 10 OUT MB[start=104,len=1]
TB[start=0,len=0] set.BYTE 20 OUT MB[start=105,len=1]
TB[start=0,len=0] set.BYTE 30 OUT MB[start=106,len=1]
TB[start=0,len=0] set.BYTE 40 OUT MB[start=107,len=1]
TB[start=0,len=0] PARALLEL.OP[ADD.BYTE] IN MB[start=100,len=8] OUT MB[start=300,len=4]
`
	m := compileRun(t, src)
	want := []uint64{11, 22, 33, 44}
	for i := 0; i < 4; i++ {
		if got := m.readUint(300+i, 1); got != want[i] {
			t.Fatalf("element %d: got %d want %d", i, got, want[i])
		}
	}
}

func TestReduce(t *testing.T) {
	src := `
TB[start=0,len=0] set.BYTE 1 OUT MB[start=100,len=1]
TB[start=0,len=0] set.BYTE 2 OUT MB[start=101,len=1]
TB[start=0,len=0] set.BYTE 3 OUT MB[start=102,len=1]
TB[start=0,len=0] set.BYTE 4 OUT MB[start=103,len=1]
TB[start=0,len=0] REDUCE.OP[SUM.BYTE] IN MB[start=100,len=4] OUT MB[start=200,len=2]
`
	m := compileRun(t, src)
	if got := m.readUint(200, 2); got != 10 {
		t.Fatalf("expected 10, got %d", got)
	}
}

func TestSelfDataParallel(t *testing.T) {
	src := `
@@cores(4)
TB[start=0,len=0] set.BYTE 1 OUT MB[start=100,len=1]
TB[start=0,len=0] set.BYTE 2 OUT MB[start=101,len=1]
TB[start=0,len=0] set.BYTE 3 OUT MB[start=102,len=1]
TB[start=0,len=0] set.BYTE 4 OUT MB[start=103,len=1]
TB[start=0,len=0] NOT.BYTE IN MB[start=100+self,len=1] OUT MB[start=200+self,len=1]
`
	m := compileRun(t, src)
	want := []uint64{254, 253, 252, 251}
	for k := 0; k < 4; k++ {
		if got := m.readUint(200+k, 1); got != want[k] {
			t.Fatalf("core %d: got %d want %d", k, got, want[k])
		}
	}
}

func TestBranch(t *testing.T) {
	src := `
TB[start=0,len=0] set.BYTE 1 OUT MB[start=0,len=1]
TB[start=0,len=0] BNEZ.BYTE MB[start=0,len=1] done
TB[start=0,len=0] set.BYTE 99 OUT MB[start=1,len=1]
done:
TB[start=0,len=0] set.BYTE 5 OUT MB[start=2,len=1]
`
	m := compileRun(t, src)
	if got := m.readUint(1, 1); got != 0 {
		t.Fatalf("MB[1] should be skipped (0), got %d", got)
	}
	if got := m.readUint(2, 1); got != 5 {
		t.Fatalf("MB[2] should be 5, got %d", got)
	}
}

func TestLoop(t *testing.T) {
	src := `
TB[start=0,len=0] set.DWORD 3 OUT MB[start=0,len=4]
TB[start=0,len=0] set.DWORD 1 OUT MB[start=4,len=4]
loop:
TB[start=0,len=0] BEZ.DWORD MB[start=0,len=4] done
TB[start=0,len=0] SUB.DWORD IN MB[start=0,len=8] OUT MB[start=16,len=5]
TB[start=0,len=0] cp IN MB[start=16,len=4] OUT MB[start=0,len=4]
TB[start=0,len=0] JMP loop
done:
TB[start=0,len=0] set.DWORD 100 OUT MB[start=32,len=4]
`
	m := compileRun(t, src)
	if got := m.readUint(0, 4); got != 0 {
		t.Fatalf("counter should reach 0, got %d", got)
	}
	if got := m.readUint(32, 4); got != 100 {
		t.Fatalf("MB[32] should be 100, got %d", got)
	}
}

func TestFAA(t *testing.T) {
	src := `
TB[start=0,len=0] set.BYTE 5 OUT MB[start=0,len=1]
TB[start=0,len=0] set.BYTE 3 OUT MB[start=1,len=1]
TB[start=0,len=0] FAA.BYTE MB[start=0,len=1] MB[start=1,len=1]
`
	m := compileRun(t, src)
	if got := m.readUint(0, 1); got != 8 {
		t.Fatalf("FAA result should be 8, got %d", got)
	}
}

func TestCAS(t *testing.T) {
	src := `
TB[start=0,len=0] set.BYTE 5 OUT MB[start=0,len=1]
TB[start=0,len=0] set.BYTE 5 OUT MB[start=1,len=1]
TB[start=0,len=0] set.BYTE 9 OUT MB[start=2,len=1]
TB[start=0,len=0] CAS.BYTE MB[start=0,len=1] MB[start=1,len=1] MB[start=2,len=1]
`
	m := compileRun(t, src)
	if got := m.readUint(0, 1); got != 9 {
		t.Fatalf("CAS should write 9, got %d", got)
	}
}

func TestBarrier(t *testing.T) {
	src := `
TB[start=0,len=0] BARRIER
TB[start=0,len=0] BARRIER
`
	m := compileRun(t, src)
	if m.Barriers != 2 {
		t.Fatalf("expected 2 barriers, got %d", m.Barriers)
	}
}

func TestOrderAutoOK(t *testing.T) {
	src := `
@@order_auto
TB[start=0,len=0] set.DWORD 5 OUT MB[start=0,len=4]
TB[start=0,len=0] ADD.DWORD IN MB[start=0,len=8] OUT MB[start=8,len=5]
`
	m := compileRun(t, src)
	if got := m.readUint(8, 4); got != 5 {
		t.Fatalf("expected 5, got %d", got)
	}
}

func TestOrderAutoWAW(t *testing.T) {
	src := `
@@order_auto
TB[start=0,len=0] set.DWORD 5 OUT MB[start=0,len=4]
TB[start=0,len=0] set.DWORD 6 OUT MB[start=0,len=4]
`
	if _, _, err := Compile(src); err == nil {
		t.Fatalf("expected @order_auto WAW error")
	}
}

func TestMacroExpansion(t *testing.T) {
	src := `
@macro add3 IN view[a:DWORD, b:DWORD] OUT view[c:DWORD, ovf:FLAG] TB[len=0] {
    TB[start=0,len=0] ADD.DWORD IN MB[IN] OUT MB[OUT]
}
TB[start=0,len=0] set.DWORD 5 OUT MB[start=100,len=4]
TB[start=0,len=0] set.DWORD 7 OUT MB[start=104,len=4]
TB[start=0,len=0] @add3 IN MB[start=100,len=8] OUT MB[start=108,len=5]
`
	m := compileRun(t, src)
	if got := m.readUint(108, 4); got != 12 {
		t.Fatalf("expected 12, got %d", got)
	}
}

func TestMacroPrivateProjection(t *testing.T) {
	src := `
@macro scale IN view[a:DWORD, k:DWORD] OUT view[c:DWORD] TB[len=0] {
    @private full = view[prod:DWORD, ovf:FLAG]
    TB[start=0,len=0] MUL.DWORD IN MB[IN] OUT MB[full]
    TB[start=0,len=0] cp IN MB[full.prod] OUT MB[OUT]
}
TB[start=0,len=0] set.DWORD 6 OUT MB[start=100,len=4]
TB[start=0,len=0] set.DWORD 3 OUT MB[start=104,len=4]
TB[start=0,len=0] @scale IN MB[start=100,len=8] OUT MB[start=108,len=4]
`
	m := compileRun(t, src)
	if got := m.readUint(108, 4); got != 18 {
		t.Fatalf("expected 18, got %d", got)
	}
}

func TestMacroPurityViolation(t *testing.T) {
	src := `
@macro bad IN view[a:DWORD] OUT view[c:DWORD] TB[len=0] {
    TB[start=0,len=0] set.DWORD 1 OUT MB[start=5,len=4]
}
`
	if _, _, err := Compile(src); err == nil {
		t.Fatalf("expected macro purity error for hardcoded MB")
	}
}

func TestLinkOffsetMerge(t *testing.T) {
	main, err := Parse("TB[start=0,len=0] set.DWORD 1 OUT MB[start=100,len=4]\n")
	if err != nil {
		t.Fatalf("parse main: %v", err)
	}
	mod, err := Parse("TB[start=5,len=1] set.DWORD 2 OUT MB[start=200,len=4]\n")
	if err != nil {
		t.Fatalf("parse mod: %v", err)
	}
	OffsetProgram(mod, 100, 0x1000)
	if mod.Stmts[0].TB.Start != 105 {
		t.Fatalf("time offset: got %d", mod.Stmts[0].TB.Start)
	}
	if mod.Stmts[0].Out[0].Start != 0x1000+200 {
		t.Fatalf("addr offset: got %d", mod.Stmts[0].Out[0].Start)
	}
	merged, err := MergePrograms(main, mod)
	if err != nil {
		t.Fatalf("merge: %v", err)
	}
	_, instrs, err := Compile(Unparse(merged))
	if err != nil {
		t.Fatalf("compile merged: %v", err)
	}
	m, err := Run(instrs)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if m.readUint(100, 4) != 1 {
		t.Fatalf("main value: got %d", m.readUint(100, 4))
	}
	if m.readUint(0x1000+200, 4) != 2 {
		t.Fatalf("mod value: got %d", m.readUint(0x1000+200, 4))
	}
}

func TestSpecImplConsistency(t *testing.T) {
	spec, err := Parse(`@@spec
@macro add3 IN view[a:DWORD, b:DWORD] OUT view[c:DWORD, ovf:FLAG] TB[len=0]
`)
	if err != nil {
		t.Fatalf("Parse spec: %v", err)
	}
	impl, err := Parse(`@macro add3 IN view[a:DWORD, b:DWORD] OUT view[c:DWORD, ovf:FLAG] TB[len=0] {
    TB[start=0,len=0] ADD.DWORD IN MB[IN] OUT MB[OUT]
}
`)
	if err != nil {
		t.Fatalf("Parse impl: %v", err)
	}
	if err := CheckSpecImpl(spec, impl); err != nil {
		t.Fatalf("expected consistent, got %v", err)
	}
}

func TestSpecImplMismatch(t *testing.T) {
	spec, _ := Parse(`@@spec
@macro add3 IN view[a:DWORD, b:DWORD] OUT view[c:DWORD, ovf:FLAG] TB[len=0]
`)
	impl, _ := Parse(`@macro add3 IN view[a:QWORD, b:QWORD] OUT view[c:QWORD, ovf:FLAG] TB[len=0] {
    TB[start=0,len=0] ADD.QWORD IN MB[IN] OUT MB[OUT]
}
`)
	if err := CheckSpecImpl(spec, impl); err == nil {
		t.Fatalf("expected mismatch error")
	}
}
