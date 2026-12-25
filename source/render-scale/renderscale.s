# Render resolution: draw the game at any size instead of its fixed 1920x1080.
#
# The game renders every frame into 1920x1080 targets (and 960x540 ones for
# effects) and stretches the result to the window. This code makes those
# targets W x H (and W/2 x H/2) and keeps everything else in step:
#
# * rt_hook: the engine's render-target creation gets the new size.
# * view_size: a view (camera) takes its size from its target and builds its
#   2D projection from it; it gets the 1920x1080 (or 960x540) layout size, so
#   2D layers such as the rhythm buttons and notes stay where they belong.
# * Offscreen textures (the pool the menus draw their 3D members into, at
#   sizes from the screen data, e.g. 1100x672) keep their size for the game,
#   which shows them as sprites of that size, but their Direct3D textures
#   are made W/1920, H/1080 times bigger, so the members are drawn sharp.
# * After D3D11CreateDevice the Direct3D calls are hooked: while one of the
#   enlarged targets is bound, viewports and scissor rectangles the game gives
#   in its own units are scaled by W/1920, H/1080. Enlarged textures carry a
#   private-data tag (tag_guid), so they are known for as long as they live.
#
# Built by build.py (GNU as / ld) into idolarcade/renderscale_code.py; the
# launcher fills in the config block at the start of the section.

        .intel_syntax noprefix

# Game addresses (IAT_*, DEVICE_PTR, CONTEXT_PTR, BACK_*) are given to the
# linker by build.py.

        .text
base:
# ---- config, filled in by the launcher ---------------------------------------
wh_full:  .long 0       # +0x00: (H << 16) | W
wh_half:  .long 0       # +0x04: the half-size targets, the same way
full_w:   .long 1920    # +0x08
full_h:   .long 1080    # +0x0c
half_w:   .long 960     # +0x10
half_h:   .long 540     # +0x14
kx:       .float 1.0    # +0x18: W / 1920
ky:       .float 1.0    # +0x1c: H / 1080

# ---- state -----------------------------------------------------------------------
        .org base + 0x40
installed:      .long 0
cur_w:          .long 0
cur_h:          .long 0
tex_n:          .long 0
cur:            .byte 0         # an enlarged target is bound
have_vp:        .byte 0
have_sc:        .byte 0
in_rt:          .byte 0         # inside the engine's creation of an enlarged target:
                                # 1 the engine's size was changed, 2 an offscreen texture
        .balign 8
orig_om:        .quad 0
orig_omuav:     .quad 0
orig_vp:        .quad 0
orig_sc:        .quad 0
orig_ct:        .quad 0
l_vp:           .space 24       # the last viewport / scissor rect the game set
vpbuf:          .space 24
l_sc:           .space 16
scbuf:          .space 16
texdesc:        .space 48
ctdesc:         .space 48       # an offscreen texture's desc, enlarged
descbuf:        .space 128
tag_guid:       .long 0x5ca1ab1e
                .short 0x51fa, 0x4c4c
                .byte 0x52, 0x69, 0x6e, 0x48, 0x6f, 0x73, 0x68, 0x69
tag_one:        .long 1
tag_size:       .long 0
tag_buf:        .long 0

k32name:        .short 'k','e','r','n','e','l','3','2','.','d','l','l',0
vpname:         .asciz "VirtualProtect"

        .balign 16
# ---- the engine's render-target creation: desc u16 w at +0, u16 h at +2 ----------
rt_hook:
        lea r10, [rip + OFFSCREEN_RET]  # from the offscreen-texture pool
        cmp QWORD PTR [rsp], r10
        je rt_offscreen
        mov r10d, DWORD PTR [rdx]
        cmp r10d, 0x04380780            # 1920 x 1080
        je rt_full
        cmp r10d, 0x021c03c0            # 960 x 540
        je rt_half
        jmp rt_back
rt_full:
        mov r11d, DWORD PTR [rip + wh_full]
        jmp rt_copy
rt_half:
        mov r11d, DWORD PTR [rip + wh_half]
rt_copy:
        push rsi
        push rdi
        push rcx
        mov rsi, rdx
        lea rdi, [rip + descbuf]
        mov ecx, 16
        rep movsq
        pop rcx
        pop rdi
        pop rsi
        lea rdx, [rip + descbuf]
        mov DWORD PTR [rdx], r11d
        # run the creation as a call, so the textures it makes can be told
        # apart from other textures of the same size (at 3840x2160 the half
        # targets are 1920x1080, the size of some untouched textures)
        sub rsp, 0x28
        mov BYTE PTR [rip + in_rt], 1
        call rt_back
        mov BYTE PTR [rip + in_rt], 0
        add rsp, 0x28
        ret
rt_back:
        mov QWORD PTR [rsp + 0x18], r8
        jmp BACK_RT
rt_offscreen:
        sub rsp, 0x28
        mov BYTE PTR [rip + in_rt], 2
        call rt_back
        mov BYTE PTR [rip + in_rt], 0
        add rsp, 0x28
        ret

# ---- a view's size from its target: the layout size for enlarged targets ---------
view_size:
        mov edx, DWORD PTR [rax + 0x3c]
        mov ecx, DWORD PTR [rax + 0x40]
        cmp edx, DWORD PTR [rip + full_w]
        jne vs_half
        cmp ecx, DWORD PTR [rip + full_h]
        jne vs_half
        mov edx, 1920
        mov ecx, 1080
        jmp BACK_VIEW
vs_half:
        cmp edx, DWORD PTR [rip + half_w]
        jne BACK_VIEW
        cmp ecx, DWORD PTR [rip + half_h]
        jne BACK_VIEW
        mov edx, 960
        mov ecx, 540
        jmp BACK_VIEW

# ---- after D3D11CreateDevice -----------------------------------------------------
create_hook:
        test eax, eax
        js create_fail
        push rax
        sub rsp, 8
        call install
        add rsp, 8
        pop rax
        jmp BACK_CREATE
create_fail:
        jmp BACK_CREATE_FAIL

# hook ID3D11DeviceContext::OMSetRenderTargets(+0x108), ...AndUnorderedAccessViews
# (+0x110), RSSetViewports (+0x160), RSSetScissorRects (+0x168) and
# ID3D11Device::CreateTexture2D (+0x28) in their vtables
install:
        push rbx
        push rsi
        push rdi
        sub rsp, 0x30
        lea rcx, [rip + k32name]
        call QWORD PTR [rip + IAT_GetModuleHandleW]
        test rax, rax
        jz inst_out
        mov rcx, rax
        lea rdx, [rip + vpname]
        call QWORD PTR [rip + IAT_GetProcAddress]
        mov rsi, rax
        test rsi, rsi
        jz inst_out
        mov rbx, QWORD PTR [rip + CONTEXT_PTR]
        test rbx, rbx
        jz inst_out
        mov rbx, QWORD PTR [rbx]
        lea rax, [rip + hook_om]        # already ours (a second device)
        cmp QWORD PTR [rbx + 0x108], rax
        je inst_out
        lea rcx, [rbx + 0x108]
        mov edx, 0x68
        mov r8d, 4                      # PAGE_READWRITE
        lea r9, [rsp + 0x28]
        call rsi
        test eax, eax
        jz inst_out
        mov rax, QWORD PTR [rbx + 0x108]
        mov QWORD PTR [rip + orig_om], rax
        lea rax, [rip + hook_om]
        mov QWORD PTR [rbx + 0x108], rax
        mov rax, QWORD PTR [rbx + 0x110]
        mov QWORD PTR [rip + orig_omuav], rax
        lea rax, [rip + hook_omuav]
        mov QWORD PTR [rbx + 0x110], rax
        mov rax, QWORD PTR [rbx + 0x160]
        mov QWORD PTR [rip + orig_vp], rax
        lea rax, [rip + hook_vp]
        mov QWORD PTR [rbx + 0x160], rax
        mov rax, QWORD PTR [rbx + 0x168]
        mov QWORD PTR [rip + orig_sc], rax
        lea rax, [rip + hook_sc]
        mov QWORD PTR [rbx + 0x168], rax
        lea rcx, [rbx + 0x108]
        mov edx, 0x68
        mov r8d, DWORD PTR [rsp + 0x28]
        lea r9, [rsp + 0x2c]
        call rsi
        mov rbx, QWORD PTR [rip + DEVICE_PTR]
        test rbx, rbx
        jz inst_out
        mov rbx, QWORD PTR [rbx]
        lea rax, [rip + hook_ct]
        cmp QWORD PTR [rbx + 0x28], rax
        je inst_out
        lea rcx, [rbx + 0x28]
        mov edx, 8
        mov r8d, 4
        lea r9, [rsp + 0x28]
        call rsi
        test eax, eax
        jz inst_out
        mov rax, QWORD PTR [rbx + 0x28]
        mov QWORD PTR [rip + orig_ct], rax
        lea rax, [rip + hook_ct]
        mov QWORD PTR [rbx + 0x28], rax
        lea rcx, [rbx + 0x28]
        mov edx, 8
        mov r8d, DWORD PTR [rsp + 0x28]
        lea r9, [rsp + 0x2c]
        call rsi
        inc DWORD PTR [rip + installed]
inst_out:
        add rsp, 0x30
        pop rdi
        pop rsi
        pop rbx
        ret

# ---- CreateTexture2D(dev, desc, init, out): tag the enlarged render or depth
#      targets (made inside the engine's creation above, no initial data, no CPU
#      access): W x H or W/2 x H/2 ones, and offscreen textures, which are
#      enlarged here
hook_ct:
        cmp BYTE PTR [rip + in_rt], 0
        je ct_pass
        test rdx, rdx
        jz ct_pass
        test r8, r8
        jnz ct_pass
        cmp DWORD PTR [rdx + 0x1c], 0
        jne ct_pass
        test DWORD PTR [rdx + 0x20], 0x68
        jz ct_pass
        cmp BYTE PTR [rip + in_rt], 2
        je ct_offscreen
        mov eax, DWORD PTR [rdx]
        mov r10d, DWORD PTR [rdx + 4]
        cmp eax, DWORD PTR [rip + full_w]
        jne ct_half
        cmp r10d, DWORD PTR [rip + full_h]
        je ct_track
ct_half:
        cmp eax, DWORD PTR [rip + half_w]
        jne ct_pass
        cmp r10d, DWORD PTR [rip + half_h]
        jne ct_pass
        jmp ct_track
ct_offscreen:
        movups xmm0, XMMWORD PTR [rdx]
        movups XMMWORD PTR [rip + ctdesc], xmm0
        movups xmm0, XMMWORD PTR [rdx + 16]
        movups XMMWORD PTR [rip + ctdesc + 16], xmm0
        movsd xmm0, QWORD PTR [rdx + 32]
        movsd QWORD PTR [rip + ctdesc + 32], xmm0
        mov eax, DWORD PTR [rdx + 40]
        mov DWORD PTR [rip + ctdesc + 40], eax
        cvtsi2ss xmm0, DWORD PTR [rdx]
        mulss xmm0, DWORD PTR [rip + kx]
        cvtss2si eax, xmm0
        cvtsi2ss xmm0, DWORD PTR [rdx + 4]
        mulss xmm0, DWORD PTR [rip + ky]
        cvtss2si r10d, xmm0
        cmp eax, 1
        jl ct_pass
        cmp r10d, 1
        jl ct_pass
        cmp eax, 16384
        jg ct_pass
        cmp r10d, 16384
        jg ct_pass
        mov DWORD PTR [rip + ctdesc], eax
        mov DWORD PTR [rip + ctdesc + 4], r10d
        lea rdx, [rip + ctdesc]
ct_track:
        sub rsp, 0x38
        mov QWORD PTR [rsp + 0x28], r9
        call QWORD PTR [rip + orig_ct]
        test eax, eax
        js ct_done
        mov QWORD PTR [rsp + 0x30], rax
        mov r9, QWORD PTR [rsp + 0x28]
        test r9, r9
        jz ct_ok
        mov rcx, QWORD PTR [r9]         # tex->SetPrivateData(&tag_guid, 4, &tag_one)
        test rcx, rcx
        jz ct_ok
        lea rdx, [rip + tag_guid]
        mov r8d, 4
        lea r9, [rip + tag_one]
        mov rax, QWORD PTR [rcx]
        call QWORD PTR [rax + 0x28]
ct_ok:
        mov rax, QWORD PTR [rsp + 0x30]
ct_done:
        add rsp, 0x38
        ret
ct_pass:
        jmp QWORD PTR [rip + orig_ct]

# ---- RSSetViewports(ctx, n, vps) -------------------------------------------------------
hook_vp:
        cmp edx, 1
        jne vp_pass
        test r8, r8
        jz vp_pass
        movups xmm0, XMMWORD PTR [r8]
        movups XMMWORD PTR [rip + l_vp], xmm0
        mov rax, QWORD PTR [r8 + 16]
        mov QWORD PTR [rip + l_vp + 16], rax
        mov BYTE PTR [rip + have_vp], 1
        cmp BYTE PTR [rip + cur], 0
        je vp_pass
        cvttss2si eax, DWORD PTR [r8 + 8]
        cmp eax, DWORD PTR [rip + cur_w]
        jne vp_scale
        cvttss2si eax, DWORD PTR [r8 + 12]
        cmp eax, DWORD PTR [rip + cur_h]
        je vp_pass                      # already in the target's own size
vp_scale:
        movss xmm0, DWORD PTR [r8]
        mulss xmm0, DWORD PTR [rip + kx]
        movss DWORD PTR [rip + vpbuf], xmm0
        movss xmm0, DWORD PTR [r8 + 4]
        mulss xmm0, DWORD PTR [rip + ky]
        movss DWORD PTR [rip + vpbuf + 4], xmm0
        movss xmm0, DWORD PTR [r8 + 8]
        mulss xmm0, DWORD PTR [rip + kx]
        movss DWORD PTR [rip + vpbuf + 8], xmm0
        movss xmm0, DWORD PTR [r8 + 12]
        mulss xmm0, DWORD PTR [rip + ky]
        movss DWORD PTR [rip + vpbuf + 12], xmm0
        mov rax, QWORD PTR [r8 + 16]
        mov QWORD PTR [rip + vpbuf + 16], rax
        lea r8, [rip + vpbuf]
vp_pass:
        jmp QWORD PTR [rip + orig_vp]

# ---- RSSetScissorRects(ctx, n, rects) ---------------------------------------------------
hook_sc:
        cmp edx, 1
        jne sc_pass
        test r8, r8
        jz sc_pass
        movups xmm0, XMMWORD PTR [r8]
        movups XMMWORD PTR [rip + l_sc], xmm0
        mov BYTE PTR [rip + have_sc], 1
        cmp BYTE PTR [rip + cur], 0
        je sc_pass
        mov eax, DWORD PTR [r8]
        or eax, DWORD PTR [r8 + 4]
        jnz sc_scale
        mov eax, DWORD PTR [r8 + 8]
        cmp eax, DWORD PTR [rip + cur_w]
        jne sc_scale
        mov eax, DWORD PTR [r8 + 12]
        cmp eax, DWORD PTR [rip + cur_h]
        je sc_pass
sc_scale:
        cvtsi2ss xmm0, DWORD PTR [r8]
        mulss xmm0, DWORD PTR [rip + kx]
        cvtss2si eax, xmm0
        mov DWORD PTR [rip + scbuf], eax
        cvtsi2ss xmm0, DWORD PTR [r8 + 4]
        mulss xmm0, DWORD PTR [rip + ky]
        cvtss2si eax, xmm0
        mov DWORD PTR [rip + scbuf + 4], eax
        cvtsi2ss xmm0, DWORD PTR [r8 + 8]
        mulss xmm0, DWORD PTR [rip + kx]
        cvtss2si eax, xmm0
        mov DWORD PTR [rip + scbuf + 8], eax
        cvtsi2ss xmm0, DWORD PTR [r8 + 12]
        mulss xmm0, DWORD PTR [rip + ky]
        cvtss2si eax, xmm0
        mov DWORD PTR [rip + scbuf + 12], eax
        lea r8, [rip + scbuf]
sc_pass:
        jmp QWORD PTR [rip + orig_sc]

# ---- OMSetRenderTargets(...AndUnorderedAccessViews)(ctx, n, rtvs, dsv, ...):
#      note whether an enlarged target is now bound; if that changed, set the
#      last viewport and scissor rect again so they get (un)scaled
hook_om:
        lea rax, [rip + orig_om]
        jmp om_common
hook_omuav:
        lea rax, [rip + orig_omuav]
om_common:
        push rcx
        push rdx
        push r8
        push r9
        push rax
        sub rsp, 0x40
        cmp edx, -1
        je om_done
        xor eax, eax
        test edx, edx
        jz om_dsv
        test r8, r8
        jz om_dsv
        mov rax, QWORD PTR [r8]
        test rax, rax
        jnz om_view
om_dsv:
        mov rax, r9
om_view:
        mov BYTE PTR [rsp + 0x38], 0
        test rax, rax
        jz om_decided
        mov QWORD PTR [rsp + 0x30], 0
        mov rcx, rax                    # view->GetResource(&res)
        lea rdx, [rsp + 0x30]
        mov rax, QWORD PTR [rcx]
        call QWORD PTR [rax + 0x38]
        mov rcx, QWORD PTR [rsp + 0x30]
        test rcx, rcx
        jz om_decided
        mov DWORD PTR [rsp + 0x28], 0   # res->GetType(&dim)
        lea rdx, [rsp + 0x28]
        mov rax, QWORD PTR [rcx]
        call QWORD PTR [rax + 0x38]
        cmp DWORD PTR [rsp + 0x28], 3   # a Texture2D
        jne om_release
        mov rcx, QWORD PTR [rsp + 0x30] # tex->GetPrivateData(&tag_guid, &size, &buf)
        lea rdx, [rip + tag_guid]
        mov DWORD PTR [rip + tag_size], 4
        lea r8, [rip + tag_size]
        lea r9, [rip + tag_buf]
        mov rax, QWORD PTR [rcx]
        call QWORD PTR [rax + 0x20]
        test eax, eax
        jnz om_release                  # not one of ours
        mov rcx, QWORD PTR [rsp + 0x30] # tex->GetDesc(&desc)
        lea rdx, [rip + texdesc]
        mov rax, QWORD PTR [rcx]
        call QWORD PTR [rax + 0x50]
        mov eax, DWORD PTR [rip + texdesc]
        mov edx, DWORD PTR [rip + texdesc + 4]
om_yes:
        mov BYTE PTR [rsp + 0x38], 1
        mov DWORD PTR [rip + cur_w], eax
        mov DWORD PTR [rip + cur_h], edx
om_release:
        mov rcx, QWORD PTR [rsp + 0x30] # res->Release()
        mov rax, QWORD PTR [rcx]
        call QWORD PTR [rax + 0x10]
om_decided:
        movzx eax, BYTE PTR [rsp + 0x38]
        cmp al, BYTE PTR [rip + cur]
        je om_done
        mov BYTE PTR [rip + cur], al
        cmp BYTE PTR [rip + have_vp], 0
        je om_sc
        mov rcx, QWORD PTR [rsp + 0x60]
        mov edx, 1
        lea r8, [rip + l_vp]
        call hook_vp
om_sc:
        cmp BYTE PTR [rip + have_sc], 0
        je om_done
        mov rcx, QWORD PTR [rsp + 0x60]
        mov edx, 1
        lea r8, [rip + l_sc]
        call hook_sc
om_done:
        add rsp, 0x40
        pop rax
        pop r9
        pop r8
        pop rdx
        pop rcx
        jmp QWORD PTR [rax]
end_of_code:
