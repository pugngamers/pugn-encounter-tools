// Shared CPU/HLSL semantics for an isolated ARMv4T Thumb ALU subset.
// No timing, memory bus, PC, interrupts, BIOS, or actual game execution.
struct State {
    uint r[8];
    uint flags; // NZCV = bits 3..0
    uint steps;
    uint fault; // zero, or unsupported opcode + 1
    uint reserved;
};

FN uint nz(uint v) { return ((v >> 31) << 3) | (v == 0u ? 4u : 0u); }
FN uint add_flags(uint a, uint b, uint v) {
    return nz(v) | (v < a ? 2u : 0u) | (((~(a ^ b) & (a ^ v)) >> 31) & 1u);
}
FN uint sub_flags(uint a, uint b, uint v) {
    return nz(v) | (a >= b ? 2u : 0u) | ((((a ^ b) & (a ^ v)) >> 31) & 1u);
}
FN bool supported(uint op) {
    if (op > 0xffffu) return false;
    if ((op & 0xe000u) == 0u || (op & 0xe000u) == 0x2000u) return true;
    if ((op & 0xfc00u) != 0x4000u) return false;
    uint k = (op >> 6) & 15u;
    return k == 0u || k == 1u || k == 8u || k == 10u || k == 11u ||
           k == 12u || k == 14u || k == 15u;
}
FN void step(INOUT State REF s, uint op) {
    if (s.fault != 0u) return;
    if (!supported(op)) { s.fault = op <= 0xffffu ? op + 1u : 0xffffffffu; return; }
    uint rd, rs, a, b, v, k, n, c;
    if ((op & 0xe000u) == 0x2000u) {
        k = (op >> 11) & 3u; rd = (op >> 8) & 7u; b = op & 255u; a = s.r[rd];
        if (k == 0u) { s.r[rd] = b; s.flags = nz(b) | (s.flags & 3u); }
        else if (k == 2u) { v = a + b; s.r[rd] = v; s.flags = add_flags(a,b,v); }
        else { v = a - b; s.flags = sub_flags(a,b,v); if (k == 3u) s.r[rd] = v; }
    } else if ((op & 0xf800u) == 0x1800u) {
        rd = op & 7u; rs = (op >> 3) & 7u; n = (op >> 6) & 7u;
        a = s.r[rs]; b = (op & 0x400u) != 0u ? n : s.r[n];
        if ((op & 0x200u) != 0u) { v = a - b; s.flags = sub_flags(a,b,v); }
        else { v = a + b; s.flags = add_flags(a,b,v); }
        s.r[rd] = v;
    } else if ((op & 0xe000u) == 0u) {
        rd = op & 7u; rs = (op >> 3) & 7u; n = (op >> 6) & 31u;
        a = s.r[rs]; k = (op >> 11) & 3u; c = s.flags & 2u;
        if (k == 0u) {
            v = a;
            if (n != 0u) { c = ((a >> (32u-n)) & 1u) << 1; v = a << n; }
        } else if (n == 0u) {
            c = (a >> 31) << 1;
            v = (k == 2u && c != 0u) ? 0xffffffffu : 0u;
        } else {
            c = ((a >> (n-1u)) & 1u) << 1;
            v = a >> n;
            if (k == 2u && (a & 0x80000000u) != 0u) v |= 0xffffffffu << (32u-n);
        }
        s.r[rd] = v; s.flags = nz(v) | c | (s.flags & 1u);
    } else {
        rd = op & 7u; rs = (op >> 3) & 7u; k = (op >> 6) & 15u;
        a = s.r[rd]; b = s.r[rs]; v = 0u;
        if (k == 10u) s.flags = sub_flags(a,b,a-b); // CMP
        else if (k == 11u) s.flags = add_flags(a,b,a+b); // CMN
        else {
            if (k == 0u || k == 8u) v = a & b;
            else if (k == 1u) v = a ^ b;
            else if (k == 12u) v = a | b;
            else if (k == 14u) v = a & ~b;
            else v = ~b;
            s.flags = nz(v) | (s.flags & 3u);
            if (k != 8u) s.r[rd] = v;
        }
    }
    s.steps += 1u;
}
