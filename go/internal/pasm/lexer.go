package pasm

import "fmt"

// Lex 把源文本切分为 token 流，末尾附 EOF。
// 注释以 ';' 开头到行尾；浮点形如 3.14；十六进制形如 0x2A。
func Lex(src string) ([]Tok, error) {
	var toks []Tok
	line := 1
	for i := 0; i < len(src); {
		c := src[i]
		switch {
		case c == ' ' || c == '\t' || c == '\r':
			i++
		case c == '\n':
			line++
			i++
		case c == ';':
			for i < len(src) && src[i] != '\n' {
				i++
			}
		case c == '@':
			if i+1 < len(src) && src[i+1] == '@' {
				toks = append(toks, Tok{TokPunct, "@@", line})
				i += 2
			} else {
				toks = append(toks, Tok{TokPunct, "@", line})
				i++
			}
		case c == '[' || c == ']' || c == '{' || c == '}' || c == '(' || c == ')' || c == ',' || c == '=' || c == '.' || c == '+' || c == ':':
			toks = append(toks, Tok{TokPunct, string(c), line})
			i++
		case c >= '0' && c <= '9':
			toks = append(toks, lexNumber(src, &i, line))
		case isIdentStart(c):
			j := i
			for j < len(src) && isIdentPart(src[j]) {
				j++
			}
			toks = append(toks, Tok{TokIdent, src[i:j], line})
			i = j
		default:
			return nil, fmt.Errorf("line %d: bad char %q", line, c)
		}
	}
	toks = append(toks, Tok{TokEOF, "", line})
	return toks, nil
}

func lexNumber(src string, i *int, line int) Tok {
	start := *i
	if src[start] == '0' && start+1 < len(src) && (src[start+1] == 'x' || src[start+1] == 'X') {
		*i += 2
		for *i < len(src) && isHexDigit(src[*i]) {
			*i++
		}
		return Tok{TokHex, src[start:*i], line}
	}
	for *i < len(src) && src[*i] >= '0' && src[*i] <= '9' {
		*i++
	}
	if *i < len(src) && src[*i] == '.' {
		*i++
		for *i < len(src) && src[*i] >= '0' && src[*i] <= '9' {
			*i++
		}
		return Tok{TokFloat, src[start:*i], line}
	}
	return Tok{TokInt, src[start:*i], line}
}

func isHexDigit(c byte) bool {
	return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F')
}

func isIdentStart(c byte) bool {
	return c == '_' || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')
}

func isIdentPart(c byte) bool {
	return isIdentStart(c) || (c >= '0' && c <= '9')
}
