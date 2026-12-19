@@inc_ver(1.0)
delta_t=01.ms

beat init {
    set SM[0] 10
    NEXT work
}

beat work {
    set SM[1] 20
    HALT
}
