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
