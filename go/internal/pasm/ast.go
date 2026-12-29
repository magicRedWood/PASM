package pasm

// Annotation 文件级标注（@@name(args)）。
type Annotation struct {
	Name string
	Args []string
}

// TB 时间块：TB[start=t, len=n]，τ=1ns。
type TB struct {
	Start int
	Len   int
}

// MB 内存块引用。
// 具体地址：MB[start=a, len=n]（IsSym=false，Start/Len 为字节）；
// 符号引用：MB[name] 或 MB[name.slot]（IsSym=true，Sym 为完整符号名，宏 body 内引用）。
type MB struct {
	IsSym   bool
	Sym     string
	Start   int
	Len     int
	SelfOff bool // 地址含 +self（核号偏移）
}

// Const set 的常量值。
type Const struct {
	IsFloat bool
	Int     int64
	Float   float64
}

// StmtKind 语句类别。
type StmtKind int

const (
	StmtOP      StmtKind = iota // <op>.<t> IN MB OUT MB（标量运算）
	StmtCP                      // cp IN MB OUT MB
	StmtSet                     // set.<t> <const> OUT MB
	StmtCall                    // @name IN MB OUT MB
	StmtPar                     // PARALLEL.OP[<op>.<t>] IN MB OUT MB
	StmtReduce                  // REDUCE.OP[<op>.<t>] IN MB OUT MB
	StmtJmp                     // JMP label
	StmtBez                     // BEZ.<t> MB label
	StmtBnez                    // BNEZ.<t> MB label
	StmtHalt                    // HALT
	StmtFAA                     // FAA.<t> MB MB（原子加）
	StmtCAS                     // CAS.<t> MB MB MB（原子比较交换）
	StmtBarrier                 // BARRIER
)

// Stmt 一条（可能带 TB 前缀的）语句。
type Stmt struct {
	Kind  StmtKind
	TB    *TB // nil = 缺省 TB[start=0,len=0]
	Op    string
	Name  string // StmtCall
	Label string // StmtJmp / StmtBez / StmtBnez 目标标签
	In    []*MB
	Out   []*MB
	Const Const // StmtSet
}

// Macro 宏指令定义：签名（IN/OUT 视图 + TB）+（可选）body。
type Macro struct {
	Name     string
	In       []Slot            // 输入视图槽
	Out      []Slot            // 输出视图槽
	TBLen    int
	HasTB    bool
	Body     []*Stmt
	Privates map[string][]Slot // 私有临时区：名字 -> 视图
	Line     int
}

// Program 一个 PASM 源文件。
type Program struct {
	FileAnnots []Annotation
	Spec       bool
	NumCores   int
	OrderAuto  bool
	Macros     []*Macro
	Stmts      []*Stmt
	Labels     map[string]int // 标签 -> 源语句下标（标签在展开前指向下一条语句）
}
