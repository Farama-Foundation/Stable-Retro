unsigned fault;
uint64 instructions;
uint64 instruction_budget = 1000000;
FCEUGI game_info;
CartInfo cart_info;
uint32 input_value;
uint8 cartridge_prefix[65536];
uint8 cartridge_ram[8192];
uint8 framebuffer[256 * 256];
uint8 rgb_palette[256 * 3];

void FCEU_CheatResetRAM(void) {}
void FCEU_CheatAddRAM(int s, uint32 a, uint8* p) {}
void FCEU_PowerCheats(void) {}
void FCEU_ApplyPeriodicCheats(void) {}
void FCEU_GeniePower(void) {}
void FCEUMOV_AddJoy(uint8* js) {}
void FCEU_PutImage(void) {}
void FCEU_ResetPalette(void) { WritePalette(); }
void FCEUD_SetPalette(uint8 index, uint8 r, uint8 g, uint8 b) {
	rgb_palette[index * 3] = r & 0xf8;
	rgb_palette[index * 3 + 1] = g & 0xfc;
	rgb_palette[index * 3 + 2] = b & 0xf8;
}
void game_interface(int action) {
	if (action == GI_POWER && cart_info.Power)
		cart_info.Power();
	else if (action == GI_RESETM2 && cart_info.Reset)
		cart_info.Reset();
}
void AddExState(void* v, uint32 s, int type, const char* desc) {}

void configure(uint8* prg, unsigned prg_size, uint8* chr, int mirror) {
	initialize_defaults();
	GameInfo = &game_info;
	GameInfo->type = GIT_CART;
	GameInfo->vidsys = GIV_NTSC;
	GameInterface = game_interface;
	XBuf = framebuffer;
	FSettings.UsrFirstSLine[0] = 8;
	FSettings.UsrLastSLine[0] = 231;
	FSettings.SoundVolume = 100;
	FCEUPPU_Init();
	X6502_Init();
	ResetCartMapping();
	SetupCartPRGMapping(0, prg, prg_size, 0);
	SetupCartCHRMapping(0, chr, 8192, 0);
	SetupCartMirroring(mirror, 0, 0);
	FCEU_ResetVidSys();
	FCEUI_DisableFourScore(1);
	FCEUI_SetInput(0, SI_GAMEPAD, &input_value, 0);
	FCEUI_SetInput(1, SI_GAMEPAD, &input_value, 0);
	NROM_Init(&cart_info);
	PowerNES();
	FCEU_ResetPalette();
}

void advance(uint8 buttons) {
	if (fault)
		return;
	instructions = 0;
	input_value = buttons;
	uint8* image;
	int32* audio;
	int32 samples;
	FCEUI_Emulate(&image, &audio, &samples, 0);
}

uint32 read_le32(const uint8* data) {
	return data[0] | ((uint32) data[1] << 8) | ((uint32) data[2] << 16) | ((uint32) data[3] << 24);
}

int compare_bytes(const void* a, const void* b, unsigned count) {
	const uint8* left = (const uint8*) a;
	const uint8* right = (const uint8*) b;
	for (unsigned i = 0; i < count; ++i)
		if (left[i] != right[i])
			return (int) left[i] - right[i];
	return 0;
}

void move_bytes(void* a, const void* b, unsigned count) {
	uint8* target = (uint8*) a;
	const uint8* source = (const uint8*) b;
	if (target < source) {
		for (unsigned i = 0; i < count; ++i)
			target[i] = source[i];
	} else {
		while (count) {
			--count;
			target[count] = source[count];
		}
	}
}

void load_legacy(const uint8* data, unsigned size) {
	if (!size)
		return;
	if (size < 16 || memcmp(data, "FCS\xff", 4) || read_le32(data + 4) != size - 16 ||
		read_le32(data + 8) != 9813) {
		fault = 10;
		return;
	}
	unsigned offset = 16;
	unsigned chunks_seen = 0;
	while (offset < size) {
		if (size - offset < 5) {
			fault = 10;
			return;
		}
		unsigned kind = data[offset];
		unsigned length = read_le32(data + offset + 1);
		offset += 5;
		if (length > size - offset) {
			fault = 10;
			return;
		}
		unsigned end = offset + length;
		SFORMAT* table = 0;
		switch (kind) {
		case 1:
			table = SFCPU;
			break;
		case 2:
			table = SFCPUC;
			break;
		case 3:
			table = FCEUPPU_STATEINFO;
			break;
		case 4:
			table = FCEUCTRL_STATEINFO;
			break;
		case 5:
			table = FCEUSND_STATEINFO;
			break;
		case 16:
			break;
		default:
			fault = 10;
			return;
		}
		unsigned chunk_bit = 1U << (kind == 16 ? 5 : kind - 1);
		if (chunks_seen & chunk_bit) {
			fault = 10;
			return;
		}
		chunks_seen |= chunk_bit;
		uint64 fields_seen = 0;
		unsigned field_count = 1;
		if (table) {
			field_count = 0;
			while (table[field_count].v)
				++field_count;
		}
		while (offset < end) {
			if (end - offset < 8) {
				fault = 10;
				return;
			}
			const uint8* tag = data + offset;
			unsigned count = read_le32(data + offset + 4);
			offset += 8;
			if (count > end - offset) {
				fault = 10;
				return;
			}
			void* target = 0;
			unsigned expected = 0;
			unsigned index = 0;
			if (kind == 16 && memcmp(tag, "WRAM", 4) == 0) {
				target = cartridge_ram;
				expected = sizeof(cartridge_ram);
			} else if (table) {
				for (SFORMAT* field = table; field->v; ++field, ++index) {
					if (memcmp(tag, field->desc, 4) == 0) {
						target = field->v;
						expected = field->s & ~FCEUSTATE_RLSB;
						break;
					}
				}
			}
			if (!target || count != expected) {
				fault = 10;
				return;
			}
			uint64 bit = 1ULL << index;
			if (fields_seen & bit) {
				fault = 10;
				return;
			}
			fields_seen |= bit;
			memcpy(target, data + offset, count);
			offset += count;
		}
		if (fields_seen != (1ULL << field_count) - 1) {
			fault = 10;
			return;
		}
	}
	if (chunks_seen != 63) {
		fault = 10;
		return;
	}
	X.mooPI = X.P;
	FCEUPPU_LoadState(9813);
	FCEUSND_LoadState(9813);
}
