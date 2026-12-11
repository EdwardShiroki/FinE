from collections import Counter

import pytest

from acceptance.traceability import REQUIREMENTS

pytestmark = pytest.mark.unit


def test_catalog_has_all_numbered_requirements():
    counts = {
        "Auth": 12,
        "Profile": 5,
        "Feed": 20,
        "Event": 18,
        "Part": 12,
        "Friend": 8,
        "Group": 17,
        "Notify": 5,
        "Mod": 14,
    }
    functional = {
        f"F_{module}_{number}"
        for module, count in counts.items()
        for number in range(1, count + 1)
    }
    assert len(functional) == 111
    assert set(REQUIREMENTS) == functional | {"NF_Sec_2", "NF_Sec_3", "NF_Sec_4"}
    duplicates = Counter(REQUIREMENTS.values())
    assert all(text and duplicates[text] == 1 for text in REQUIREMENTS.values())
