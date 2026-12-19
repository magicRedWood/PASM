; matmul_macro.pasm —— 用 @macro + @private 封装完整「点积」的矩阵乘法
;
; 与 matmul.pasm 同样的 2×2 例子。@private 私有临时区让宏能封装「乘 + 归约」完整点积：
; 私有区 prod 既读又写，每次宏调用由链接器/展开器分配独立地址，互不冲突。
delta_t=1.us

@macro dot(in a_row, in b_col, out dst) {
    @private prod = 2
    PARALLEL.OP[MUL(BYTE,BYTE->WORD),count=2] SM[start=a_row,len=2] SM[start=b_col,len=2] SM[start=prod,len=2]
    REDUCE.OP[SUM(WORD->WORD),count=2] SM[start=prod,len=2] SM[start=dst,len=1]
}

beat matmul {
    ; ---- 初始化 A / B ----
    set SM[0] 1
    set SM[1] 2
    set SM[2] 3
    set SM[3] 4
    set SM[10] 5
    set SM[11] 6
    set SM[12] 7
    set SM[13] 8

    ; ---- 收集 B 的两列到连续区 ----
    cp SM[start=10,len=1] SM[start=30,len=1]
    cp SM[start=12,len=1] SM[start=31,len=1]
    cp SM[start=11,len=1] SM[start=32,len=1]
    cp SM[start=13,len=1] SM[start=33,len=1]

    ; ---- 点积（完整封装在宏里）----
    @dot(0, 30, 20)   ; C[0][0] = 19
    @dot(0, 32, 21)   ; C[0][1] = 22
    @dot(2, 30, 22)   ; C[1][0] = 43
    @dot(2, 32, 23)   ; C[1][1] = 50

    HALT
}
