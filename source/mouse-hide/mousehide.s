# Hide the mouse cursor when it is not in use: after IDLE_MS without the
# mouse moving, the cursor disappears from the game's window; moving the
# mouse brings it back.
#
# With cfg_live_only set (a launcher option) this happens only during lives:
# the cursor goes as soon as a live starts and comes back when it ends (and
# whenever the mouse moves in between, until it rests IDLE_MS again).
#
# Every frame (after the game's update, from the main loop on the window's
# thread) the cursor position is compared with the last one, and the cursor
# is then held shown or hidden. ShowCursor keeps a display count per thread
# (shown while it is 0 or more); the game itself hides the cursor in full
# screen, which left it gone for good, so this code holds the count at 0
# (shown) or -1 (hidden) every frame, whatever the game did to it.
# A live is on while its UI controller (live::UIController) exists: hooks on
# its construction and destruction keep live_obj.
#
# Built by build.py (GNU as / ld) into idolarcade/mousehide_code.py.

        .intel_syntax noprefix

        .set IDLE_MS, 3000

        .text
base:
# ---- config, filled in by the launcher -------------------------------------------
cfg_live_only:  .byte 0         # +0x00: 1 = hide only during lives
        .org base + 0x10
# ---- state ------------------------------------------------------------------------
st_hidden:      .long 0         # 1 while this code has the cursor hidden
st_moved:       .long 0         # timeGetTime when the mouse last moved
st_x:           .long 0x7fffffff    # last cursor position (none yet)
st_y:           .long 0x7fffffff
st_was_live:    .long 0
st_count:       .long 0         # the display count ShowCursor last reported (for checks)
        .balign 8
live_obj:       .quad 0         # the live's UI controller, while it exists

        .balign 16
# ---- after the game's update, at 0x140264d0b (call FRAME_FN; its result is used)
frame_hook:
        push rbx
        sub rsp, 0x30
        call FRAME_FN
        mov [rsp + 0x28], rax
        lea rcx, [rsp + 0x20]
        call qword ptr [rip + IAT_GetCursorPos]
        test eax, eax
        jz .Lh_out
        call qword ptr [rip + IAT_timeGetTime]
        mov ebx, 1                      # ebx = hiding allowed now
        cmp byte ptr [rip + cfg_live_only], 0
        je 1f
        xor ecx, ecx
        cmp qword ptr [rip + live_obj], 0
        setne cl
        mov ebx, ecx
        cmp ecx, [rip + st_was_live]
        je 1f
        mov [rip + st_was_live], ecx
        test ecx, ecx
        jz 1f
        mov edx, eax                    # a live started: hide right away
        sub edx, IDLE_MS
        mov [rip + st_moved], edx
1:      mov ecx, [rsp + 0x20]
        mov edx, [rsp + 0x24]
        cmp ecx, [rip + st_x]
        jne .Lh_moved
        cmp edx, [rip + st_y]
        jne .Lh_moved
        cmp dword ptr [rip + st_hidden], 0
        jne .Lh_hidden
        test ebx, ebx
        jz .Lh_out
        sub eax, [rip + st_moved]       # still: hide once it has been idle long enough
        cmp eax, IDLE_MS
        jb .Lh_out
        mov dword ptr [rip + st_hidden], 1
        jmp .Lh_out
.Lh_hidden:
        test ebx, ebx                   # hidden but no longer allowed (the live ended)
        jnz .Lh_out
        jmp .Lh_show
.Lh_moved:
        mov [rip + st_x], ecx
        mov [rip + st_y], edx
        mov [rip + st_moved], eax
        cmp dword ptr [rip + st_hidden], 0
        je .Lh_out
.Lh_show:
        mov dword ptr [rip + st_hidden], 0
.Lh_out:
        cmp dword ptr [rip + st_hidden], 0   # hold the display count at 0 / -1
        jne 2f
        mov ecx, 1                      # shown: one up; if that went above 0, back down
        call qword ptr [rip + IAT_ShowCursor]
        mov [rip + st_count], eax
        cmp eax, 0
        jle 3f
        xor ecx, ecx
        call qword ptr [rip + IAT_ShowCursor]
        jmp 3f
2:      xor ecx, ecx                    # hidden: one down; if that went below -1, back up
        call qword ptr [rip + IAT_ShowCursor]
        mov [rip + st_count], eax
        cmp eax, -1
        jge 3f
        mov ecx, 1
        call qword ptr [rip + IAT_ShowCursor]
3:      mov rax, [rsp + 0x28]
        add rsp, 0x30
        pop rbx
        ret

# ---- the live's UI controller is made: at 0x1401251b4 (call UI_CTOR) -------------
ctor_hook:
        mov [rip + live_obj], rcx
        jmp UI_CTOR

# ---- ...and destroyed: at 0x140144f10 (push rbx / sub rsp, 0x20) ------------------
dtor_hook:
        cmp [rip + live_obj], rcx
        jne 1f
        mov qword ptr [rip + live_obj], 0
1:      push rbx
        sub rsp, 0x20
        jmp UI_DTOR_BACK

end_of_code:
