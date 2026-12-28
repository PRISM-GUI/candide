"""The C that a program written for ARM's compiler lacks with GCC. Pure texts, written beside its CMakeLists.txt."""

# Read before each file: the words of ARM's compiler that GCC does not have. Those that CMSIS or a library of the chip defines are theirs.
WORDS = """/* Written by Candide: the words of ARM's compiler, for GCC. */
#ifndef CANDIDE_KEIL_H
#define CANDIDE_KEIL_H
#if defined(__GNUC__) && !defined(__ASSEMBLER__)
#ifndef __weak
#define __weak __attribute__((weak))
#endif
#ifndef __align
#define __align(size) __attribute__((aligned(size)))
#endif
#ifndef __forceinline
#define __forceinline inline __attribute__((always_inline))
#endif
#ifndef __irq
#define __irq
#endif
#ifndef __nop
#define __nop() __asm volatile("nop")
#endif
#endif
#endif
"""

# printf of the project goes through its own fputc, which newlib does not call.
PRINTF = """/* Written by Candide: with ARM's library printf calls the fputc of the project; with GCC's it calls _write. */
#include <stdio.h>

int _write(int file, char* text, int size)
{
    (void)file;
    for (int at = 0; at < size; ++at)
        fputc(text[at], stdout);
    return size;
}
"""

# core_cm3.c up to CMSIS 1.30 says that STREXB may use one register twice, which GNU's assembler refuses.
OLD_CORE = """/* Written by Candide, in place of the project's own core_cm3.c: GNU's assembler refuses the STREXB of that version. */
#include <stdint.h>

#define READS(name, of) \\
    __attribute__((weak)) uint32_t name(void) \\
    { \\
        uint32_t value; \\
        __asm volatile("mrs %0, " of : "=r"(value)); \\
        return value; \\
    }
#define WRITES(name, of) \\
    __attribute__((weak)) void name(uint32_t value) \\
    { \\
        __asm volatile("msr " of ", %0" : : "r"(value) : "memory"); \\
    }
#define TURNS(name, how) \\
    __attribute__((weak)) uint32_t name(uint32_t value) \\
    { \\
        uint32_t result; \\
        __asm volatile(how " %0, %1" : "=r"(result) : "r"(value)); \\
        return result; \\
    }
#define LOADS(name, how, type) \\
    __attribute__((weak)) type name(type* from) \\
    { \\
        uint32_t result; \\
        __asm volatile(how " %0, [%1]" : "=r"(result) : "r"(from)); \\
        return (type)result; \\
    }
#define STORES(name, how, type) \\
    __attribute__((weak)) uint32_t name(type value, type* to) \\
    { \\
        uint32_t result; \\
        __asm volatile(how " %0, %2, [%1]" : "=&r"(result) : "r"(to), "r"((uint32_t)value) : "memory"); \\
        return result; \\
    }

READS(__get_PSP, "psp")
READS(__get_MSP, "msp")
READS(__get_BASEPRI, "basepri")
READS(__get_PRIMASK, "primask")
READS(__get_FAULTMASK, "faultmask")
READS(__get_CONTROL, "control")
WRITES(__set_PSP, "psp")
WRITES(__set_MSP, "msp")
WRITES(__set_BASEPRI, "basepri")
WRITES(__set_PRIMASK, "primask")
WRITES(__set_FAULTMASK, "faultmask")
WRITES(__set_CONTROL, "control")
TURNS(__REV, "rev")
TURNS(__RBIT, "rbit")
LOADS(__LDREXB, "ldrexb", uint8_t)
LOADS(__LDREXH, "ldrexh", uint16_t)
LOADS(__LDREXW, "ldrex", uint32_t)
STORES(__STREXB, "strexb", uint8_t)
STORES(__STREXH, "strexh", uint16_t)
STORES(__STREXW, "strex", uint32_t)

__attribute__((weak)) uint32_t __REV16(uint16_t value)
{
    uint32_t result;
    __asm volatile("rev16 %0, %1" : "=r"(result) : "r"((uint32_t)value));
    return result;
}

__attribute__((weak)) int32_t __REVSH(int16_t value)
{
    int32_t result;
    __asm volatile("revsh %0, %1" : "=r"(result) : "r"((int32_t)value));
    return result;
}
"""
