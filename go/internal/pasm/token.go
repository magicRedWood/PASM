package pasm

import "fmt"

// TokKind 词法单元类别。
type TokKind int

const (
	TokEOF TokKind = iota
	TokIdent
	TokInt
	TokHex
	TokFloat
	TokPunct
)

// Tok 一个词法单元。
type Tok struct {
	Kind TokKind
	Val  string
	Line int
}

func (t Tok) String() string {
	switch t.Kind {
	case TokEOF:
		return "EOF"
	case TokIdent:
		return fmt.Sprintf("ident %q", t.Val)
	case TokInt:
		return fmt.Sprintf("int %q", t.Val)
	case TokHex:
		return fmt.Sprintf("hex %q", t.Val)
	case TokFloat:
		return fmt.Sprintf("float %q", t.Val)
	case TokPunct:
		return fmt.Sprintf("%q", t.Val)
	}
	return "?"
}
