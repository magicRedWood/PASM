@@inc_ver(1.0)
delta_t=01.ms

; 演示 PASM v2 新特性：标注、注释、并行指令、beat 新语法（单一共享内存 SM）
beat main {
    ; ---- 标量加法：SM[2] = SM[0] + SM[1] ----
    @rearrange(false)
    set SM[0] 10
    set SM[1] 20
    OP[ADD] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]

    ; ---- 并行加法：SM[10..13] = SM[20..23] + SM[30..33] ----
    set SM[20] 1
    set SM[21] 2
    set SM[22] 3
    set SM[23] 4
    set SM[30] 10
    set SM[31] 20
    set SM[32] 30
    set SM[33] 40
    PARALLEL.OP[ADD(BYTE,BYTE->BYTE),count=4] SM[start=20,len=4] SM[start=30,len=4] SM[start=10,len=4]

    ; ---- 归约求和：SM[4] = SUM(SM[20..23]) ----
    REDUCE.OP[SUM(BYTE->WORD),count=4,init=0] SM[start=20,len=4] SM[start=4,len=1]

    NEXT second
}

; beat 新语法：带冒号与结尾分号
beat second: {
    set SM[3] 99

    ; ---- 浮点演示：SM[5] = 1.5 + 2.5 = 4.0 ----
    set SM[50] 1.5
    set SM[51] 2.5
    OP[FADD] SM[start=50,len=1] SM[start=51,len=1] SM[start=5,len=1]

    ; ---- 浮点归约：SM[6] = FSUM(1.0, 2.0, 3.0, 4.0) = 10.0 ----
    set SM[60] 1.0
    set SM[61] 2.0
    set SM[62] 3.0
    set SM[63] 4.0
    REDUCE.OP[FSUM(F32->F32),count=4] SM[start=60,len=4] SM[start=6,len=1]

    HALT
};
