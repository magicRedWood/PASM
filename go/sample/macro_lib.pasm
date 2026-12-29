; 宏库：double a = a + a
@macro double IN view[a:DWORD] OUT view[c:DWORD] TB[len=0] {
    @private packed = view[x:DWORD, y:DWORD]
    @private sum = view[s:DWORD, ovf:FLAG]
    TB[start=0,len=0] cp IN MB[a] OUT MB[packed.x]
    TB[start=0,len=0] cp IN MB[a] OUT MB[packed.y]
    TB[start=0,len=0] ADD.DWORD IN MB[packed] OUT MB[sum]
    TB[start=0,len=0] cp IN MB[sum.s] OUT MB[OUT]
}
