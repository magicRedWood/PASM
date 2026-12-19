; matmul.pasm —— 2×2 矩阵乘法 C = A × B
;
; 数据布局（行主序，BYTE 位宽）：
;   A = [[1,2],[3,4]]   →  SM[0..3]
;   B = [[5,6],[7,8]]   →  SM[10..13]
;   C = A×B = [[19,22],[43,50]]  →  SM[20..23]
;
; 核心思路：C[i][j] = Σ_k A[i][k] × B[k][j]
;   A 的第 i 行是连续区间（SM[2i .. 2i+1]）；
;   但 B 的第 j 列是 stride 访问（SM[10+j], SM[12+j]），不连续——
;   PASM 只支持连续区间，所以先把 B 的列「收集」到连续区，再逐元素乘 + 归约。
;   这是 PASM 的一个固有特点：密集连续访存强、稀疏/不规则访存需显式搬移。
delta_t=1.us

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

    ; ---- 收集 B 的两列到连续区 SM[30..33] ----
    cp SM[start=10,len=1] SM[start=30,len=1]   ; B[0][0] → 列0[0]
    cp SM[start=12,len=1] SM[start=31,len=1]   ; B[1][0] → 列0[1]
    cp SM[start=11,len=1] SM[start=32,len=1]   ; B[0][1] → 列1[0]
    cp SM[start=13,len=1] SM[start=33,len=1]   ; B[1][1] → 列1[1]

    ; ---- C[0][0] = A[0][*] · B[*][0] = 1*5 + 2*7 = 19 ----
    PARALLEL.OP[MUL(BYTE,BYTE->WORD),count=2] SM[start=0,len=2] SM[start=30,len=2] SM[start=40,len=2]
    REDUCE.OP[SUM(WORD->WORD),count=2] SM[start=40,len=2] SM[start=20,len=1]

    ; ---- C[0][1] = A[0][*] · B[*][1] = 1*6 + 2*8 = 22 ----
    PARALLEL.OP[MUL(BYTE,BYTE->WORD),count=2] SM[start=0,len=2] SM[start=32,len=2] SM[start=42,len=2]
    REDUCE.OP[SUM(WORD->WORD),count=2] SM[start=42,len=2] SM[start=21,len=1]

    ; ---- C[1][0] = A[1][*] · B[*][0] = 3*5 + 4*7 = 43 ----
    PARALLEL.OP[MUL(BYTE,BYTE->WORD),count=2] SM[start=2,len=2] SM[start=30,len=2] SM[start=44,len=2]
    REDUCE.OP[SUM(WORD->WORD),count=2] SM[start=44,len=2] SM[start=22,len=1]

    ; ---- C[1][1] = A[1][*] · B[*][1] = 3*6 + 4*8 = 50 ----
    PARALLEL.OP[MUL(BYTE,BYTE->WORD),count=2] SM[start=2,len=2] SM[start=32,len=2] SM[start=46,len=2]
    REDUCE.OP[SUM(WORD->WORD),count=2] SM[start=46,len=2] SM[start=23,len=1]

    HALT
}
