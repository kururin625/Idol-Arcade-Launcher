# Goodbye screen on quit: closing the game's window (Alt+F4, the close
# button...) during a play first saves the player's data and shows the
# equipped member's "See you next time!" screen, then the game closes.
#
# The game's own end of a play goes to the scene scClosing, which ends the
# card session (the NESYS end sequence: the save) and shows the goodbye
# screen. This code makes the current scene end the way the game ends it when
# a play is over, so the game itself goes on to scClosing; when scClosing is
# done, the window is destroyed and the game shuts down as before.
#
#   * WM_CLOSE in the window procedure: during a play (the menus scSetup, a
#     live scGame, scTravel) the close is held back; anywhere else (title,
#     attract demo, test mode...), during scClosing itself, or when the window
#     was already asked to close once, the window closes at once as before.
#   * Every frame: a held-back close ends the current play scene with the
#     exit code that leads to scClosing (scSetup 2, scGame 6, scTravel 5: the
#     codes these scenes give at the end of a play). scClosing saves first
#     (it waits for the card session to end before its goodbye), then shows
#     the goodbye; it would then wait for the card to be taken out, so once
#     the member's goodbye voice line and the music are over (no sound
#     player busy) and AFTER_VOICE_MS more have passed, DestroyWindow.
#     If scClosing has not started after TIMEOUT_MS, the window closes
#     anyway; so it does if no voice starts within NO_VOICE_MS of the goodbye
#     or the sound has not stopped after VOICE_MAX_MS.
#
# scClosing +0x58: its Closing object, whose +0x78 is its step; from step 12 on
# the goodbye ("See you next time!") runs, after the save (steps 2-3).
#
# Scenes (scBase): +0x00 vtable, +0x20 byte "exit now", +0x30 state
# (1 start, 2 running, 3.. ending), +0x38 exit code. The scene manager is at
# [APP + 0x30]; its +0x08 is the current scene.
#
# Built by build.py (GNU as / ld) into idolarcade/quitscreen_code.py.

        .intel_syntax noprefix

        .set WM_CLOSE, 0x10
        .set TIMEOUT_MS, 30000
        .set GOODBYE_STEP, 12
        .set AFTER_VOICE_MS, 700
        .set NO_VOICE_MS, 8000
        .set VOICE_MAX_MS, 30000

        .text
base:
# ---- state ----------------------------------------------------------------------
st_pending:     .byte 0         # 1 while a held-back close is in progress
st_closing:     .byte 0         # scClosing has been seen since then
st_phase:       .byte 0         # goodbye: 0 not yet, 1 waiting for sound, 2 sound playing, 3 all quiet
        .balign 4
st_start:       .long 0         # timeGetTime when the close came
st_t0:          .long 0         # when the goodbye started
st_t1:          .long 0         # when the voice ended
        .balign 8
st_hwnd:        .quad 0
st_forced:      .quad 0         # the scene last told to end

        .balign 16
# Current scene (or 0) in rax. Uses rax only.
current_scene:
        mov rax, QWORD PTR [rip + APP_SCENE_MGR]
        test rax, rax
        jz 1f
        mov rax, QWORD PTR [rax + 0x8]
1:      ret

# Exit code that takes the scene in rcx to scClosing, in eax; 0 if it is not a
# play scene.
play_exit_code:
        mov rdx, QWORD PTR [rcx]
        mov eax, 2
        lea r8, [rip + VT_SC_SETUP]
        cmp rdx, r8
        je 1f
        mov eax, 6
        lea r8, [rip + VT_SC_GAME]
        cmp rdx, r8
        je 1f
        mov eax, 5
        lea r8, [rip + VT_SC_TRAVEL]
        cmp rdx, r8
        je 1f
        xor eax, eax
1:      ret

# ---- window procedure, at 0x140264a81 (cmp ebx, 2 / je WM_DESTROY) ----------------
# rdi hwnd, ebx message, rbp wParam, r14 lParam; the procedure returns
# [rsp + 0x30], which is 0 here.
wnd_hook:
        cmp ebx, WM_CLOSE
        jne wnd_other
        cmp BYTE PTR [rip + st_pending], 0
        jne wnd_default                 # asked again: close now
        call current_scene
        test rax, rax
        jz wnd_default
        mov rcx, rax
        call play_exit_code
        test eax, eax
        jz wnd_default                  # not in a play (scClosing included): close now
        mov QWORD PTR [rip + st_hwnd], rdi
        mov BYTE PTR [rip + st_pending], 1
        mov BYTE PTR [rip + st_closing], 0
        mov BYTE PTR [rip + st_phase], 0
        mov QWORD PTR [rip + st_forced], 0
        call QWORD PTR [rip + IAT_timeGetTime]
        mov DWORD PTR [rip + st_start], eax
        jmp BACK_WND_RETURN             # handled: return 0, the window stays
wnd_default:
        mov BYTE PTR [rip + st_pending], 0
        jmp BACK_WND_DEFAULT            # DefWindowProc: destroys the window
wnd_other:
        cmp ebx, 2
        je BACK_WND_DESTROY
        jmp BACK_WND_NEXT

# ---- every frame, at 0x140264cf7 (call FRAME_FN) -------------------------------------
frame_hook:
        sub rsp, 0x28
        call FRAME_FN
        cmp BYTE PTR [rip + st_pending], 0
        je frame_done
        call current_scene
        test rax, rax
        jz frame_timeout                # between scenes
        mov rcx, rax
        mov rdx, QWORD PTR [rcx]
        lea r8, [rip + VT_SC_CLOSING]
        cmp rdx, r8
        jne 1f
        mov BYTE PTR [rip + st_closing], 1
        jmp goodbye                     # the goodbye screen is running
1:      cmp BYTE PTR [rip + st_closing], 0
        jne frame_close                 # scClosing is over
        call play_exit_code
        test eax, eax
        jz frame_close                  # left the play some other way
        cmp rcx, QWORD PTR [rip + st_forced]
        je frame_timeout                # already told to end
        mov edx, DWORD PTR [rcx + 0x30]
        dec edx
        cmp edx, 1
        ja frame_timeout                # already ending by itself: wait for the next scene
        mov DWORD PTR [rcx + 0x38], eax
        mov BYTE PTR [rcx + 0x20], 1
        mov QWORD PTR [rip + st_forced], rcx
frame_timeout:
        cmp BYTE PTR [rip + st_closing], 0
        jne frame_done
        call QWORD PTR [rip + IAT_timeGetTime]
        sub eax, DWORD PTR [rip + st_start]
        cmp eax, TIMEOUT_MS
        jb frame_done
frame_close:
        mov BYTE PTR [rip + st_pending], 0
        mov rcx, QWORD PTR [rip + st_hwnd]
        call QWORD PTR [rip + IAT_DestroyWindow]
frame_done:
        add rsp, 0x28
        ret

# ---- scClosing (in rcx) is running: close once the goodbye voice line is over
goodbye:
        mov rcx, QWORD PTR [rcx + 0x58]
        test rcx, rcx
        jz frame_done
        cmp DWORD PTR [rcx + 0x78], GOODBYE_STEP
        jl frame_done                   # still saving / showing results
        call QWORD PTR [rip + IAT_timeGetTime]
        mov r8d, eax                    # now (kept in the stack slot below)
        mov DWORD PTR [rsp + 0x20], eax
        movzx edx, BYTE PTR [rip + st_phase]
        test edx, edx
        jnz 1f
        mov DWORD PTR [rip + st_t0], eax
        mov BYTE PTR [rip + st_phase], 1
        jmp frame_done
1:      call sound_idle                 # al = 1 when no voice or music is playing
        mov r8d, DWORD PTR [rsp + 0x20]
        mov edx, r8d
        sub edx, DWORD PTR [rip + st_t0]    # time since the goodbye started
        movzx ecx, BYTE PTR [rip + st_phase]
        cmp ecx, 1
        jne 2f
        test al, al                     # 1: waiting for the voice to start
        jz .Lg_playing
        cmp edx, NO_VOICE_MS
        jae frame_close
        jmp frame_done
2:      test al, al                     # 2 / 3: playing / over
        jz .Lg_playing
        cmp ecx, 3
        je 3f
        mov DWORD PTR [rip + st_t1], r8d
        mov BYTE PTR [rip + st_phase], 3
        jmp frame_done
3:      sub r8d, DWORD PTR [rip + st_t1]
        cmp r8d, AFTER_VOICE_MS
        jae frame_close
        jmp frame_done
.Lg_playing:
        mov BYTE PTR [rip + st_phase], 2
        cmp edx, VOICE_MAX_MS
        jae frame_close
        jmp frame_done

# sound_idle() -> al = 1 when no sound is playing: the members' voices, the
# background music and the effects. Asks the CRI player of every slot of every
# player of the sound manager (only players of the class that has them) for
# its status.
sound_idle:
        push rbx
        push rsi
        push rdi
        push r12
        push r13
        sub rsp, 0x20
        mov rax, QWORD PTR [rip + SOUND_MGR]
        test rax, rax
        jz .Lv_idle
        mov r12, QWORD PTR [rax + 0xc8]     # the players
        mov r13d, DWORD PTR [rax + 0xd0]    # how many
        test r12, r12
        jz .Lv_idle
.Lv_player:
        test r13d, r13d
        jz .Lv_idle
        mov rax, QWORD PTR [r12]
        test rax, rax
        jz .Lv_pnext
        lea rcx, [rip + VT_SOUND_PLAYER]
        cmp QWORD PTR [rax], rcx
        jne .Lv_pnext
        mov rbx, QWORD PTR [rax + 0x40]     # its slots (0x90 bytes each)
        mov edi, DWORD PTR [rax + 0x48]     # how many
        test rbx, rbx
        jz .Lv_pnext
.Lv_loop:
        test edi, edi
        jz .Lv_pnext
        mov rcx, QWORD PTR [rbx + 0x8]      # the slot's CRI player
        test rcx, rcx
        jz .Lv_next
        call CRI_PLAYER_STATUS              # 0 stop, 1 preparing, 2 playing, 3 ended
        dec eax
        cmp eax, 1
        jbe .Lv_busy
.Lv_next:
        add rbx, 0x90
        dec edi
        jmp .Lv_loop
.Lv_pnext:
        add r12, 8
        dec r13d
        jmp .Lv_player
.Lv_busy:
        xor eax, eax
        jmp .Lv_out
.Lv_idle:
        mov eax, 1
.Lv_out:
        add rsp, 0x20
        pop r13
        pop r12
        pop rdi
        pop rsi
        pop rbx
        ret

end_of_code:
