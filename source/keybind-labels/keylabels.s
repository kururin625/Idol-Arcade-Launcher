# Keybind Labels: shows the key (or controller button) for each of the nine
# rhythm buttons on the judge rings and on every note flying towards them,
# and switches between keyboard and controller labels while you play. Lives
# in its own section of the launcher's copy of ll3.exe (build.py gives the
# address).
#
# The mod adds two textures to ui_ingame.pac/texture.pac: index 213
# (ui_zkeylabels, keyboard labels) and 214 (ui_zkeylabels_pad, controller
# labels), each nine 192x384 cells, cell N for button N+1. Every label sprite
# uses texture 213. To switch sets, the two entries of the game's texture
# table are swapped, so every label changes at once.
#
# Hook C (0x1402cf9c9): when the live screen has built its judge rings, make
# one more sprite layer with a label per ring, attached after them so it is
# drawn over them; then set up the texture swap.
# Hook B (0x1402cebce): while a ring fades in or out, give its label the same
# colour at twice the alpha, so they fade together but the label stays solid
# while the half-transparent ring rests.
# Hook N (0x1402cff1e): when a note is made, give it a label layer of its own
# next to the note's picture. It is a child of the note, so it moves, grows
# and hides with it.
# Hook J (0x1402d0b89, in a note's event handler, when the note is judged):
# the game takes the note's picture off it there; take its label off too.
# Otherwise the label stays until the note is gone, which on a hold note
# (kept at the ring while it is held) can be long enough to see.
# Hook F (0x1402ceb4e, every frame in the judge ring layer's update): if one
# of the nine rhythm keys is down, show keyboard labels; if a controller
# button or trigger is pressed, show controller labels.
.intel_syntax noprefix
.text
.globl _start
_start:

.equ OWNER,   STATE              # the judge ring layer the ring labels belong to
.equ LABELS,  STATE + 0x08       # 9 ring label sprites
.equ MODE,    STATE + 0x50       # byte: set shown (0 keyboard, 1 controller)
.equ GAKS,    STATE + 0x58       # GetAsyncKeyState
.equ TEX_A,   STATE + 0x60       # texture ids of the two label textures (-1: none)
.equ TEX_B,   STATE + 0x64
.equ OBJ_A,   STATE + 0x68       # the keyboard and controller texture objects
.equ OBJ_B,   STATE + 0x70

# ecx = texture index in ui_ingame; returns its texture id in eax (-1 if none).
# Fills the caller's [rsp+0x38..] (rsp+0x68 here) with the sprite defaults.
find_texture:
        sub     rsp, 0x28
        mov     r8d, ecx
        mov     rax, QWORD PTR [rip + UICTX]
        mov     rax, QWORD PTR [rax + 0x28]
        mov     rax, QWORD PTR [rax + 0x18]
        lea     rcx, [rax + 0xd8]
        lea     rdx, [rsp + 0x68]                   # the caller's [rsp+0x38]
        call    FIND_TEXTURE
        mov     eax, DWORD PTR [rsp + 0x68]
        add     rsp, 0x28
        ret

# rax = the game's texture table
texture_table:
        mov     rax, QWORD PTR [rip + TEXMGR]
        mov     rax, QWORD PTR [rax + 0x298]
        mov     rax, QWORD PTR [rax + 0x30]
        ret

# Put the texture of the set MODE says into slot TEX_A.
apply_mode:
        movsxd  rcx, DWORD PTR [rip + TEX_A]
        movsxd  rdx, DWORD PTR [rip + TEX_B]
        test    ecx, ecx
        js      9f
        test    edx, edx
        js      9f
        call    texture_table
        mov     r8, QWORD PTR [rip + OBJ_A]
        cmp     BYTE PTR [rip + MODE], 0
        je      1f
        mov     r8, QWORD PTR [rip + OBJ_B]
1:      test    r8, r8
        jz      9f
        mov     r9, QWORD PTR [rax + rcx*8]
        cmp     r9, r8
        je      9f
        mov     r10, QWORD PTR [rax + rdx*8]
        mov     QWORD PTR [rax + rcx*8], r10
        mov     QWORD PTR [rax + rdx*8], r9
9:      ret

hook_c:
        push    rbx
        push    r12
        push    r13
        push    r15
        sub     rsp, 0x80
        lea     rbx, [rip + LABELS]
        xor     eax, eax
        mov     QWORD PTR [rip + OWNER], rax
        mov     r12, QWORD PTR [rsi + 0x108]        # the judge ring layer
        test    r12, r12
        jz      9f
        mov     ecx, 214                            # the controller label texture
        call    find_texture
        mov     DWORD PTR [rip + TEX_B], eax
        mov     ecx, 213                            # the keyboard label texture
        call    find_texture
        mov     DWORD PTR [rip + TEX_A], eax
        cmp     eax, -1
        je      9f
        call    setup_swap
        mov     rcx, r14                            # allocate a 0x100-byte layer
        mov     rax, QWORD PTR [r14]
        mov     edx, 0x100
        mov     r8d, 8
        call    QWORD PTR [rax + 8]
        test    rax, rax
        jz      9f
        mov     r13, rax
        mov     rcx, rax
        mov     rdx, r14
        call    LAYER_CTOR
        inc     DWORD PTR [r13 + 8]                 # a reference for ADD_CHILD, which
        mov     QWORD PTR [rsp + 0x30], r13         # passes it to the child list
        lea     rdx, [rsp + 0x30]
        mov     rcx, rsi
        call    ADD_CHILD                           # after the rings, so drawn over them
        and     DWORD PTR [rsp + 0x40], 0           # cells span v 0 - 384
        mov     DWORD PTR [rsp + 0x48], 0x43c00000  # 384.0
        mov     DWORD PTR [rsp + 0x4c], 0x43400000  # drawn 192x384, centred on the ring
        mov     DWORD PTR [rsp + 0x50], 0x43c00000
        xor     r15d, r15d
1:      imul    eax, r15d, 192                      # cell r15: u 192*r15 - 192*(r15+1)
        cvtsi2ss xmm0, eax
        movss   DWORD PTR [rsp + 0x3c], xmm0
        add     eax, 192
        cvtsi2ss xmm0, eax
        movss   DWORD PTR [rsp + 0x44], xmm0
        imul    rax, r15, 0x38                      # centre of ring r15
        mov     rax, QWORD PTR [r12 + rax + 0x108]
        mov     QWORD PTR [rsp + 0x54], rax
        lea     r8, [rsp + 0x38]
        lea     rdx, [rsp + 0x30]
        mov     rcx, r13
        call    MAKE_SPRITE
        mov     rax, QWORD PTR [rsp + 0x30]
        mov     QWORD PTR [rbx + r15*8], rax
        test    rax, rax
        jz      2f
        mov     DWORD PTR [rax + 0x28], 0x00ffffff  # hidden until its ring fades in
        dec     DWORD PTR [rax + 0x20]              # the layer keeps its own reference
2:      inc     r15d
        cmp     r15d, 9
        jb      1b
        cmp     QWORD PTR [rip + GAKS], 0
        jne     5f
        lea     rcx, [rip + USER32]
        call    QWORD PTR [rip + GET_MODULE_HANDLE_W]
        test    rax, rax
        jz      5f
        mov     rcx, rax
        lea     rdx, [rip + GAKS_NAME]
        call    QWORD PTR [rip + GET_PROC_ADDRESS]
        mov     QWORD PTR [rip + GAKS], rax
5:      mov     QWORD PTR [rip + OWNER], r12
9:      add     rsp, 0x80
        pop     r15
        pop     r13
        pop     r12
        pop     rbx
        mov     rbx, QWORD PTR [rsp + 0x48]         # replaced instruction
        jmp     BACK_C

# At the start of a live: note which texture object is which, keep both
# alive (the game counts references by slot, and the slots get swapped), and
# show the set to start with.
setup_swap:
        sub     rsp, 0x28
        movsxd  rcx, DWORD PTR [rip + TEX_A]
        movsxd  rdx, DWORD PTR [rip + TEX_B]
        test    edx, edx
        js      9f
        call    texture_table
        mov     r8, QWORD PTR [rax + rcx*8]
        mov     r9, QWORD PTR [rax + rdx*8]
        test    r8, r8
        jz      9f
        test    r9, r9
        jz      9f
        cmp     r8, QWORD PTR [rip + OBJ_B]         # still swapped from the last live?
        jne     1f
        cmp     r9, QWORD PTR [rip + OBJ_A]
        je      2f
1:      mov     QWORD PTR [rip + OBJ_A], r8         # freshly loaded textures
        mov     QWORD PTR [rip + OBJ_B], r9
        add     DWORD PTR [r8 + 0x20], 0x10000
        add     DWORD PTR [r9 + 0x20], 0x10000
2:      movzx   eax, BYTE PTR [rip + INPUTS + 10]   # the set to show first
        mov     BYTE PTR [rip + MODE], al
        call    apply_mode
9:      add     rsp, 0x28
        ret

hook_b:
        mov     DWORD PTR [rcx + 0x28], eax         # replaced instruction (ring colour)
        cmp     rsi, QWORD PTR [rip + OWNER]
        jne     1f
        lea     rcx, [rip + LABELS]
        mov     rcx, QWORD PTR [rcx + rbp*8]
        test    rcx, rcx
        jz      1f
        movd    xmm1, eax                           # the ring's colour at twice its
        paddusb xmm1, xmm1                          # alpha (capped)
        movd    DWORD PTR [rcx + 0x28], xmm1
1:      movss   xmm0, DWORD PTR [rbx - 4]           # replaced instruction
        jmp     BACK_B

hook_n:                                             # rdi: the note
        push    rbx
        push    r12
        sub     rsp, 0x70
        mov     rax, QWORD PTR [rdi + 0x110]        # the note's chart entry
        test    rax, rax
        jz      9f
        mov     r12d, DWORD PTR [rax + 0x3c]        # its button, 0 - 8
        cmp     r12d, 9
        jae     9f
        mov     ecx, 213
        call    find_texture
        cmp     eax, -1
        je      9f
        mov     rcx, QWORD PTR [rdi + 0x10]         # allocate a 0x100-byte layer
        mov     rax, QWORD PTR [rcx]
        mov     edx, 0x100
        mov     r8d, 8
        call    QWORD PTR [rax + 8]
        test    rax, rax
        jz      9f
        mov     rbx, rax
        mov     rcx, rax
        mov     rdx, QWORD PTR [rdi + 0x10]
        call    LAYER_CTOR
        inc     DWORD PTR [rbx + 8]
        mov     QWORD PTR [rsp + 0x30], rbx
        lea     rdx, [rsp + 0x30]
        mov     rcx, rdi
        call    ADD_CHILD                           # after the note's picture
        imul    eax, r12d, 192                      # cell: u 192*button - 192*(button+1)
        cvtsi2ss xmm0, eax
        movss   DWORD PTR [rsp + 0x3c], xmm0
        add     eax, 192
        cvtsi2ss xmm0, eax
        movss   DWORD PTR [rsp + 0x44], xmm0
        and     DWORD PTR [rsp + 0x40], 0           # v 0 - 384
        mov     DWORD PTR [rsp + 0x48], 0x43c00000
        mov     DWORD PTR [rsp + 0x4c], 0x43400000  # drawn 192x384, centred on the note
        mov     DWORD PTR [rsp + 0x50], 0x43c00000
        and     DWORD PTR [rsp + 0x54], 0
        and     DWORD PTR [rsp + 0x58], 0
        cmp     r12d, 4                             # the centre button's label sits high
        jne     1f                                  # in its cell; bring it to the middle
        mov     DWORD PTR [rsp + 0x58], 0x42f00000  # 120.0
1:      lea     r8, [rsp + 0x38]
        lea     rdx, [rsp + 0x30]
        mov     rcx, rbx
        call    MAKE_SPRITE
        mov     rax, QWORD PTR [rsp + 0x30]
        test    rax, rax
        jz      9f
        dec     DWORD PTR [rax + 0x20]              # the layer keeps its own reference
9:      add     rsp, 0x70
        pop     r12
        pop     rbx
        cmp     DWORD PTR [rdi + 0x118], 0x2        # replaced instruction
        jmp     BACK_N

hook_f:
        call    BASE_UPDATE                         # replaced instruction
        cmp     rsi, QWORD PTR [rip + OWNER]
        jne     9f
        push    rbx
        push    rdi
        sub     rsp, 0x30                           # shadow space + XINPUT_STATE at 0x20
        movzx   edi, BYTE PTR [rip + MODE]
        cmp     QWORD PTR [rip + GAKS], 0
        je      3f
        xor     ebx, ebx
1:      lea     rax, [rip + INPUTS]
        movzx   ecx, BYTE PTR [rax + rbx]
        test    ecx, ecx
        jz      2f
        call    QWORD PTR [rip + GAKS]
        test    ax, 0x8000
        jz      2f
        xor     edi, edi                            # a rhythm key is down
        jmp     3f
2:      inc     ebx
        cmp     ebx, 9
        jb      1b
3:      movzx   ecx, BYTE PTR [rip + INPUTS + 9]
        cmp     ecx, 4
        jae     5f
        lea     rdx, [rsp + 0x20]
        call    QWORD PTR [rip + XINPUT_GET_STATE]
        test    eax, eax
        jnz     5f
        cmp     WORD PTR [rsp + 0x24], 0            # buttons
        jne     4f
        cmp     BYTE PTR [rsp + 0x26], 64           # triggers
        ja      4f
        cmp     BYTE PTR [rsp + 0x27], 64
        jbe     5f
4:      mov     edi, 1                              # a controller button is down
5:      cmp     dil, BYTE PTR [rip + MODE]
        je      8f
        mov     BYTE PTR [rip + MODE], dil
        call    apply_mode
8:      add     rsp, 0x30
        pop     rdi
        pop     rbx
9:      jmp     BACK_F

hook_j:                                             # rcx: the note + 0x108, rdx: the event
        push    rsi
        mov     r11d, DWORD PTR [rip + TEX_A]
        cmp     r11d, -1
        je      9f
        mov     r8, QWORD PTR [rcx - 0x108 + 0x28]  # the note's children: a list,
        test    r8, r8                              # nodes {next, prev, child}
        jz      9f
        mov     r9, QWORD PTR [r8]
        mov     r10d, 64                            # (a note has a handful)
1:      cmp     r9, r8
        je      9f
        test    r9, r9
        jz      9f
        mov     rax, QWORD PTR [r9 + 0x10]
        test    rax, rax
        jz      2f
        cmp     BYTE PTR [rax + 0x98], 0            # already taken off
        jne     2f
        mov     rsi, QWORD PTR [rax + 0xe0]         # its first sprite
        test    rsi, rsi
        jz      2f
        mov     rsi, QWORD PTR [rsi]
        test    rsi, rsi
        jz      2f
        cmp     DWORD PTR [rsi + 0x2c], r11d        # drawn from the label texture:
        jne     2f                                  # ours
        mov     BYTE PTR [rax + 0x98], 1            # take it off, as the game does
2:      mov     r9, QWORD PTR [r9]
        dec     r10d
        jnz     1b
9:      pop     rsi
        cmp     DWORD PTR [rdx + 0x4c], 0x1         # replaced instructions
        jne     SKIP_J
        jmp     BACK_J

        .balign 2
USER32: .byte 'u',0,'s',0,'e',0,'r',0,'3',0,'2',0,'.',0,'d',0,'l',0,'l',0,0,0
GAKS_NAME:
        .asciz  "GetAsyncKeyState"
# Written by the launcher: the nine rhythm keys' key codes, the XInput slot
# (255: none) and the set to show first. These defaults are SifacPatch's keys.
INPUTS: .byte   0x41, 0x53, 0x44, 0x46, 0x20, 0x4a, 0x4b, 0x4c, 0xba
        .byte   0, 0
