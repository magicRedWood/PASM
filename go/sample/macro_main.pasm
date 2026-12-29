; 主程序：6 * 3 = 18，调用 @scale 宏
@macro scale IN view[a:DWORD, k:DWORD] OUT view[c:DWORD] TB[len=0] {
    @private full = view[prod:DWORD, ovf:FLAG]
    TB[start=0,len=0] MUL.DWORD IN MB[IN] OUT MB[full]
    TB[start=0,len=0] cp IN MB[full.prod] OUT MB[OUT]
}
TB[start=0,len=0] set.DWORD 6 OUT MB[start=100,len=4]
TB[start=0,len=0] set.DWORD 3 OUT MB[start=104,len=4]
TB[start=0,len=0] @scale IN MB[start=100,len=8] OUT MB[start=108,len=4]
