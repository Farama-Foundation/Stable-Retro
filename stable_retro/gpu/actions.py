"""Compile platform action restrictions without changing controller bit order."""

import numpy as np

import stable_retro as retro

_DEFAULT_GROUPS = object()


def action_table(system, filtered, *, groups=_DEFAULT_GROUPS):
    """Map every button mask to the platform's ALL or FILTERED action mask."""
    platform = retro.get_system_info(system)
    buttons = platform["buttons"]
    if not 1 <= len(buttons) <= 16:
        raise ValueError("GPU controller masks require 1..16 buttons")
    if groups is _DEFAULT_GROUPS:
        groups = platform["actions"]
    if not isinstance(groups, list) or not 1 <= len(groups) <= 16:
        raise ValueError("GPU actions must contain 1..16 action groups")
    encoded_groups = {}
    for group in groups:
        if not isinstance(group, list) or not group:
            raise ValueError("Each action group must contain button combinations")
        allowed = []
        for combination in group:
            if (
                not isinstance(combination, list)
                or any(
                    not isinstance(button, str) or button not in buttons
                    for button in combination
                )
                or len(set(combination)) != len(combination)
            ):
                raise ValueError(
                    "Action combinations must contain unique platform button names",
                )
            allowed.append(sum(1 << buttons.index(button) for button in combination))
        allowed = np.array(allowed, dtype=np.uint16)
        group_mask = np.bitwise_or.reduce(allowed)
        # The CPU's action map keeps the first group inserted for each mask.
        encoded_groups.setdefault(group_mask, allowed)
    masks = np.arange(1 << len(buttons), dtype=np.uint16)
    if not filtered:
        return masks
    result = np.zeros_like(masks)
    for group_mask, allowed in encoded_groups.items():
        selected = masks & group_mask
        result |= np.where(np.isin(selected, allowed), selected, 0).astype(
            np.uint16,
        )
    return result
