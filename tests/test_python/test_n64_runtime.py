"""Exercise the real Parallel N64 controller path with original homebrew code."""

import struct

import numpy as np
import pytest

import stable_retro as retro


@pytest.fixture
def make_n64(tmp_path, monkeypatch):
    if "N64" not in retro.data.EMU_CORES:
        pytest.skip("Parallel N64 core is not installed")

    # Original MIPS program, executed at offset 0x40 by Parallel N64's boot HLE.
    # Send a controller read command and keep copying the reply to RDRAM via
    # the serial interface (SI). No game, boot code or BIOS is imported.
    program = (
        0x3C08A000,  # lui t0,0xa000
        0x35081000,  # ori t0,t0,0x1000   (uncached command buffer)
        0x3C09FF01,  # lui t1,0xff01      (padding, one command byte)
        0x35290401,  # ori t1,t1,0x0401   (four response bytes, read buttons)
        0xAD090000,  # sw t1,0(t0)
        0x3C09FE00,  # lui t1,0xfe00      (end of commands)
        0xAD090008,  # sw t1,8(t0)
        0x24090001,  # li t1,1
        0xAD09003C,  # sw t1,60(t0)       (execute)
        0x3C0AA480,  # lui t2,0xa480      (SI registers)
        0x240B1000,  # li t3,0x1000
        0xAD4B0000,  # sw t3,0(t2)        (RDRAM address)
        0x3C0C1FC0,  # lui t4,0x1fc0
        0x358C07C0,  # ori t4,t4,0x07c0   (PIF RAM address)
        0xAD4C0010,  # sw t4,16(t2)       (write command)
        0x8D4D0018,  # wait: lw t5,24(t2) (SI status)
        0x31AD0001,  # andi t5,t5,1
        0x15A0FFFD,  # bnez t5,wait
        0,
        0xAD4C0004,  # sw t4,4(t2)        (read reply)
        0x1000FFFA,  # b wait
        0,
    )
    rom = bytearray(1 << 20)
    struct.pack_into(">I", rom, 0, 0x80371240)
    rom[32:52] = b"STICK TEST".ljust(20)
    rom[62] = ord("E")
    struct.pack_into(f">{len(program)}I", rom, 0x40, *program)
    path = tmp_path / "controller.z64"
    path.write_bytes(rom)
    monkeypatch.setattr(retro.data, "get_romfile_path", lambda *args: str(path))
    config = tmp_path / "only-a.json"
    config.write_text('{"info": {}, "actions": [[[], ["A"]]]}')

    def make(**kwargs):
        return retro.make(
            "homebrew",
            state=retro.State.NONE,
            info=str(config),
            scenario=str(config),
            obs_type=retro.Observations.RAM,
            render_mode=None,
            **kwargs,
        )

    return make


def reply(ram):
    # Parallel N64 exposes native-endian words. The controller reply is
    # a 16-bit button mask followed by signed X and Y bytes (positive up).
    word = ram[0x1004:0x1008].view(np.uint32).item()
    return struct.unpack(">Hbb", word.to_bytes(4, "big"))


@pytest.mark.parametrize("mode", list(retro.Actions))
def test_n64_analog_input(make_n64, mode):
    with (
        pytest.warns(UserWarning, match="experimental"),
        make_n64(analog=True, use_restricted_actions=mode) as env,
    ):
        assert reply(env.reset()[0]) == (0, 0, 0)
        if mode == retro.Actions.DISCRETE:
            buttons, released = 1, 0
        elif mode == retro.Actions.MULTI_DISCRETE:
            buttons, released = np.array([1]), np.array([0])
        else:
            released = np.zeros(env.num_buttons, dtype=np.int8)
            buttons = released.copy()
            buttons[env.buttons.index("A")] = 1
        sticks = np.array([[0.5, -0.25], [1, -1]], dtype=np.float32)
        action = {"buttons": buttons, "sticks": sticks}
        if mode != retro.Actions.ALL:
            # The scenario permits only A. A second stick would inject C-buttons.
            assert env.action_space["sticks"].shape == (1, 2)
            with pytest.raises(ValueError, match="analog action"):
                env.step(action)
            with pytest.raises(IndexError, match="action space"):
                env.em.set_analog_stick(1, -1, stick=1)
            action["sticks"] = sticks[:1]
            assert env.get_action_meaning(action) == ["A"]
            expected = 0x8000
        else:
            assert env.action_space["sticks"].shape == (2, 2)
            expected = 0x8009  # A, C-Up and C-Right
        # This program has no framebuffer. Angrylion can yield twice per
        # video interrupt, so hold each input for two runs to see a fresh poll.
        env.step(action)
        assert reply(env.step(action)[0]) == (expected, 40, 20)
        action["buttons"] = released
        sticks[:] = [[-1, 1], [0, 0]]
        assert reply(env.advance_frames(2, action)) == (0, -80, -80)
        assert reply(env.advance_frames(2)) == (0, 0, 0)


def test_n64_digital_recording_cannot_hide_stick_input(make_n64, tmp_path):
    with make_n64() as env:
        env.reset()
        env.record_movie(str(tmp_path / "digital.bk2"))
        with pytest.raises(ValueError, match="analog=True"):
            env.em.set_analog_stick(1, 0)
        buttons = np.zeros(env.num_buttons, dtype=np.int8)
        env.step(buttons)
        assert reply(env.step(buttons)[0]) == (0, 0, 0)
        assert reply(env.advance_frames(2)) == (0, 0, 0)
        env.stop_record()


def test_n64_analog_requires_joypad(make_n64):
    with pytest.warns(UserWarning), pytest.raises(ValueError, match="standard joypad"):
        make_n64(analog=True, controller_devices={0: 2})  # Mouse
    with (
        pytest.warns(UserWarning),
        make_n64(analog=True, controller_devices={0: 1}) as env,
    ):
        with pytest.raises(ValueError, match="standard joypad"):
            env.em.set_controller_port_device(0, 2)
        with pytest.raises(IndexError, match="action space"):
            env.em.set_analog_stick(1, 0, player=1)
        env.em.set_controller_port_device(1, 2)  # Outside the action space
