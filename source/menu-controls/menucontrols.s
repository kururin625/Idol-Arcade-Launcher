# Menu controls: navigate the game's menus with WASD / the arrow keys and the
# mouse. Lives are left alone.
#
# The menus have no cursor: each of the nine cabinet buttons picks the item
# drawn above it, Decision confirms and Cancel goes back. The game lights the
# buttons that do something on the current screen and lights the highlighted
# item brightest, and that lamp data tells this code where the highlight is
# and which buttons have items.
#
# SifacPatch turns keys into cabinet buttons by polling GetAsyncKeyState, so
# this code replaces that import inside SifacPatch with hook_gaks: to press a
# button it reports the key bound to that button as held for a moment, and
# while a menu is up it hides bound keys that are used for navigating (A, S,
# D...).
#
# Built by build.py (GNU as / ld) into idolarcade/menucontrols_code.py.
# The launcher fills in the config block at the start of the section.

        .intel_syntax noprefix

# Game addresses (IAT_*, GAME_HWND, REPORT, VT_*) are given to the linker by
# build.py. REPORT: the output report the game sends to the I/O board; the
# lamps of buttons 1-9 are the bytes at lamp_at (0 off, 0x20 lit, 0xff the
# highlighted item).

        .set INJECT_MS, 90          # how long an injected press is held
        .set REPEAT_FIRST, 400      # key repeat for left/right
        .set REPEAT_NEXT, 150
        .set PAGE_MS, 300           # after turning a page, wait before picking its end item
        .set LIT, 0x20
        .set HIGHLIGHT, 0xff

        .text
base:
# ---- config, filled in by the launcher -------------------------------------
cfg_vk_lane:    .byte 0,0,0,0,0,0,0,0,0     # +0x00: keys bound to buttons 1-9
cfg_vk_decide:  .byte 0                     # +0x09: key bound to Decision
cfg_vk_cancel:  .byte 0                     # +0x0a: key bound to Cancel
        .org base + 0x10
cfg_swallow:    .byte 0,0,0,0,0,0,0,0       # +0x10: bound keys hidden in menus (0 ends)

# ---- state --------------------------------------------------------------------
        .org base + 0x40
st_installed:   .long 0
st_pending:     .long 0         # after a page turn: 1 pick the first item, 2 the last
st_mask:        .long -1        # navigation keys held at the last tick
st_inject_vk:   .long 0
st_in_menu:     .long 0
        .balign 8
st_last:        .quad 0         # GetTickCount64 at the last tick
st_inject_until:.quad 0
st_repeat_at:   .quad 0
p_gaks:         .quad 0
p_tick:         .quad 0
p_fg:           .quad 0
p_gcr:          .quad 0
p_gmhex:        .quad 0
p_vp:           .quad 0
st_pending_at:  .quad 0
live_obj:       .quad 0         # the rhythm game, while it exists
st_iat_slot:    .quad 0
rect:           .long 0,0,0,0
sp_base:        .quad 0         # SifacPatch's module
p_xigs:         .quad 0         # the XInputGetState SifacPatch uses
st_xi_slot:     .quad 0         # where SifacPatch keeps it (now pointing at hook_xigs)
st_xi_next:     .quad 0         # when to look for it again
st_pad:         .long 0         # directions held on the controller (bits as in nav_tick)

        .org base + 0x100
w_kernel32:     .short 'k','e','r','n','e','l','3','2','.','d','l','l',0
w_user32:       .short 'u','s','e','r','3','2','.','d','l','l',0
s_gmhex:        .asciz "GetModuleHandleExW"
s_vp:           .asciz "VirtualProtect"
s_tick:         .asciz "GetTickCount64"
s_gaks:         .asciz "GetAsyncKeyState"
s_fg:           .asciz "GetForegroundWindow"
s_gcr:          .asciz "GetClientRect"
s_xigs:         .asciz "XInputGetState"
        .balign 2
w_xi14:         .short 'x','i','n','p','u','t','1','_','4','.','d','l','l',0
w_xi13:         .short 'x','i','n','p','u','t','1','_','3','.','d','l','l',0
w_xi910:        .short 'x','i','n','p','u','t','9','_','1','_','0','.','d','l','l',0

        .balign 16
# ---- install: once, at start-up -------------------------------------------------
install:
        push rbx
        push rsi
        push rdi
        sub rsp, 0x30
        cmp dword ptr [rip + st_installed], 0
        jne .Li_done
        mov dword ptr [rip + st_installed], 1

        lea rcx, [rip + w_kernel32]
        call qword ptr [rip + IAT_GetModuleHandleW]
        test rax, rax
        jz .Li_done
        mov rbx, rax
        mov rcx, rbx
        lea rdx, [rip + s_gmhex]
        call qword ptr [rip + IAT_GetProcAddress]
        mov [rip + p_gmhex], rax
        mov rcx, rbx
        lea rdx, [rip + s_vp]
        call qword ptr [rip + IAT_GetProcAddress]
        mov [rip + p_vp], rax
        mov rcx, rbx
        lea rdx, [rip + s_tick]
        call qword ptr [rip + IAT_GetProcAddress]
        mov [rip + p_tick], rax

        lea rcx, [rip + w_user32]
        call qword ptr [rip + IAT_GetModuleHandleW]
        test rax, rax
        jz .Li_done
        mov rbx, rax
        mov rcx, rbx
        lea rdx, [rip + s_gaks]
        call qword ptr [rip + IAT_GetProcAddress]
        mov [rip + p_gaks], rax
        mov rcx, rbx
        lea rdx, [rip + s_fg]
        call qword ptr [rip + IAT_GetProcAddress]
        mov [rip + p_fg], rax
        mov rcx, rbx
        lea rdx, [rip + s_gcr]
        call qword ptr [rip + IAT_GetProcAddress]
        mov [rip + p_gcr], rax

        xor eax, eax                    # all of them, or nothing
        cmp [rip + p_gmhex], rax
        je .Li_done
        cmp [rip + p_vp], rax
        je .Li_done
        cmp [rip + p_tick], rax
        je .Li_done
        cmp [rip + p_gaks], rax
        je .Li_done
        cmp [rip + p_fg], rax
        je .Li_done
        cmp [rip + p_gcr], rax
        je .Li_done

        # SifacPatch's module: the one the game's WinUsbReadPipe import points into
        mov qword ptr [rsp + 0x28], 0
        mov ecx, 6                      # FROM_ADDRESS | UNCHANGED_REFCOUNT
        mov rdx, [rip + IAT_WinUsbReadPipe]
        lea r8, [rsp + 0x28]
        call qword ptr [rip + p_gmhex]
        mov rbx, [rsp + 0x28]
        test rbx, rbx
        jz .Li_done
        cmp word ptr [rbx], 0x5a4d      # MZ
        jne .Li_done
        mov eax, [rbx + 0x3c]
        lea rdx, [rbx + rax]
        cmp dword ptr [rdx], 0x4550     # PE
        jne .Li_done
        cmp word ptr [rdx + 0x18], 0x20b
        jne .Li_done
        mov [rip + sp_base], rbx
        mov eax, [rdx + 0xe8]           # import address table: rva, size
        mov ecx, [rdx + 0xec]
        test eax, eax
        jz .Li_done
        lea rsi, [rbx + rax]
        lea rdi, [rsi + rcx]
        mov rax, [rip + p_gaks]
.Li_scan:
        cmp rsi, rdi
        jae .Li_done
        cmp [rsi], rax
        je .Li_found
        add rsi, 8
        jmp .Li_scan
.Li_found:
        mov [rip + st_iat_slot], rsi
        mov rcx, rsi
        mov edx, 8
        mov r8d, 4                      # PAGE_READWRITE
        lea r9, [rsp + 0x28]
        call qword ptr [rip + p_vp]
        test eax, eax
        jz .Li_done
        lea rax, [rip + hook_gaks]
        mov [rsi], rax
        mov rcx, rsi
        mov edx, 8
        mov r8d, [rsp + 0x28]
        lea r9, [rsp + 0x2c]
        call qword ptr [rip + p_vp]
.Li_done:
        add rsp, 0x30
        pop rdi
        pop rsi
        pop rbx
        ret

# ---- SifacPatch's GetAsyncKeyState ------------------------------------------------
hook_gaks:
        push rbx
        sub rsp, 0x20
        mov ebx, ecx
        call nav_tick
        mov ecx, ebx
        call qword ptr [rip + p_gaks]
        cmp dword ptr [rip + st_in_menu], 0
        je .Lg_ret
        cmp ebx, [rip + st_inject_vk]   # a press we are making
        jne .Lg_swallow
        mov rdx, [rip + st_inject_until]
        cmp rdx, [rip + st_last]
        jbe .Lg_swallow
        or eax, 0x8001
        jmp .Lg_ret
.Lg_swallow:                            # keys that navigate menus press nothing
        lea rdx, [rip + cfg_swallow]
        mov ecx, 8
.Lg_sloop:
        movzx r8d, byte ptr [rdx]
        test r8d, r8d
        jz .Lg_ret
        cmp r8d, ebx
        je .Lg_zero
        inc rdx
        dec ecx
        jnz .Lg_sloop
        jmp .Lg_ret
.Lg_zero:
        xor eax, eax
.Lg_ret:
        add rsp, 0x20
        pop rbx
        ret

# ---- SifacPatch's XInputGetState ----------------------------------------------
# SifacPatch loads XInput itself and keeps XInputGetState in a variable;
# find_xigs points that variable here. In menus the controller's D-pad and
# left stick move around, A confirms and B goes back (st_pad); SifacPatch
# sees none of these there, nor X and Y, so they press no cabinet button
# (like A / S / D on the keyboard).
        .set STICK, 16000
hook_xigs:
        push rbx
        push rsi
        sub rsp, 0x28
        mov rsi, rdx
        call qword ptr [rip + p_xigs]
        mov ebx, eax
        xor edx, edx
        test eax, eax
        jnz .Lx_store                   # no controller
        movzx ecx, word ptr [rsi + 4]   # wButtons: D-pad up 1, down 2, left 4, right 8
        test ecx, 4
        jz 1f
        or edx, 0x01
1:      test ecx, 8
        jz 1f
        or edx, 0x02
1:      test ecx, 1
        jz 1f
        or edx, 0x04
1:      test ecx, 2
        jz 1f
        or edx, 0x08
1:      movsx eax, word ptr [rsi + 8]   # left stick x
        cmp eax, -STICK
        jg 1f
        or edx, 0x01
1:      cmp eax, STICK
        jl 1f
        or edx, 0x02
1:      movsx eax, word ptr [rsi + 10]  # left stick y (up is positive)
        cmp eax, STICK
        jl 1f
        or edx, 0x04
1:      cmp eax, -STICK
        jg 1f
        or edx, 0x08
1:      test ecx, 0x1000                # A: confirm
        jz 1f
        or edx, 0x40
1:      test ecx, 0x2000                # B: back
        jz 1f
        or edx, 0x80
1:      cmp dword ptr [rip + st_in_menu], 0
        je .Lx_store
        and word ptr [rsi + 4], 0x0ff0  # in menus: hide the D-pad, A, B, X, Y and the left stick
        mov dword ptr [rsi + 8], 0
.Lx_store:
        mov [rip + st_pad], edx
        mov eax, ebx
        add rsp, 0x28
        pop rsi
        pop rbx
        ret

# find_xigs: look in SifacPatch's writable sections for the XInputGetState it
# loaded (from xinput1_4, 1_3 or 9_1_0) and point that variable at hook_xigs.
find_xigs:
        push rbx
        push rsi
        push rdi
        push r12
        push r13
        sub rsp, 0x20
        cmp qword ptr [rip + sp_base], 0
        je .Lf_out
        lea r12, [rip + w_xi14]
        call .Lf_try
        lea r12, [rip + w_xi13]
        call .Lf_try
        lea r12, [rip + w_xi910]
        call .Lf_try
.Lf_out:
        add rsp, 0x20
        pop r13
        pop r12
        pop rdi
        pop rsi
        pop rbx
        ret
.Lf_try:                                # r12 = module name; stack is aligned here
        sub rsp, 0x28
        cmp qword ptr [rip + st_xi_slot], 0
        jne .Lt_out
        mov rcx, r12
        call qword ptr [rip + IAT_GetModuleHandleW]
        test rax, rax
        jz .Lt_out
        mov rcx, rax
        lea rdx, [rip + s_xigs]
        call qword ptr [rip + IAT_GetProcAddress]
        test rax, rax
        jz .Lt_out
        mov r13, rax                    # the function to look for
        mov rbx, [rip + sp_base]
        mov eax, [rbx + 0x3c]
        add rax, rbx                    # NT headers
        movzx ecx, word ptr [rax + 6]   # number of sections
        movzx edx, word ptr [rax + 0x14]
        lea rsi, [rax + rdx + 0x18]     # first section header
.Lt_sec:
        test ecx, ecx
        jz .Lt_out
        test dword ptr [rsi + 0x24], 0x80000000     # writable
        jz .Lt_next
        mov edi, [rsi + 0xc]
        add rdi, rbx                    # section start
        mov edx, [rsi + 8]
        and edx, -8
        lea r8, [rdi + rdx]             # end
.Lt_scan:
        cmp rdi, r8
        jae .Lt_next
        cmp [rdi], r13
        je .Lt_found
        add rdi, 8
        jmp .Lt_scan
.Lt_next:
        add rsi, 0x28
        dec ecx
        jmp .Lt_sec
.Lt_found:
        mov [rip + p_xigs], r13
        lea rax, [rip + hook_xigs]
        mov [rdi], rax
        mov [rip + st_xi_slot], rdi
.Lt_out:
        add rsp, 0x28
        ret

# ---- lamps ----------------------------------------------------------------------
# lamp(ecx = button 1-9) -> eax = its lamp byte
lamp:
        lea rax, [rip + lamp_at - 1]
        movzx eax, byte ptr [rax + rcx]
        add rax, [rip + p_report]
        movzx eax, byte ptr [rax]
        ret
p_report:       .quad REPORT
lamp_at:        .byte 0x1c, 0x1d, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26
        .balign 16

# highlighted() -> eax = the bottom-row button (3-7) lit as highlighted, or 0
highlighted:
        mov ecx, 3
1:      call lamp
        cmp eax, HIGHLIGHT
        je 2f
        inc ecx
        cmp ecx, 7
        jbe 1b
        xor eax, eax
        ret
2:      mov eax, ecx
        ret

# lit_from(ecx = start, edx = step +1/-1) -> eax = the first lit bottom-row
# button from start on (start included), or 0
lit_from:
1:      cmp ecx, 3
        jb 3f
        cmp ecx, 7
        ja 3f
        call lamp
        test eax, eax
        jnz 2f
        add ecx, edx
        jmp 1b
2:      mov eax, ecx
        ret
3:      xor eax, eax
        ret

# step(ecx = +1 right / -1 left): move the highlight one item along the bottom
# row; past the end turn the page if there is one, else wrap around
step:
        push rbx
        push rsi
        sub rsp, 0x28
        mov esi, ecx                    # direction
        call highlighted
        mov ebx, eax
        test ebx, ebx
        jnz 1f
        mov ecx, 3                      # nothing highlighted: the first / last item
        mov eax, 7
        cmp esi, 0
        cmovl ecx, eax
        jmp 2f
1:      lea ecx, [rbx + rsi]
2:      mov edx, esi
        call lit_from
        test eax, eax
        jnz .Ls_press
        mov ecx, 9                      # past the end: next / previous page
        mov eax, 1
        cmp esi, 0
        cmovl ecx, eax
        mov ebx, ecx
        call lamp
        test eax, eax
        jz .Ls_wrap
        mov ecx, ebx
        call press_lane
        mov eax, 1                      # then the item at the near end of the new page
        mov ecx, 2
        cmp esi, 0
        cmovl eax, ecx
        mov [rip + st_pending], eax
        mov rax, [rip + st_last]
        add rax, PAGE_MS
        mov [rip + st_pending_at], rax
        jmp .Ls_out
.Ls_wrap:
        mov ecx, 3
        mov eax, 7
        cmp esi, 0
        cmovl ecx, eax
        mov edx, esi
        call lit_from
        test eax, eax
        jz .Ls_out
.Ls_press:
        mov ecx, eax
        call press_lane
.Ls_out:
        add rsp, 0x28
        pop rsi
        pop rbx
        ret

# ---- the navigation itself (on SifacPatch's polling thread) ---------------------
# bit 0 left, 1 right, 2 up, 3 down, 4 left mouse, 5 right mouse,
# 6 controller A (confirm), 7 controller B (back)
        .macro KEY vk, bit
        mov ecx, \vk
        call qword ptr [rip + p_gaks]
        test ax, 0x8000
        jz 1f
        or r14d, \bit
1:
        .endm

nav_tick:
        push rbx
        push rsi
        push rdi
        push r12
        push r13
        push r14
        push r15
        sub rsp, 0x40
        call qword ptr [rip + p_tick]
        mov r12, rax
        sub rax, [rip + st_last]
        cmp rax, 8
        jb .Ln_out
        mov [rip + st_last], r12

        cmp qword ptr [rip + st_xi_slot], 0     # SifacPatch loads XInput at its first poll
        jne 1f
        cmp r12, [rip + st_xi_next]
        jb 1f
        lea rax, [r12 + 500]
        mov [rip + st_xi_next], rax
        call find_xigs
1:
        xor r13d, r13d
        cmp qword ptr [rip + live_obj], 0
        jne .Ln_mode
        call qword ptr [rip + p_fg]
        cmp rax, [rip + GAME_HWND]
        jne .Ln_mode
        mov r13d, 1
.Ln_mode:
        mov [rip + st_in_menu], r13d
        test r13d, r13d
        jnz .Ln_menu
        mov dword ptr [rip + st_mask], -1   # no edges from keys already held on return
        mov qword ptr [rip + st_inject_until], 0
        mov dword ptr [rip + st_pending], 0
        jmp .Ln_out

.Ln_menu:
        xor r14d, r14d
        KEY 0x41, 0x01                  # A
        KEY 0x25, 0x01                  # left
        KEY 0x44, 0x02                  # D
        KEY 0x27, 0x02                  # right
        KEY 0x57, 0x04                  # W
        KEY 0x26, 0x04                  # up
        KEY 0x53, 0x08                  # S
        KEY 0x28, 0x08                  # down
        KEY 0x01, 0x10                  # left mouse button
        KEY 0x02, 0x20                  # right mouse button
        or r14d, [rip + st_pad]         # controller D-pad / left stick

        mov rax, [rip + st_inject_until]    # one press at a time: keys pressed
        cmp rax, r12                    # meanwhile count once it is over
        ja .Ln_out

        mov eax, [rip + st_mask]        # r15 = keys that went down since the last tick
        not eax
        and eax, r14d
        mov r15d, eax
        mov [rip + st_mask], r14d

        mov eax, [rip + st_pending]     # finish a page turn
        test eax, eax
        jz .Ln_repeat
        cmp r12, [rip + st_pending_at]
        jb .Ln_out
        mov dword ptr [rip + st_pending], 0
        mov ecx, 3
        mov edx, 1
        cmp eax, 1
        je 1f
        mov ecx, 7
        mov edx, -1
1:      call lit_from
        test eax, eax
        jz .Ln_out
        mov ebx, eax
        mov ecx, eax
        call lamp
        cmp eax, HIGHLIGHT
        je .Ln_out
        mov ecx, ebx
        call press_lane
        jmp .Ln_out

.Ln_repeat:
        test r14d, 3                    # left / right repeat while held
        jz .Ln_left
        test r15d, 3
        jz .Ln_rep
        lea rax, [r12 + REPEAT_FIRST]
        mov [rip + st_repeat_at], rax
        jmp .Ln_left
.Ln_rep:
        cmp r12, [rip + st_repeat_at]
        jb .Ln_left
        lea rax, [r12 + REPEAT_NEXT]
        mov [rip + st_repeat_at], rax
        mov eax, r14d
        and eax, 3
        or r15d, eax

.Ln_left:
        test r15d, 0x01
        jz .Ln_right
        mov ecx, -1
        call step
        jmp .Ln_out
.Ln_right:
        test r15d, 0x02
        jz .Ln_up
        mov ecx, 1
        call step
        jmp .Ln_out
.Ln_up:                                 # previous / next page, where there are pages
        test r15d, 0x04
        jz .Ln_down
        mov ecx, 1
        jmp .Ln_page
.Ln_down:
        test r15d, 0x08
        jz .Ln_rmb
        mov ecx, 9
.Ln_page:
        mov ebx, ecx
        call lamp
        test eax, eax
        jz .Ln_out
        mov ecx, ebx
        call press_lane
        jmp .Ln_out
.Ln_rmb:
        test r15d, 0x40                 # controller A
        jz 1f
        call press_decide
        jmp .Ln_out
1:      test r15d, 0x80                 # controller B
        jz 1f
        movzx ecx, byte ptr [rip + cfg_vk_cancel]
        call press_vk
        jmp .Ln_out
1:      test r15d, 0x20
        jz .Ln_lmb
        movzx ecx, byte ptr [rip + cfg_vk_cancel]
        call press_vk
        jmp .Ln_out
.Ln_lmb:
        test r15d, 0x10
        jz .Ln_out
        call mouse_click
.Ln_out:
        add rsp, 0x40
        pop r15
        pop r14
        pop r13
        pop r12
        pop rdi
        pop rsi
        pop rbx
        ret

# press_lane(ecx = button 1-9) / press_vk(ecx = key): hold that key for INJECT_MS
press_lane:
        dec ecx
        cmp ecx, 9
        jae 1f
        lea rax, [rip + cfg_vk_lane]
        movzx ecx, byte ptr [rax + rcx]
        jmp press_vk
1:      ret
press_vk:
        test ecx, ecx
        jz 1f
        mov [rip + st_inject_vk], ecx
        mov rax, [rip + st_last]
        add rax, INJECT_MS
        mov [rip + st_inject_until], rax
1:      ret
press_decide:
        movzx ecx, byte ptr [rip + cfg_vk_decide]
        jmp press_vk

# a left click: the button whose item is under the cursor, by where the menus
# put their items (in a 1280x720 frame: buttons 1/2 on the left edge, 3-7 along
# the bottom, 8/9 on the right edge). Clicking the highlighted item confirms.
# While a dialog is up (no bottom-row lamp lit), its No / Yes buttons sit in
# the middle (left half = Cancel, right half = Decision), and a help page has
# its OK at the bottom centre.
mouse_click:
        push rbx
        sub rsp, 0x30
        lea rcx, [rsp + 0x20]
        call qword ptr [rip + IAT_GetCursorPos]
        test eax, eax
        jz .Lm_out
        mov rcx, [rip + GAME_HWND]
        lea rdx, [rsp + 0x20]
        call qword ptr [rip + IAT_ScreenToClient]
        test eax, eax
        jz .Lm_out
        mov rcx, [rip + GAME_HWND]
        lea rdx, [rip + rect]
        call qword ptr [rip + p_gcr]
        test eax, eax
        jz .Lm_out
        mov ecx, [rip + rect + 8]       # width
        mov r8d, [rip + rect + 12]      # height
        test ecx, ecx
        jle .Lm_out
        test r8d, r8d
        jle .Lm_out
        mov eax, [rsp + 0x20]
        test eax, eax
        js .Lm_out
        cmp eax, ecx
        jge .Lm_out
        imul eax, eax, 1280
        cdq
        idiv ecx
        mov r9d, eax                    # x in 0..1279
        mov eax, [rsp + 0x24]
        test eax, eax
        js .Lm_out
        cmp eax, r8d
        jge .Lm_out
        imul eax, eax, 720
        cdq
        idiv r8d
        mov r10d, eax                   # y in 0..719

        mov ecx, 3                      # a dialog: no item lit on the bottom row
        mov edx, 1
        call lit_from
        test eax, eax
        jnz .Lm_items
        cmp r10d, 600                   # the OK of a help page, bottom centre
        jl 1f
        cmp r9d, 500
        jl .Lm_out
        cmp r9d, 780
        jle .Lm_yes
        jmp .Lm_out
1:      cmp r10d, 360                   # No / Yes of a question
        jl .Lm_out
        cmp r10d, 470
        jg .Lm_out
        cmp r9d, 380
        jl .Lm_out
        cmp r9d, 900
        jg .Lm_out
        cmp r9d, 640
        jge .Lm_yes
        movzx ecx, byte ptr [rip + cfg_vk_cancel]
        call press_vk
        jmp .Lm_out
.Lm_yes:
        call press_decide
        jmp .Lm_out

.Lm_items:
        cmp r10d, 500                   # bottom row: buttons 3-7, 180 px apart from x=280
        jl .Lm_sides
        cmp r9d, 190
        jl .Lm_sides
        cmp r9d, 1090
        jge .Lm_sides
        lea eax, [r9 - 190]
        xor edx, edx
        mov ecx, 180
        div ecx
        lea ebx, [rax + 3]
        mov ecx, ebx
        call lamp
        test eax, eax
        jz .Lm_out
        cmp eax, HIGHLIGHT
        je .Lm_yes
        mov ecx, ebx
        call press_lane
        jmp .Lm_out
.Lm_sides:
        cmp r9d, 220
        jge .Lm_right
        mov ebx, 1
        cmp r10d, 200
        jl .Lm_side
        cmp r10d, 460
        jg .Lm_out
        mov ebx, 2
        jmp .Lm_side
.Lm_right:
        cmp r9d, 1060
        jle .Lm_out
        mov ebx, 9
        cmp r10d, 200
        jl .Lm_side
        cmp r10d, 460
        jg .Lm_out
        mov ebx, 8
.Lm_side:
        mov ecx, ebx
        call lamp
        test eax, eax
        jz .Lm_out
        mov ecx, ebx
        call press_lane
.Lm_out:
        add rsp, 0x30
        pop rbx
        ret

# ---- hooks in the game ---------------------------------------------------------
# start-up (the touch screen object's constructor, run once)
hk_install:
        push rcx
        push rdx
        push r8
        push r9
        sub rsp, 0x28
        call install
        add rsp, 0x28
        pop r9
        pop r8
        pop rdx
        pop rcx
        mov [rsp + 8], rcx
        push rdi
        sub rsp, 0x30
        jmp 0x14035657a

# rhythm game made / destroyed
hk_live_ctor:
        mov [rip + live_obj], rcx
        lea rax, [rip + VT_RHYTHM_GAME]
        mov [rcx + 8], r8
        mov [rcx], rax
        jmp 0x1401461a1
hk_live_dtor:
        cmp [rip + live_obj], rcx
        jne 1f
        mov qword ptr [rip + live_obj], 0
1:      mov [rsp + 8], rbx
        push rdi
        sub rsp, 0x20
        jmp 0x1401463ca
end_of_code:
