/* Selected default mapping from Genesis Plus GX md_cart.c and sram.c.
 * The host accepts only pinned reference ROMs with no custom mapper or SRAM header.
 * Original Genesis Plus GX non-commercial terms and notices apply.
 */
void md_cart_init(void)
{
  int i;
  unsigned size = 0x10000;
  while (size < cart.romsize) size <<= 1;
  cart.mask = size - 1;
  cart.special = 0;
  for (i=0; i<0x40; ++i)
  {
    m68k.memory_map[i].base = cart.rom + ((i << 16) & cart.mask);
    m68k.memory_map[i].read8 = NULL;
    m68k.memory_map[i].read16 = NULL;
    m68k.memory_map[i].write8 = m68k_unused_8_w;
    m68k.memory_map[i].write16 = m68k_unused_16_w;
    zbank_memory_map[i].read = NULL;
    zbank_memory_map[i].write = zbank_unused_w;
  }
  for (i=0x40; i<0x80; ++i)
  {
    m68k.memory_map[i].base = cart.rom + (i << 16);
    m68k.memory_map[i].read8 = m68k_read_bus_8;
    m68k.memory_map[i].read16 = m68k_read_bus_16;
    m68k.memory_map[i].write8 = m68k_unused_8_w;
    m68k.memory_map[i].write16 = m68k_unused_16_w;
    zbank_memory_map[i].read = zbank_unused_r;
    zbank_memory_map[i].write = zbank_unused_w;
  }
  sram.sram = backup_ram;
  memset(backup_ram, 0xff, sizeof(backup_ram));
  if (cart.romsize <= 0x200000)
  {
    sram.start = 0x200000;
    sram.end = 0x20ffff;
    sram.on = 1;
    m68k.memory_map[0x20].base = sram.sram;
    m68k.memory_map[0x20].read8 = sram_read_byte;
    m68k.memory_map[0x20].read16 = sram_read_word;
    m68k.memory_map[0x20].write8 = sram_write_byte;
    m68k.memory_map[0x20].write16 = sram_write_word;
    zbank_memory_map[0x20].read = sram_read_byte;
    zbank_memory_map[0x20].write = sram_write_byte;
  }
  cart.hw.time_w = default_time_w;
}
