/* Independent diagnostic oracle: links the unmodified vendored CPU sources.
 * It is not linked into the CUDA extension and cannot run a Genesis machine.
 * Genesis Plus GX's non-commercial license applies to the linked executable.
 */
#include "shared.h"

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "build/license_reference.h"

static unsigned char reference_ram[65536];
static unsigned char reference_zram[8192];

int vdp_68k_irq_ack(int level)
{
  (void)level;
  m68k.int_level = 0;
  return M68K_INT_ACK_AUTOVECTOR;
}

static int reference_irq(int line)
{
  (void)line;
  return 0xff;
}

static unsigned char reference_zread(unsigned int address)
{
  return reference_zram[address & 0x1fff];
}

static void reference_zwrite(unsigned int address, unsigned char value)
{
  reference_zram[address & 0x1fff] = value;
}

int reference_m68k(const unsigned char *rom, size_t rom_size, unsigned char *ram,
                   uint32_t *registers, unsigned int budget, unsigned int irq,
                   uint32_t *cycles)
{
  unsigned int i;
  unsigned char *mapped_rom;
  if (!rom_size || rom_size > 0x400000 || (rom_size & 1))
    return 0;
  mapped_rom = calloc(0x400000, 1);
  if (!mapped_rom)
    return 0;
  for (i = 0; i < rom_size; ++i)
    mapped_rom[i ^ 1] = rom[i];
  for (i = 0; i < sizeof(reference_ram); ++i)
    reference_ram[i ^ 1] = ram[i];
  memset(&m68k, 0, sizeof(m68k));
  m68k_init();
  for (i = 0; i < 256; ++i)
    m68k.memory_map[i].base = i < 0x40 ? mapped_rom + i * 65536 : reference_ram;
  m68k_set_reg(M68K_REG_SR, registers[17]);
  for (i = 0; i < 22; ++i)
    if (i != 17)
      m68k_set_reg((m68k_register_t)i, registers[i]);
  m68k_set_irq(irq);
  m68k_run(budget);
  for (i = 0; i < 22; ++i)
    registers[i] = m68k_get_reg((m68k_register_t)i);
  for (i = 0; i < sizeof(reference_ram); ++i)
    ram[i] = reference_ram[i ^ 1];
  *cycles = m68k.cycles;
  free(mapped_rom);
  return 1;
}

void reference_z80(unsigned char *ram, uint32_t *registers, unsigned int budget,
                   uint32_t *cycles)
{
  unsigned int i;
  PAIR *pairs[] = {
    &Z80.pc, &Z80.sp, &Z80.af, &Z80.bc, &Z80.de, &Z80.hl, &Z80.ix,
    &Z80.iy, &Z80.wz, &Z80.af2, &Z80.bc2, &Z80.de2, &Z80.hl2
  };
  uint8 *bytes[] = {
    &Z80.r, &Z80.r2, &Z80.iff1, &Z80.iff2, &Z80.halt, &Z80.im, &Z80.i,
    &Z80.irq_state, &Z80.after_ei, &Z80.nmi_state, &Z80.nmi_pending
  };
  z80_init(NULL, reference_irq);
  memcpy(reference_zram, ram, sizeof(reference_zram));
  z80_readmem = reference_zread;
  z80_writemem = reference_zwrite;
  for (i = 0; i < 64; ++i)
    z80_readmap[i] = reference_zram + ((i & 7) << 10);
  for (i = 0; i < 13; ++i)
    pairs[i]->d = registers[i] & 0xffff;
  for (i = 0; i < 11; ++i)
    *bytes[i] = registers[i + 13];
  z80_run(budget);
  for (i = 0; i < 13; ++i)
    registers[i] = pairs[i]->d;
  for (i = 0; i < 11; ++i)
    registers[i + 13] = *bytes[i];
  memcpy(ram, reference_zram, sizeof(reference_zram));
  *cycles = Z80.cycles;
}
