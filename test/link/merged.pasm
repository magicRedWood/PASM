@@inc_ver(1.0)
delta_t=1.us
beat init {
    set SM[0] 10
    NEXT work
}
beat work {
    set SM[1] 20
    HALT
}
delay 1500
beat lib_step {
    set SM[65636] 5
    OP[ADD(DWORD,DWORD->DWORD)] SM[start=65636,len=1] SM[start=65636,len=1] SM[start=65637,len=1]
}
